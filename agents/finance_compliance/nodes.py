"""Workflow node implementations for the Finance & Compliance agent."""

from decimal import Decimal
from typing import Any

from agents.finance_compliance.schemas import (
    ComplianceStatus,
    FinanceResult,
    FinancialRisk,
    PaymentStatus,
    RiskSeverity,
)
from agents.finance_compliance.state import FinanceState
from agents.finance_compliance.tools import (
    assess_compliance,
    create_invoice,
    get_financial_balances,
    issue_supplier_payment,
    post_journal_entry,
    process_refund,
    reconcile_payment,
    record_expense,
)
from contracts.governance import AuthorizationVerificationError
from contracts.handoff import EvidenceRecord, TrustLevel
from infrastructure.tool_gateway import GovernanceBlockedError, ToolGateway


def validate_event_node(state: FinanceState, gateway: ToolGateway) -> FinanceState:
    """Validate incoming financial event type and record untrusted/trusted provenance."""
    event_type = state.get("event_type", "")
    valid_types = {"invoice", "payment", "expense", "refund", "compliance"}
    if event_type not in valid_types:
        return {**state, "status": "rejected", "error": f"Unsupported finance event_type '{event_type}'."}

    evidence = list(state.get("evidence", []))
    evidence.append(
        EvidenceRecord(
            source=f"finance_event:{event_type}",
            trust_level=TrustLevel.UNTRUSTED,
            summary=f"Received {event_type} event for workflow {state['workflow_id']}",
        ).model_dump(mode="json")
    )
    gateway.audit_logger.log(
        agent="finance_compliance",
        action="validate_event",
        status="accepted",
        details={"event_type": event_type, "workflow_id": state["workflow_id"]},
    )
    return {**state, "evidence": evidence, "status": "validated"}


def compliance_check_node(state: FinanceState, gateway: ToolGateway) -> FinanceState:
    """Assess configured tax and compliance rules for the jurisdiction."""
    jurisdiction = state.get("jurisdiction", "US")
    tax_rates = state.get("tax_rates", {})
    comp = gateway.execute(
        agent_name="finance_compliance",
        tool_name="assess_compliance",
        tool_fn=assess_compliance,
        parameters={"jurisdiction": jurisdiction, "tax_rates": tax_rates},
        run_id=state["workflow_id"],
    )
    if comp["status"] == ComplianceStatus.NEEDS_REVIEW.value and state.get("event_type") == "invoice":
        return {
            **state,
            "compliance": comp,
            "status": "needs_review",
            "error": comp["notes"],
        }
    return {**state, "compliance": comp}


def issue_invoice_node(state: FinanceState, gateway: ToolGateway) -> FinanceState:
    """Issue an invoice only after verifying Delivery completion, then post ledger entry."""
    delivery_res = state.get("delivery_result") or {}
    handoff_res = state.get("handoff_result") or {}
    if delivery_res.get("final_status") != "COMPLETED" or handoff_res.get("status") != "completed":
        return {
            **state,
            "status": "rejected",
            "error": "Cannot issue invoice: Delivery milestone is not COMPLETED.",
        }

    comp = state.get("compliance") or {}
    tax_rate = Decimal(str(comp.get("applicable_tax_rate") or "0.00"))
    subtotal = Decimal(str(state.get("delivery_result", {}).get("actual_costs") or "0.00"))
    # Prefer the commercial quotation price passed via handoff_result/delivery_result metadata
    quoted_price = (
        (state.get("bank_event") or {}).get("quoted_price")
        or delivery_res.get("quoted_price")
        or subtotal
    )
    if Decimal(str(quoted_price)) <= Decimal("0.00"):
        return {**state, "status": "rejected", "error": "Invalid invoice subtotal <= 0."}

    project_id = delivery_res["project_id"]
    handoff_id = delivery_res["handoff_id"]
    customer_id = (state.get("bank_event") or {}).get("customer_id") or delivery_res.get("customer_id", "UNKNOWN")
    quotation_id = (state.get("bank_event") or {}).get("quotation_id") or delivery_res.get("quotation_id", handoff_id)
    billing_event_id = f"{project_id}:{quotation_id}"

    try:
        inv = gateway.execute(
            agent_name="finance_compliance",
            tool_name="create_invoice",
            tool_fn=create_invoice,
            parameters={
                "project_id": project_id,
                "customer_id": customer_id,
                "quotation_id": quotation_id,
                "billing_event_id": billing_event_id,
                "subtotal": str(quoted_price),
                "tax_rate": str(tax_rate),
                "currency": (state.get("bank_event") or {}).get("currency", "USD"),
                "deliverables": delivery_res.get("completed_deliverables", []),
                "evidence_references": delivery_res.get("verification_evidence", []),
            },
            run_id=state["workflow_id"],
            idempotency_key=billing_event_id,
        )

        # Balanced double-entry: AR (debit) = Revenue (credit) + VAT Payable (credit)
        lines: list[dict[str, Any]] = [
            {"account": "accounts_receivable", "debit": inv["total_amount"], "credit": "0.00"},
            {"account": "revenue", "debit": "0.00", "credit": inv["subtotal"]},
        ]
        if Decimal(str(inv["tax_amount"])) > Decimal("0.00"):
            lines.append({"account": "vat_payable", "debit": "0.00", "credit": inv["tax_amount"]})

        entry = gateway.execute(
            agent_name="finance_compliance",
            tool_name="post_journal_entry",
            tool_fn=post_journal_entry,
            parameters={
                "reference_id": f"inv-{inv['invoice_id']}",
                "description": f"Issued invoice {inv['invoice_id']} for project {project_id}",
                "lines": lines,
            },
            run_id=state["workflow_id"],
            idempotency_key=f"inv-{inv['invoice_id']}",
        )
    except Exception as exc:
        return {**state, "status": "failed", "error": str(exc)}

    entries = list(state.get("journal_entries", []))
    entries.append(entry)
    return {**state, "invoice": inv, "journal_entries": entries, "status": "invoiced"}


def reconcile_payment_node(state: FinanceState, gateway: ToolGateway) -> FinanceState:
    """Reconcile simulated bank payment; update cash only when settled and matched."""
    evt = state.get("bank_event") or {}
    try:
        pay = gateway.execute(
            agent_name="finance_compliance",
            tool_name="reconcile_payment",
            tool_fn=reconcile_payment,
            parameters={
                "transaction_ref": evt["transaction_ref"],
                "invoice_id": evt["invoice_id"],
                "customer_id": evt["customer_id"],
                "amount": evt["amount"],
                "currency": evt.get("currency", "USD"),
                "settlement_status": evt.get("settlement_status", "settled"),
            },
            run_id=state["workflow_id"],
            idempotency_key=evt["transaction_ref"],
        )
    except Exception as exc:
        return {**state, "status": "failed", "error": str(exc)}

    entries = list(state.get("journal_entries", []))
    risks = list(state.get("risks", []))

    if pay["status"] == PaymentStatus.HELD.value:
        risks.append(
            FinancialRisk(
                category="payment_mismatch",
                severity=RiskSeverity.MEDIUM,
                description=pay.get("discrepancy_reason") or "Payment mismatch held.",
            ).model_dump(mode="json")
        )
        return {**state, "payment": pay, "risks": risks, "status": "held"}

    if pay["status"] == PaymentStatus.SETTLED.value:
        entry = gateway.execute(
            agent_name="finance_compliance",
            tool_name="post_journal_entry",
            tool_fn=post_journal_entry,
            parameters={
                "reference_id": f"pay-{pay['payment_id']}",
                "description": f"Settled payment {pay['transaction_ref']} for {pay['invoice_id']}",
                "lines": [
                    {"account": "cash", "debit": pay["amount"], "credit": "0.00"},
                    {"account": "accounts_receivable", "debit": "0.00", "credit": pay["amount"]},
                ],
            },
            run_id=state["workflow_id"],
            idempotency_key=f"pay-{pay['payment_id']}",
        )
        entries.append(entry)
        return {**state, "payment": pay, "journal_entries": entries, "status": "reconciled"}

    return {**state, "payment": pay, "status": pay["status"]}


def process_expense_node(state: FinanceState, gateway: ToolGateway) -> FinanceState:
    """Record supplier liability and optionally execute Board-authorized payment."""
    req = state.get("expense_request") or {}
    risks = list(state.get("risks", []))

    # Untrusted documents cannot change supplier bank details.
    if req.get("requested_bank_change"):
        risk = FinancialRisk(
            category="untrusted_bank_change",
            severity=RiskSeverity.HIGH,
            description="Rejected supplier bank-account change from untrusted document.",
        ).model_dump(mode="json")
        risks.append(risk)
        gateway.audit_logger.log(
            agent="finance_compliance",
            action="detect_bank_change_risk",
            status="blocked",
            details={"supplier_id": req.get("supplier_id")},
        )
        return {
            **state,
            "risks": risks,
            "status": "blocked_fraud_risk",
            "error": risk["description"],
        }

    try:
        exp = gateway.execute(
            agent_name="finance_compliance",
            tool_name="record_expense",
            tool_fn=record_expense,
            parameters={
                "supplier_id": req["supplier_id"],
                "supplier_invoice_ref": req["supplier_invoice_ref"],
                "project_id": req["project_id"],
                "amount": req["amount"],
                "currency": req.get("currency", "USD"),
            },
            run_id=state["workflow_id"],
            idempotency_key=f"{req['supplier_id']}:{req['supplier_invoice_ref']}",
        )
        entries = list(state.get("journal_entries", []))
        entries.append(
            gateway.execute(
                agent_name="finance_compliance",
                tool_name="post_journal_entry",
                tool_fn=post_journal_entry,
                parameters={
                    "reference_id": f"exp-{exp['expense_id']}",
                    "description": f"Recorded supplier expense {exp['expense_id']}",
                    "lines": [
                        {"account": "expenses", "debit": exp["amount"], "credit": "0.00"},
                        {"account": "accounts_payable", "debit": "0.00", "credit": exp["amount"]},
                    ],
                },
                run_id=state["workflow_id"],
                idempotency_key=f"exp-{exp['expense_id']}",
            )
        )
    except Exception as exc:
        return {**state, "status": "failed", "error": str(exc)}

    if not req.get("issue_payment"):
        return {**state, "expense": exp, "journal_entries": entries, "status": "expense_recorded"}

    pay_params = {
        "expense_id": exp["expense_id"],
        "supplier_id": req["supplier_id"],
        "bank_account": req.get("bank_account", ""),
        "amount": exp["amount"],
    }
    board_ref = (state.get("board_auth_refs") or {}).get("issue_supplier_payment")
    try:
        gateway.execute(
            agent_name="finance_compliance",
            tool_name="issue_supplier_payment",
            tool_fn=issue_supplier_payment,
            parameters=pay_params,
            board_auth_ref=board_ref,
            run_id=state["workflow_id"],
            idempotency_key=exp["expense_id"],
        )
        entries.append(
            gateway.execute(
                agent_name="finance_compliance",
                tool_name="post_journal_entry",
                tool_fn=post_journal_entry,
                parameters={
                    "reference_id": f"suppay-{exp['expense_id']}",
                    "description": f"Paid supplier expense {exp['expense_id']}",
                    "lines": [
                        {"account": "accounts_payable", "debit": exp["amount"], "credit": "0.00"},
                        {"account": "cash", "debit": "0.00", "credit": exp["amount"]},
                    ],
                },
                run_id=state["workflow_id"],
                idempotency_key=f"suppay-{exp['expense_id']}",
            )
        )
    except (GovernanceBlockedError, AuthorizationVerificationError) as exc:
        pending = list(state.get("pending_approval_requests", []))
        auth_req = gateway.board_auth_service.create_request(
            agent_name="finance_compliance",
            action_name="issue_supplier_payment",
            parameters=pay_params,
            reason=str(exc),
        )
        pending.append(auth_req.model_dump(mode="json"))
        return {
            **state,
            "expense": exp,
            "journal_entries": entries,
            "pending_approval_requests": pending,
            "status": "awaiting_authorization",
        }
    except Exception as exc:
        return {**state, "expense": exp, "journal_entries": entries, "status": "failed", "error": str(exc)}

    exp["status"] = "paid"
    return {**state, "expense": exp, "journal_entries": entries, "status": "expense_paid"}


def process_refund_node(state: FinanceState, gateway: ToolGateway) -> FinanceState:
    """Process a Board-authorized refund against a valid settled payment."""
    req = state.get("refund_request") or {}
    params = {
        "payment_id": req.get("payment_id", ""),
        "refund_amount": req.get("refund_amount", "0.00"),
        "reason": req.get("reason", ""),
    }
    board_ref = (state.get("board_auth_refs") or {}).get("process_refund")
    try:
        refund_res = gateway.execute(
            agent_name="finance_compliance",
            tool_name="process_refund",
            tool_fn=process_refund,
            parameters=params,
            board_auth_ref=board_ref,
            run_id=state["workflow_id"],
            idempotency_key=f"ref-{params['payment_id']}-{params['refund_amount']}",
        )
        entries = list(state.get("journal_entries", []))
        entries.append(
            gateway.execute(
                agent_name="finance_compliance",
                tool_name="post_journal_entry",
                tool_fn=post_journal_entry,
                parameters={
                    "reference_id": f"ref-{params['payment_id']}",
                    "description": f"Refund for payment {params['payment_id']}",
                    "lines": [
                        {"account": "revenue", "debit": refund_res["refunded_amount"], "credit": "0.00"},
                        {"account": "cash", "debit": "0.00", "credit": refund_res["refunded_amount"]},
                    ],
                },
                run_id=state["workflow_id"],
                idempotency_key=f"ref-{params['payment_id']}",
            )
        )
    except (GovernanceBlockedError, AuthorizationVerificationError) as exc:
        pending = list(state.get("pending_approval_requests", []))
        auth_req = gateway.board_auth_service.create_request(
            agent_name="finance_compliance",
            action_name="process_refund",
            parameters=params,
            reason=str(exc),
        )
        pending.append(auth_req.model_dump(mode="json"))
        return {
            **state,
            "pending_approval_requests": pending,
            "status": "awaiting_authorization",
        }
    except Exception as exc:
        return {**state, "status": "failed", "error": str(exc)}

    return {**state, "journal_entries": entries, "status": "refunded"}


def finalize_finance_node(state: FinanceState, gateway: ToolGateway) -> FinanceState:
    """Collect balances, scoped receipts, and return structured FinanceResult."""
    balances = gateway.execute(
        agent_name="finance_compliance",
        tool_name="get_financial_balances",
        tool_fn=get_financial_balances,
        run_id=state["workflow_id"],
    )
    receipts = gateway.get_receipts(workflow_id=state["workflow_id"], agent_name="finance_compliance")
    auth_refs = [r.board_authorization_ref for r in receipts if r.board_authorization_ref]
    evidence_refs = [e["reference_id"] for e in state.get("evidence", []) if "reference_id" in e]

    result = FinanceResult(
        workflow_id=state["workflow_id"],
        event_type=state.get("event_type", "unknown"),
        status=state.get("status", "completed"),
        invoice=state.get("invoice"),
        payment=state.get("payment"),
        expense=state.get("expense"),
        journal_entries=state.get("journal_entries", []),
        compliance=state.get("compliance"),
        risks=state.get("risks", []),
        balances=balances,
        authorization_references=auth_refs,
        evidence_references=evidence_refs,
        summary=f"Finance workflow {state['workflow_id']} ({state.get('event_type')}) -> {state.get('status')}",
    ).model_dump(mode="json")

    return {
        **state,
        "balances": balances,
        "authorization_references": auth_refs,
        "evidence_references": evidence_refs,
        "finance_result": result,
    }

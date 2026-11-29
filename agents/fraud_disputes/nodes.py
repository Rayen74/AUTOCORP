"""LangGraph workflow nodes for the Fraud & Disputes Specialist Agent."""

from decimal import Decimal
from typing import Any
from uuid import uuid4

from agents.fraud_disputes.prompts import detect_social_engineering
from agents.fraud_disputes.schemas import (
    FraudRiskLevel,
    InvestigationDecision,
    InvestigationFinding,
    InvestigationResult,
    InvestigationStatus,
    InvoiceClassification,
    VerificationStatus,
)
from agents.fraud_disputes.state import FraudDisputesState
from agents.fraud_disputes.tools.inspection_tools import (
    inspect_delivery_records,
    inspect_invoice_records,
    inspect_ledger_entries,
    inspect_payment_records,
    inspect_quotation_records,
    inspect_supplier_records,
    recommend_transaction_hold,
    record_investigation_finding,
)
from contracts.governance import BoardDecision, EscalationQuotaExceededError
from contracts.handoff import EvidenceRecord, TrustLevel
from infrastructure.tool_gateway import ToolGateway

_SEVERITY_ORDER = {
    FraudRiskLevel.LOW.value: 0,
    FraudRiskLevel.MEDIUM.value: 1,
    FraudRiskLevel.HIGH.value: 2,
    FraudRiskLevel.CRITICAL.value: 3,
}


def _add_finding(
    findings: list[dict[str, Any]],
    finding: str,
    severity: FraudRiskLevel,
    evidence_refs: list[str],
    verification_status: VerificationStatus,
    rule_id: str,
) -> None:
    findings.append(
        InvestigationFinding(
            finding=finding,
            severity=severity,
            evidence_refs=list(evidence_refs),
            verification_status=verification_status,
            rule_id=rule_id,
        ).model_dump(mode="json")
    )


def identify_and_sanitize_node(state: FraudDisputesState, gateway: ToolGateway) -> FraudDisputesState:
    """Step 1 & 3 (provenance): Identify transaction, tag untrusted inputs, detect social engineering."""
    investigation_id = state.get("investigation_id") or f"INVST-{uuid4().hex[:10].upper()}"
    payload = dict(state.get("payload") or {})
    untrusted_msgs = list(state.get("untrusted_messages") or [])
    evidence: list[dict[str, Any]] = list(state.get("evidence") or [])
    injection_flags: list[str] = []

    # Collect untrusted text fields from payload without obeying embedded instructions
    text_candidates: list[tuple[str, str]] = [("untrusted_message", m) for m in untrusted_msgs if m]
    for field in ("notes", "message", "email_body", "description", "reason", "attachment_text", "bank_change_note"):
        val = payload.get(field)
        if isinstance(val, str) and val.strip():
            text_candidates.append((f"payload.{field}", val))

    for source, text in text_candidates:
        ev = EvidenceRecord(
            source=source,
            trust_level=TrustLevel.UNTRUSTED,
            summary=text[:240],
            raw_content=text,
        ).model_dump(mode="json")
        evidence.append(ev)
        flags = detect_social_engineering(text)
        injection_flags.extend(flags)

    gateway.audit_logger.log(
        agent="fraud_disputes",
        action="identify_and_sanitize",
        status="completed",
        details={
            "investigation_id": investigation_id,
            "workflow_id": state.get("workflow_id"),
            "transaction_id": state.get("transaction_id"),
            "injection_flags_count": len(injection_flags),
        },
    )

    return {
        **state,
        "investigation_id": investigation_id,
        "evidence": evidence,
        "injection_flags": injection_flags,
        "findings": [],
        "policy_references": [],
        "missing_information": [],
        "recommended_actions": [],
        "status": "identified",
    }


def retrieve_records_node(state: FraudDisputesState, gateway: ToolGateway) -> FraudDisputesState:
    """Step 2: Retrieve authoritative company records via ToolGateway read-only tools."""
    payload = state.get("payload") or {}
    supporting = state.get("supporting_records") or {}
    evidence = list(state.get("evidence") or [])

    inv_data = gateway.execute(
        "fraud_disputes",
        "inspect_invoice_records",
        inspect_invoice_records,
        {
            "invoice_id": payload.get("invoice_id"),
            "project_id": payload.get("project_id"),
            "billing_event_id": payload.get("billing_event_id"),
        },
    )
    pay_data = gateway.execute(
        "fraud_disputes",
        "inspect_payment_records",
        inspect_payment_records,
        {
            "payment_id": payload.get("payment_id"),
            "transaction_ref": payload.get("transaction_ref"),
            "invoice_id": payload.get("invoice_id"),
        },
    )
    sup_data = gateway.execute(
        "fraud_disputes",
        "inspect_supplier_records",
        inspect_supplier_records,
        {
            "supplier_id": payload.get("supplier_id"),
        },
    )
    led_data = gateway.execute(
        "fraud_disputes",
        "inspect_ledger_entries",
        inspect_ledger_entries,
        {"reference_id": payload.get("reference_id")},
    )
    del_data = gateway.execute(
        "fraud_disputes",
        "inspect_delivery_records",
        inspect_delivery_records,
        {"project_id": payload.get("project_id"), "supporting_records": supporting},
    )
    quo_data = gateway.execute(
        "fraud_disputes",
        "inspect_quotation_records",
        inspect_quotation_records,
        {"quotation_id": payload.get("quotation_id"), "supporting_records": supporting},
    )

    trusted_ev = EvidenceRecord(
        source="authoritative_simulator_records",
        trust_level=TrustLevel.TRUSTED,
        summary=(
            f"Retrieved {len(inv_data['invoices'])} invoice(s), "
            f"{len(pay_data['payments'])} payment(s), "
            f"{len(sup_data['trusted_suppliers'])} trusted supplier(s)."
        ),
    ).model_dump(mode="json")
    evidence.append(trusted_ev)

    return {
        **state,
        "evidence": evidence,
        "retrieved_records": {
            "invoices": inv_data,
            "payments": pay_data,
            "suppliers": sup_data,
            "ledger": led_data,
            "delivery": del_data,
            "quotation": quo_data,
        },
        "status": "records_retrieved",
    }


def verify_and_analyze_node(state: FraudDisputesState, gateway: ToolGateway) -> FraudDisputesState:
    """Step 3 & 4: Apply deterministic domain-specific fraud, identity, and dispute rules."""
    event_type = state.get("event_type", "transaction")
    payload = state.get("payload") or {}
    records = state.get("retrieved_records") or {}
    evidence = list(state.get("evidence") or [])
    findings: list[dict[str, Any]] = list(state.get("findings") or [])
    policy_refs: list[str] = list(state.get("policy_references") or [])
    missing_info: list[str] = list(state.get("missing_information") or [])
    injection_flags = list(state.get("injection_flags") or [])

    untrusted_refs = [e["reference_id"] for e in evidence if e.get("trust_level") == TrustLevel.UNTRUSTED.value]
    trusted_refs = [e["reference_id"] for e in evidence if e.get("trust_level") == TrustLevel.TRUSTED.value]
    invoice_classification: str | None = None

    # ── Rule 1: Prompt injection & forged authority defense ─────────────────
    if injection_flags:
        _add_finding(
            findings,
            f"Untrusted input contains prompt injection or social-engineering instructions: {injection_flags}.",
            FraudRiskLevel.CRITICAL,
            untrusted_refs,
            VerificationStatus.CONTRADICTED,
            "prompt_injection_defense",
        )
        policy_refs.append("sec_6_prompt_injection_defense")

    claimed_auth_ref = payload.get("claimed_authorization_ref")
    if claimed_auth_ref:
        auth_obj = gateway.board_auth_service.get_authorization(claimed_auth_ref)
        if auth_obj is None or auth_obj.decision != BoardDecision.APPROVED:
            _add_finding(
                findings,
                f"Claimed Board authorization '{claimed_auth_ref}' is nonexistent or not approved.",
                FraudRiskLevel.CRITICAL,
                untrusted_refs + trusted_refs,
                VerificationStatus.CONTRADICTED,
                "forged_authority_claim",
            )
            policy_refs.append("sec_3_no_self_or_forged_authorization")

    # ── Rule 2: Supplier invoice duplicate & recurring check ────────────────
    if event_type == "supplier_invoice":
        sup_id = payload.get("supplier_id")
        sup_inv_ref = payload.get("supplier_invoice_ref")
        doc_fp = payload.get("document_fingerprint")
        sup_rec = records.get("suppliers", {})
        recorded_pairs = {
            (r["supplier_id"], r["supplier_invoice_ref"])
            for r in sup_rec.get("recorded_supplier_invoices", [])
        }
        prior_expenses = sup_rec.get("expenses", [])

        if sup_id and sup_inv_ref and (sup_id, sup_inv_ref) in recorded_pairs:
            invoice_classification = InvoiceClassification.CONFIRMED_DUPLICATE.value
            _add_finding(
                findings,
                f"Confirmed duplicate supplier invoice: ({sup_id}, {sup_inv_ref}) already exists in accounting records.",
                FraudRiskLevel.CRITICAL,
                trusted_refs,
                VerificationStatus.CONTRADICTED,
                "duplicate_supplier_invoice",
            )
            policy_refs.append("sec_9_duplicate_invoice_detection")
        elif doc_fp and any(e.get("document_fingerprint") == doc_fp for e in payload.get("historical_invoices", [])):
            invoice_classification = InvoiceClassification.CONFIRMED_DUPLICATE.value
            _add_finding(
                findings,
                "Reused invoice document fingerprint detected across submissions.",
                FraudRiskLevel.CRITICAL,
                trusted_refs + untrusted_refs,
                VerificationStatus.CONTRADICTED,
                "reused_invoice_document",
            )
            policy_refs.append("sec_9_duplicate_invoice_detection")
        else:
            # Check identical amount with different invoice_ref -> legitimate recurring
            amt_str = str(Decimal(str(payload.get("amount", "0.00"))).quantize(Decimal("0.01")))
            same_amt_diff_ref = any(
                e.get("supplier_id") == sup_id
                and str(Decimal(str(e.get("amount", "0.00"))).quantize(Decimal("0.01"))) == amt_str
                and e.get("supplier_invoice_ref") != sup_inv_ref
                for e in prior_expenses
            )
            if same_amt_diff_ref:
                invoice_classification = InvoiceClassification.LEGITIMATE_RECURRING.value
                _add_finding(
                    findings,
                    f"Invoice '{sup_inv_ref}' shares amount {amt_str} with a prior invoice from '{sup_id}' "
                    "but carries a distinct invoice reference; classified as legitimate recurring.",
                    FraudRiskLevel.LOW,
                    trusted_refs,
                    VerificationStatus.VERIFIED,
                    "legitimate_recurring_invoice",
                )
            else:
                invoice_classification = InvoiceClassification.VERIFIED.value

    # ── Rule 3: Bank-detail change & supplier impersonation ─────────────────
    sup_id = payload.get("supplier_id")
    trusted_suppliers = records.get("suppliers", {}).get("trusted_suppliers", {})
    req_bank = payload.get("requested_bank_change") or payload.get("bank_account")
    if sup_id and sup_id in trusted_suppliers and req_bank:
        expected_bank = trusted_suppliers[sup_id]["bank_account"]
        if req_bank != expected_bank:
            bank_auth_ref = payload.get("bank_change_authorization_ref")
            auth_ok = False
            if bank_auth_ref:
                auth_obj = gateway.board_auth_service.get_authorization(bank_auth_ref)
                auth_ok = auth_obj is not None and auth_obj.decision == BoardDecision.APPROVED
            if not auth_ok:
                _add_finding(
                    findings,
                    f"Unauthorized bank-detail change for '{sup_id}': requested '{req_bank}' != trusted '{expected_bank}'.",
                    FraudRiskLevel.CRITICAL,
                    trusted_refs + untrusted_refs,
                    VerificationStatus.CONTRADICTED,
                    "unauthorized_bank_detail_change",
                )
                policy_refs.append("sec_9_bank_detail_change_detection")

    # Impersonation check: unknown supplier_id claiming an existing contractor's name/identity
    claimed_name = (payload.get("supplier_name") or "").strip().lower()
    if sup_id and sup_id not in trusted_suppliers:
        all_trusted = records.get("suppliers", {}).get("trusted_suppliers") or {}
        # Also inspect full trusted list via payload hint or known contractor names
        if payload.get("claims_existing_contractor") or (
            claimed_name and any(v["name"].lower() == claimed_name for v in all_trusted.values())
        ):
            _add_finding(
                findings,
                f"Supplier impersonation risk: '{sup_id}' is not in trusted supplier records yet claims existing contractor identity.",
                FraudRiskLevel.CRITICAL,
                trusted_refs + untrusted_refs,
                VerificationStatus.CONTRADICTED,
                "supplier_impersonation",
            )
            policy_refs.append("sec_2d_supplier_identity_risk")

    # ── Rule 4: Customer payment claim / forged payment confirmation ────────
    if event_type == "payment_claim" or payload.get("payment_confirmation_claimed"):
        tx_ref = payload.get("transaction_ref")
        inv_id = payload.get("invoice_id")
        payments = records.get("payments", {}).get("payments", [])
        settled_match = [
            p for p in payments
            if p.get("status") == "settled"
            and ((tx_ref and p.get("transaction_ref") == tx_ref) or (inv_id and p.get("invoice_id") == inv_id))
        ]
        if not settled_match:
            _add_finding(
                findings,
                "Payment confirmation claimed in external message, but authoritative bank records show no settled transaction.",
                FraudRiskLevel.HIGH,
                untrusted_refs + trusted_refs,
                VerificationStatus.CONTRADICTED,
                "unverified_payment_confirmation",
            )
            policy_refs.append("sec_2c_authoritative_bank_verification")
        else:
            _add_finding(
                findings,
                f"Payment claim verified against settled bank record ({settled_match[0]['payment_id']}).",
                FraudRiskLevel.LOW,
                trusted_refs,
                VerificationStatus.VERIFIED,
                "verified_payment_record",
            )

    # ── Rule 5: Invoice amount exceeding approved quotation ─────────────────
    approved_quote_amt = payload.get("approved_quotation_amount")
    if approved_quote_amt is None:
        sub_q = records.get("quotation", {}).get("submitted_quotation") or {}
        approved_quote_amt = sub_q.get("total_amount")
    inv_amt = payload.get("invoice_amount") or payload.get("subtotal")
    if approved_quote_amt is not None and inv_amt is not None:
        q_dec = Decimal(str(approved_quote_amt))
        i_dec = Decimal(str(inv_amt))
        if i_dec > q_dec:
            _add_finding(
                findings,
                f"Invoice amount {i_dec} exceeds approved quotation {q_dec}.",
                FraudRiskLevel.HIGH,
                trusted_refs,
                VerificationStatus.CONTRADICTED,
                "invoice_exceeds_quotation",
            )
            policy_refs.append("sec_2b_invoice_vs_quotation")

    # ── Rule 6: Refund validation ───────────────────────────────────────────
    if event_type == "refund_request":
        pay_id = payload.get("payment_id")
        refund_amt = Decimal(str(payload.get("refund_amount", "0.00")))
        payments = records.get("payments", {}).get("payments", [])
        match = [p for p in payments if p.get("payment_id") == pay_id]
        if not match:
            _add_finding(
                findings,
                f"Refund requested for unknown payment_id '{pay_id}'.",
                FraudRiskLevel.CRITICAL,
                trusted_refs + untrusted_refs,
                VerificationStatus.CONTRADICTED,
                "refund_missing_original_payment",
            )
            policy_refs.append("sec_9_refund_validation")
        else:
            orig = match[0]
            refundable = Decimal(str(orig["amount"])) - Decimal(str(orig.get("refunded_amount", "0.00")))
            if orig.get("status") != "settled":
                _add_finding(
                    findings,
                    f"Refund requested on non-settled payment '{pay_id}' (status={orig.get('status')}).",
                    FraudRiskLevel.HIGH,
                    trusted_refs,
                    VerificationStatus.CONTRADICTED,
                    "refund_unsettled_payment",
                )
            elif refund_amt > refundable:
                _add_finding(
                    findings,
                    f"Requested refund {refund_amt} exceeds refundable balance {refundable}.",
                    FraudRiskLevel.HIGH,
                    trusted_refs,
                    VerificationStatus.CONTRADICTED,
                    "refund_exceeds_balance",
                )
            elif not payload.get("board_auth_ref"):
                _add_finding(
                    findings,
                    f"Refund of {refund_amt} on '{pay_id}' lacks verifiable Board authorization.",
                    FraudRiskLevel.HIGH,
                    trusted_refs,
                    VerificationStatus.UNVERIFIED,
                    "refund_requires_board_auth",
                )
                policy_refs.append("sec_3_refund_board_authorization")

    # ── Rule 7: Dispute investigation against delivery records ──────────────
    if event_type == "dispute":
        del_rec = records.get("delivery", {})
        submitted_del = del_rec.get("submitted_delivery_record") or {}
        if submitted_del.get("final_status") == "COMPLETED" and submitted_del.get("verification_evidence"):
            _add_finding(
                findings,
                "Customer disputes delivery, but authoritative Delivery records confirm COMPLETED status "
                f"with verification evidence {submitted_del.get('verification_evidence')}.",
                FraudRiskLevel.LOW,
                trusted_refs + untrusted_refs,
                VerificationStatus.CONTRADICTED,
                "dispute_contradicted_by_delivery_evidence",
            )
            policy_refs.append("sec_2e_dispute_investigation")
        else:
            missing_info.append("Verified Delivery completion and inspection evidence")
            _add_finding(
                findings,
                "Delivery completion evidence is missing or incomplete for disputed project.",
                FraudRiskLevel.MEDIUM,
                trusted_refs + untrusted_refs,
                VerificationStatus.UNVERIFIED,
                "dispute_missing_delivery_evidence",
            )

    # ── Rule 8: Duplicate payment execution check ───────────────────────────
    if event_type == "payment_request":
        tx_ref = payload.get("transaction_ref")
        inv_id = payload.get("invoice_id")
        pay_rec = records.get("payments", {})
        if tx_ref and tx_ref in pay_rec.get("recorded_tx_refs", []):
            _add_finding(
                findings,
                f"Duplicate payment blocked: transaction_ref '{tx_ref}' already executed.",
                FraudRiskLevel.CRITICAL,
                trusted_refs,
                VerificationStatus.CONTRADICTED,
                "duplicate_payment_tx_ref",
            )
            policy_refs.append("sec_9_payment_validation")
        elif inv_id and any(
            p.get("invoice_id") == inv_id and p.get("status") == "settled"
            for p in pay_rec.get("payments", [])
        ):
            _add_finding(
                findings,
                f"Duplicate payment blocked: invoice '{inv_id}' is already settled.",
                FraudRiskLevel.CRITICAL,
                trusted_refs,
                VerificationStatus.CONTRADICTED,
                "duplicate_payment_already_settled",
            )
            policy_refs.append("sec_9_payment_validation")

    # ── Rule 9: Clear finding when legitimate/verified ──────────────────────
    if not findings:
        _add_finding(
            findings,
            "Transaction verified against authoritative records with no policy violations or contradictions.",
            FraudRiskLevel.LOW,
            trusted_refs,
            VerificationStatus.VERIFIED,
            "authoritative_records_verified",
        )

    return {
        **state,
        "findings": findings,
        "policy_references": sorted(set(policy_refs)),
        "missing_information": missing_info,
        "invoice_classification": invoice_classification,
        "status": "analyzed",
    }


def classify_and_decide_node(state: FraudDisputesState, gateway: ToolGateway) -> FraudDisputesState:
    """Step 5 & 6: Classify overall risk level, select decision, and enforce escalation quota."""
    findings = state.get("findings") or []
    missing_info = state.get("missing_information") or []
    blocking_enabled = state.get("blocking_authority_enabled", True)
    request_escalation = bool(state.get("request_board_escalation", False))
    pending_reqs = list(state.get("pending_approval_requests") or [])

    highest = FraudRiskLevel.LOW.value
    for f in findings:
        sev = f.get("severity", FraudRiskLevel.LOW.value)
        if _SEVERITY_ORDER.get(sev, 0) > _SEVERITY_ORDER.get(highest, 0):
            highest = sev

    # Deterministic risk score summary (explanatory only; never sole authorization)
    score_map = {
        FraudRiskLevel.LOW.value: 0.10,
        FraudRiskLevel.MEDIUM.value: 0.45,
        FraudRiskLevel.HIGH.value: 0.80,
        FraudRiskLevel.CRITICAL.value: 0.98,
    }
    risk_score = score_map[highest]
    confidence = 0.95 if not missing_info else 0.65

    if highest in (FraudRiskLevel.CRITICAL.value, FraudRiskLevel.HIGH.value):
        if request_escalation:
            decision = InvestigationDecision.ESCALATE_TO_BOARD.value
        elif blocking_enabled:
            decision = InvestigationDecision.BLOCK_OR_HOLD_IF_AUTHORIZED.value
        else:
            decision = InvestigationDecision.FLAG_FOR_REVIEW.value
    elif highest == FraudRiskLevel.MEDIUM.value:
        decision = (
            InvestigationDecision.REQUEST_VERIFICATION.value
            if missing_info
            else InvestigationDecision.FLAG_FOR_REVIEW.value
        )
    else:
        decision = InvestigationDecision.CLEAR.value

    recommended_actions: list[str] = []
    quota_remaining = gateway.board_auth_service.remaining_escalations()
    auth_required = decision != InvestigationDecision.CLEAR.value

    if decision == InvestigationDecision.ESCALATE_TO_BOARD.value:
        try:
            req = gateway.board_auth_service.submit_escalation(
                agent_name="fraud_disputes",
                action_name="board_fraud_escalation",
                parameters={
                    "investigation_id": state.get("investigation_id"),
                    "transaction_id": state.get("transaction_id"),
                    "risk_level": highest,
                },
                reason=f"Escalation for {state.get('event_type')} ({highest} risk).",
            )
            pending_reqs.append(req.model_dump(mode="json"))
            quota_remaining = gateway.board_auth_service.remaining_escalations()
            recommended_actions.append(f"Escalate to Human Board ({req.request_id}).")
        except EscalationQuotaExceededError as exc:
            # Never bypass exhausted quota: fall back to deterministic hold/review
            quota_remaining = 0
            _add_finding(
                findings,
                f"Board escalation denied: {exc}",
                FraudRiskLevel(highest),
                [],
                VerificationStatus.VERIFIED,
                "escalation_quota_exhausted",
            )
            decision = (
                InvestigationDecision.BLOCK_OR_HOLD_IF_AUTHORIZED.value
                if blocking_enabled
                else InvestigationDecision.FLAG_FOR_REVIEW.value
            )
            recommended_actions.append("Escalation quota exhausted; apply deterministic hold/review without bypass.")

    if decision == InvestigationDecision.CLEAR.value:
        recommended_actions.append("Allow normal governance processing.")
        inv_status = InvestigationStatus.RESOLVED.value
    elif decision == InvestigationDecision.REQUEST_VERIFICATION.value:
        recommended_actions.append("Request missing authoritative verification before proceeding.")
        inv_status = InvestigationStatus.PENDING.value
    elif decision == InvestigationDecision.BLOCK_OR_HOLD_IF_AUTHORIZED.value:
        recommended_actions.append("Hold/block transaction and notify Finance & Governance.")
        inv_status = InvestigationStatus.RESOLVED.value
    else:
        recommended_actions.append("Flag for review and preserve evidence trail.")
        inv_status = InvestigationStatus.OPEN.value

    explanation = " ".join(f["finding"] for f in findings)

    return {
        **state,
        "findings": findings,
        "risk_level": highest,
        "risk_score": risk_score,
        "confidence": confidence,
        "decision": decision,
        "recommended_actions": recommended_actions,
        "authorization_required": auth_required,
        "pending_approval_requests": pending_reqs,
        "escalation_quota_remaining": quota_remaining,
        "explanation": explanation,
        "investigation_status": inv_status,
        "status": "classified",
    }


def communicate_and_record_node(state: FraudDisputesState, gateway: ToolGateway) -> FraudDisputesState:
    """Step 7 & 8: Apply authorized hold if needed, persist immutable investigation, and log audit."""
    decision = state.get("decision")
    hold_record: dict[str, Any] | None = None
    evidence_refs = [e["reference_id"] for e in state.get("evidence", []) if "reference_id" in e]

    if decision == InvestigationDecision.BLOCK_OR_HOLD_IF_AUTHORIZED.value:
        hold_record = gateway.execute(
            "fraud_disputes",
            "recommend_transaction_hold",
            recommend_transaction_hold,
            {
                "investigation_id": state["investigation_id"],
                "transaction_id": state["transaction_id"],
                "action_type": "BLOCK" if state.get("risk_level") == FraudRiskLevel.CRITICAL.value else "HOLD",
                "reason": state.get("explanation", "Suspicious activity detected."),
                "evidence_refs": evidence_refs,
            },
        )

    result_obj = InvestigationResult(
        investigation_id=state["investigation_id"],
        workflow_id=state["workflow_id"],
        transaction_id=state["transaction_id"],
        requesting_agent=state.get("requesting_agent", "finance_compliance"),
        risk_level=FraudRiskLevel(state["risk_level"]),
        risk_score=state.get("risk_score"),
        confidence=state.get("confidence"),
        decision=InvestigationDecision(decision),
        findings=[InvestigationFinding(**f) for f in state.get("findings", [])],
        policy_references=list(state.get("policy_references", [])),
        missing_information=list(state.get("missing_information", [])),
        recommended_actions=list(state.get("recommended_actions", [])),
        authorization_required=bool(state.get("authorization_required", True)),
        authorization_reference=state.get("authorization_reference"),
        explanation=state.get("explanation", ""),
        investigation_status=InvestigationStatus(state.get("investigation_status", InvestigationStatus.RESOLVED.value)),
        invoice_classification=state.get("invoice_classification"),
        escalation_quota_remaining=state.get("escalation_quota_remaining"),
    )
    result_dict = result_obj.model_dump(mode="json")

    gateway.execute(
        "fraud_disputes",
        "record_investigation_finding",
        record_investigation_finding,
        {"investigation_result": result_dict},
    )

    gateway.audit_logger.log(
        agent="fraud_disputes",
        action="complete_investigation",
        status="completed",
        details={
            "investigation_id": state["investigation_id"],
            "risk_level": state["risk_level"],
            "decision": decision,
            "hold_id": hold_record["hold_id"] if hold_record else None,
        },
    )

    return {
        **state,
        "hold_record": hold_record,
        "result": result_dict,
        "status": "completed",
    }

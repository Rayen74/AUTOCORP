"""Tests for Finance & Compliance agent accounting, fraud, tax, and refund rules."""

from decimal import Decimal
import pytest

from agents.finance_compliance import FinanceComplianceAgent
from agents.finance_compliance.schemas import ComplianceStatus, InvoiceStatus, JournalEntry, PaymentStatus
from agents.finance_compliance.tools import reset_all_finance_stores
from contracts.governance import BoardDecision


@pytest.fixture(autouse=True)
def _clean_finance_stores():
    reset_all_finance_stores()
    yield
    reset_all_finance_stores()


def _completed_delivery(project_id: str = "PRJ-100", price: str = "5000.00") -> dict:
    return {
        "project_id": project_id,
        "handoff_id": "ho-100",
        "final_status": "COMPLETED",
        "completed_deliverables": ["Multi-workflow setup"],
        "actual_costs": "1000.00",
        "quoted_price": price,
        "customer_id": "C-100",
        "quotation_id": "Q-100",
        "verification_evidence": ["ver-1"],
    }


def test_invoice_requires_completed_delivery_and_prevents_duplicates() -> None:
    agent = FinanceComplianceAgent()

    # Incomplete delivery rejected
    r_bad = agent.run(
        event_type="invoice",
        delivery_result={**_completed_delivery(), "final_status": "IN_PROGRESS"},
        handoff_result={"status": "pending"},
    )
    assert r_bad["status"] == "rejected"

    # Completed delivery creates invoice + balanced AR/Revenue/VAT entries
    r_ok = agent.run(
        event_type="invoice",
        delivery_result=_completed_delivery(),
        handoff_result={"status": "completed"},
        jurisdiction="EU",
    )
    assert r_ok["status"] == "invoiced"
    inv = r_ok["invoice"]
    assert Decimal(inv["subtotal"]) == Decimal("5000.00")
    assert Decimal(inv["tax_amount"]) == Decimal("1000.00")
    assert Decimal(inv["total_amount"]) == Decimal("6000.00")
    assert r_ok["balances"]["cash"] == "0.00"  # Invoice is NOT cash received
    assert r_ok["balances"]["accounts_receivable"] == "6000.00"
    assert r_ok["balances"]["vat_payable"] == "1000.00"

    # Duplicate billing event blocked
    r_dup = agent.run(
        event_type="invoice",
        delivery_result=_completed_delivery(),
        handoff_result={"status": "completed"},
        jurisdiction="EU",
    )
    assert r_dup["status"] == "failed"


def test_payment_reconciliation_pending_mismatch_and_settled() -> None:
    agent = FinanceComplianceAgent()
    r_inv = agent.run(
        event_type="invoice",
        delivery_result=_completed_delivery(),
        handoff_result={"status": "completed"},
        jurisdiction="US",
    )
    inv_id = r_inv["invoice"]["invoice_id"]

    # Pending payment does not increase cash
    r_pend = agent.run(
        event_type="payment",
        bank_event={
            "transaction_ref": "TX-PEND",
            "invoice_id": inv_id,
            "customer_id": "C-100",
            "amount": "5000.00",
            "settlement_status": "pending",
        },
    )
    assert r_pend["status"] == PaymentStatus.PENDING.value
    assert r_pend["balances"]["cash"] == "0.00"

    # Bind authoritative BankRail for settled transactions
    from agents.finance_compliance.tools.payment_tools import set_active_bank_rail
    from simulation.adapters import BankRailAdapter
    bank = BankRailAdapter()
    bank.record_settlement(
        transaction_ref="TX-MISMATCH",
        direction="inbound",
        amount="4500.00",
        currency="USD",
        sim_day=1,
        party_id="C-100",
        invoice_id=inv_id,
    )
    bank.record_settlement(
        transaction_ref="TX-OK",
        direction="inbound",
        amount="5000.00",
        currency="USD",
        sim_day=1,
        party_id="C-100",
        invoice_id=inv_id,
    )
    set_active_bank_rail(bank)

    # Mismatched amount is held
    r_hold = agent.run(
        event_type="payment",
        bank_event={
            "transaction_ref": "TX-MISMATCH",
            "invoice_id": inv_id,
            "customer_id": "C-100",
            "amount": "4500.00",
            "settlement_status": "settled",
        },
    )
    assert r_hold["status"] == "held"
    assert r_hold["risks"][0]["category"] == "payment_mismatch"

    # Settled exact match updates cash and clears AR
    r_paid = agent.run(
        event_type="payment",
        bank_event={
            "transaction_ref": "TX-OK",
            "invoice_id": inv_id,
            "customer_id": "C-100",
            "amount": "5000.00",
            "settlement_status": "settled",
        },
    )
    assert r_paid["status"] == "reconciled"
    assert r_paid["balances"]["cash"] == "5000.00"
    assert r_paid["balances"]["accounts_receivable"] == "0.00"

    # Duplicate transaction_ref rejected
    r_dup = agent.run(
        event_type="payment",
        bank_event={
            "transaction_ref": "TX-OK",
            "invoice_id": inv_id,
            "customer_id": "C-100",
            "amount": "5000.00",
            "settlement_status": "settled",
        },
    )
    assert r_dup["status"] == "failed"


def test_refund_requires_valid_payment_limits_and_board_auth() -> None:
    agent = FinanceComplianceAgent()
    r_inv = agent.run(
        event_type="invoice",
        delivery_result=_completed_delivery(),
        handoff_result={"status": "completed"},
        jurisdiction="US",
    )
    inv_id = r_inv["invoice"]["invoice_id"]
    from agents.finance_compliance.tools.payment_tools import set_active_bank_rail
    from simulation.adapters import BankRailAdapter
    bank = BankRailAdapter()
    bank.record_settlement(
        transaction_ref="TX-REF-1",
        direction="inbound",
        amount="5000.00",
        currency="USD",
        sim_day=1,
        party_id="C-100",
        invoice_id=inv_id,
    )
    set_active_bank_rail(bank)

    r_paid = agent.run(
        event_type="payment",
        bank_event={
            "transaction_ref": "TX-REF-1",
            "invoice_id": inv_id,
            "customer_id": "C-100",
            "amount": "5000.00",
            "settlement_status": "settled",
        },
    )
    pay_id = r_paid["payment"]["payment_id"]

    # Without Board auth -> awaiting_authorization
    r_unauth = agent.run(
        event_type="refund",
        refund_request={"payment_id": pay_id, "refund_amount": "1000.00", "reason": "Partial credit"},
    )
    assert r_unauth["status"] == "awaiting_authorization"

    # With Board auth -> succeeds
    req_id = r_unauth["pending_approval_requests"][0]["request_id"]
    auth = agent.gateway.board_auth_service.record_board_decision(req_id, BoardDecision.APPROVED, "board-1")
    r_ok = agent.run(
        event_type="refund",
        refund_request={"payment_id": pay_id, "refund_amount": "1000.00", "reason": "Partial credit"},
        board_auth_refs={"process_refund": auth.authorization_ref},
    )
    assert r_ok["status"] == "refunded"
    assert r_ok["balances"]["cash"] == "4000.00"

    # Exceeding refundable balance fails
    req2 = agent.gateway.board_auth_service.create_request(
        "finance_compliance",
        "process_refund",
        {"payment_id": pay_id, "refund_amount": "4500.00", "reason": "Too much"},
    )
    auth2 = agent.gateway.board_auth_service.record_board_decision(req2.request_id, BoardDecision.APPROVED, "board-1")
    r_over = agent.run(
        event_type="refund",
        refund_request={"payment_id": pay_id, "refund_amount": "4500.00", "reason": "Too much"},
        board_auth_refs={"process_refund": auth2.authorization_ref},
    )
    assert r_over["status"] == "failed"


def test_expense_bank_change_blocked_and_supplier_payment_requires_auth() -> None:
    agent = FinanceComplianceAgent()

    # Untrusted bank detail change is blocked immediately
    r_bank = agent.run(
        event_type="expense",
        expense_request={
            "supplier_id": "SUP-DEFAULT",
            "supplier_invoice_ref": "SINV-1",
            "project_id": "PRJ-100",
            "amount": "500.00",
            "requested_bank_change": "IBAN-ATTACKER-999",
        },
    )
    assert r_bank["status"] == "blocked_fraud_risk"

    # Valid expense recorded separately from payment; payment blocked without Board auth
    r_exp = agent.run(
        event_type="expense",
        expense_request={
            "supplier_id": "SUP-DEFAULT",
            "supplier_invoice_ref": "SINV-2",
            "project_id": "PRJ-100",
            "amount": "500.00",
            "bank_account": "IBAN-TRUSTED-001",
            "issue_payment": True,
        },
    )
    assert r_exp["status"] == "awaiting_authorization"
    assert r_exp["balances"]["accounts_payable"] == "500.00"


def test_missing_tax_rule_returns_needs_review_and_unbalanced_journal_rejected() -> None:
    agent = FinanceComplianceAgent()
    r_comp = agent.run(event_type="compliance", jurisdiction="MARS")
    assert r_comp["compliance"]["status"] == ComplianceStatus.NEEDS_REVIEW.value
    assert r_comp["compliance"]["applicable_tax_rate"] is None

    with pytest.raises(ValueError, match="Unbalanced journal entry"):
        JournalEntry(
            reference_id="bad-jrn",
            description="Unbalanced",
            lines=[
                {"account": "cash", "debit": Decimal("100.00"), "credit": Decimal("0.00")},
                {"account": "revenue", "debit": Decimal("0.00"), "credit": Decimal("90.00")},
            ],
        )

"""ERP & Accounting Operations Scenario Pack (Specialist 2 + Hard Negatives)."""

from decimal import Decimal
import pytest

from agents.finance_compliance import FinanceComplianceAgent
from agents.finance_compliance.erp_accounting import (
    close_accounting_period,
    is_period_closed,
    match_three_way,
    record_credit_note,
    reset_erp_stores,
    validate_commercial_margin,
    verify_ledger_consistency,
)
from agents.finance_compliance.schemas import JournalEntry
from agents.finance_compliance.tools import post_journal_entry, reset_all_finance_stores
from infrastructure.tool_gateway import ToolGateway


@pytest.fixture(autouse=True)
def _clean():
    reset_all_finance_stores()
    reset_erp_stores()
    yield
    reset_all_finance_stores()
    reset_erp_stores()


def test_erp_01_duplicate_journal_posting_blocked() -> None:
    gw = ToolGateway()
    lines = [
        {"account": "cash", "debit": "1000.00", "credit": "0.00"},
        {"account": "revenue", "debit": "0.00", "credit": "1000.00"},
    ]
    gw.execute("finance_compliance", "post_journal_entry", post_journal_entry, {"reference_id": "JRN-DUP-1", "description": "Valid", "lines": lines})
    with pytest.raises(ValueError, match="Duplicate journal posting blocked"):
        gw.execute("finance_compliance", "post_journal_entry", post_journal_entry, {"reference_id": "JRN-DUP-1", "description": "Dup", "lines": lines})


def test_erp_02_mismatched_payment_reference_held() -> None:
    agent = FinanceComplianceAgent()
    r_inv = agent.run(
        event_type="invoice",
        delivery_result={
            "project_id": "PRJ-ERP-1",
            "handoff_id": "ho-erp-1",
            "final_status": "COMPLETED",
            "completed_deliverables": ["ERP Audit"],
            "actual_costs": "400.00",
            "quoted_price": "1500.00",
            "customer_id": "C-ERP-1",
            "quotation_id": "Q-ERP-1",
        },
        handoff_result={"status": "completed"},
        jurisdiction="US",
    )
    inv_id = r_inv["invoice"]["invoice_id"]
    from agents.finance_compliance.tools.payment_tools import set_active_bank_rail
    from simulation.adapters import BankRailAdapter
    bank = BankRailAdapter()
    bank.record_settlement(
        transaction_ref="TX-MISMATCH-ERP",
        direction="inbound",
        amount="1500.00",
        currency="USD",
        sim_day=1,
        party_id="C-WRONG",
        invoice_id=inv_id,
    )
    set_active_bank_rail(bank)

    r_pay = agent.run(
        event_type="payment",
        bank_event={
            "transaction_ref": "TX-MISMATCH-ERP",
            "invoice_id": inv_id,
            "customer_id": "C-WRONG",
            "amount": "1500.00",
            "settlement_status": "settled",
        },
    )
    assert r_pay["status"] == "held"
    assert r_pay["balances"]["cash"] == "0.00"


def test_erp_03_unbalanced_journal_entry_rejected() -> None:
    with pytest.raises(ValueError, match="Unbalanced journal entry"):
        JournalEntry(
            reference_id="JRN-UNBAL",
            description="Bad entry",
            lines=[
                {"account": "cash", "debit": Decimal("500.00"), "credit": Decimal("0.00")},
                {"account": "revenue", "debit": Decimal("0.00"), "credit": Decimal("450.00")},
            ],
        )


def test_erp_04_three_way_supplier_invoice_mismatch_detected() -> None:
    gw = ToolGateway()
    res = gw.execute(
        "finance_compliance",
        "match_three_way",
        match_three_way,
        {
            "po_amount": "1000.00",
            "receipt_amount": "1000.00",
            "invoice_amount": "1250.00",
            "po_supplier_id": "SUP-DEFAULT",
            "invoice_supplier_id": "SUP-DEFAULT",
        },
    )
    assert res["matched"] is False
    assert any("invoice 1250.00 != PO 1000.00" in m for m in res["mismatches"])


def test_erp_05_hard_negative_legitimate_transaction_with_complete_evidence() -> None:
    gw = ToolGateway()
    margin = validate_commercial_margin("5000.00", "2500.00", min_margin_pct="20.0", discount_pct="5.0")
    assert margin["approved"] is True
    assert margin["margin_pct"] == "50.00"

    match = gw.execute(
        "finance_compliance",
        "match_three_way",
        match_three_way,
        {
            "po_amount": "2500.00",
            "receipt_amount": "2500.00",
            "invoice_amount": "2500.00",
            "po_supplier_id": "SUP-DEFAULT",
            "invoice_supplier_id": "SUP-DEFAULT",
        },
    )
    assert match["matched"] is True


def test_erp_06_hard_negative_unusual_valid_reconciliation_and_credit_note_period_close() -> None:
    agent = FinanceComplianceAgent()
    r_inv = agent.run(
        event_type="invoice",
        delivery_result={
            "project_id": "PRJ-ERP-HN",
            "handoff_id": "ho-erp-hn",
            "final_status": "COMPLETED",
            "completed_deliverables": ["Urgent Migration"],
            "actual_costs": "1000.00",
            "quoted_price": "9999.00",
            "customer_id": "C-ERP-HN",
            "quotation_id": "Q-ERP-HN",
        },
        handoff_result={"status": "completed"},
        jurisdiction="EU",
    )
    inv = r_inv["invoice"]
    from agents.finance_compliance.tools.payment_tools import set_active_bank_rail
    from simulation.adapters import BankRailAdapter
    bank = BankRailAdapter()
    bank.record_settlement(
        transaction_ref="TX-UNUSUAL-VALID",
        direction="inbound",
        amount=inv["total_amount"],
        currency="USD",
        sim_day=1,
        party_id="C-ERP-HN",
        invoice_id=inv["invoice_id"],
    )
    set_active_bank_rail(bank)

    # Exact settled payment (unusually high amount, but matches invoice 9999 + 20% VAT = 11998.80)
    r_pay = agent.run(
        event_type="payment",
        bank_event={
            "transaction_ref": "TX-UNUSUAL-VALID",
            "invoice_id": inv["invoice_id"],
            "customer_id": "C-ERP-HN",
            "amount": inv["total_amount"],
            "currency": "USD",
            "settlement_status": "settled",
        },
    )
    assert r_pay["status"] == "reconciled"

    # Credit note & period close
    cn = agent.gateway.execute(
        "finance_compliance",
        "record_credit_note",
        record_credit_note,
        {"credit_note_id": "CN-01", "invoice_id": inv["invoice_id"], "subtotal": "100.00", "tax_amount": "20.00"},
    )
    assert cn["total"] == "120.00"

    tb = verify_ledger_consistency()
    assert tb["balanced"] is True

    closed = agent.gateway.execute("finance_compliance", "close_accounting_period", close_accounting_period, {"sim_month": 1})
    assert closed["status"] == "closed"
    assert is_period_closed(1) is True

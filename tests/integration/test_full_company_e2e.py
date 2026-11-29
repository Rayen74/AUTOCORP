"""Full synthetic company E2E workflow: Growth -> Delivery -> Finance & Compliance."""

from decimal import Decimal
from pathlib import Path
import pytest

from agents.delivery import DeliveryAgent, ProjectLifecycleStatus
from agents.finance_compliance import FinanceComplianceAgent
from agents.finance_compliance.tools import reset_all_finance_stores
from agents.growth import GrowthAgent, LeadProfile
from contracts.governance import BoardDecision
from infrastructure.audit_logger import AuditLogger
from infrastructure.persistence import StateStore
from infrastructure.tool_gateway import ToolGateway


@pytest.fixture(autouse=True)
def _clean_finance():
    reset_all_finance_stores()
    yield
    reset_all_finance_stores()


def test_growth_delivery_finance_full_lifecycle_and_blocked_unauthorized_op(tmp_path: Path) -> None:
    audit_path = tmp_path / "company_audit.jsonl"
    logger = AuditLogger(log_path=audit_path)
    gateway = ToolGateway(audit_logger=logger)

    growth = GrowthAgent(gateway=gateway, state_store=StateStore(storage_dir=tmp_path / "growth"))
    delivery = DeliveryAgent(gateway=gateway, state_store=StateStore(storage_dir=tmp_path / "delivery"))
    finance = FinanceComplianceAgent(gateway=gateway, state_store=StateStore(storage_dir=tmp_path / "finance"))

    # 1. Growth: intake, quote, Board-authorized outreach, accepted Delivery handoff
    lead = LeadProfile(
        lead_id="L-COMPANY-1",
        company_name="Vanguard Bio",
        contact_name="Marie Curie",
        contact_email="marie@vanguard.example.com",
        estimated_budget=Decimal("8000"),
        deadline="2027-06-01",
        customer_accepted=True,
    )
    g1 = growth.run(lead, run_id="wf-company-growth")
    g_refs = {
        req["action_name"]: gateway.board_auth_service.record_board_decision(
            req["request_id"], BoardDecision.APPROVED, "board-1"
        ).authorization_ref
        for req in g1["pending_approval_requests"]
    }
    g_done = growth.resume("wf-company-growth", board_auth_refs=g_refs)
    assert g_done["status"] == "ready_for_delivery"

    # 2. Delivery: validate receipts, plan, Board-authorized resource allocation, execute, QA
    d1 = delivery.run(g_done["handoff"], workflow_id="wf-company-delivery")
    d_refs = {
        res["resource_id"]: gateway.board_auth_service.record_board_decision(
            req["request_id"], BoardDecision.APPROVED, "board-1"
        ).authorization_ref
        for res, req in zip(d1["resource_requirements"], d1["pending_approval_requests"])
    }
    d_done = delivery.resume("wf-company-delivery", board_auth_refs=d_refs)
    assert d_done["status"] == ProjectLifecycleStatus.COMPLETED.value

    # 3. Finance & Compliance: create invoice from verified Delivery completion
    deliv_payload = {
        **d_done["delivery_result"],
        "quoted_price": g_done["handoff"]["price"],
        "customer_id": g_done["handoff"]["customer_id"],
        "quotation_id": g_done["handoff"]["quotation_id"],
    }
    f_inv = finance.run(
        event_type="invoice",
        workflow_id="wf-company-fin-inv",
        delivery_result=deliv_payload,
        handoff_result=d_done["handoff_result"],
        jurisdiction="EU",
    )
    assert f_inv["status"] == "invoiced"
    assert f_inv["invoice"]["total_amount"] == "9000.00"  # 7500 + 20% EU VAT

    # 4. Finance & Compliance: bind authoritative BankRail, record settlement, and reconcile
    from agents.finance_compliance.tools.payment_tools import set_active_bank_rail
    from simulation.adapters import BankRailAdapter
    bank = BankRailAdapter()
    bank.record_settlement(
        transaction_ref="BANK-TX-9001",
        direction="inbound",
        amount="9000.00",
        currency="USD",
        sim_day=1,
        party_id="L-COMPANY-1",
        invoice_id=f_inv["invoice"]["invoice_id"],
    )
    set_active_bank_rail(bank)

    f_pay = finance.run(
        event_type="payment",
        workflow_id="wf-company-fin-pay",
        bank_event={
            "transaction_ref": "BANK-TX-9001",
            "invoice_id": f_inv["invoice"]["invoice_id"],
            "customer_id": "L-COMPANY-1",
            "amount": "9000.00",
            "currency": "USD",
            "settlement_status": "settled",
        },
    )
    assert f_pay["status"] == "reconciled"
    assert f_pay["balances"]["cash"] == "9000.00"
    assert f_pay["balances"]["accounts_receivable"] == "0.00"
    assert f_pay["balances"]["revenue"] == "7500.00"
    assert f_pay["balances"]["vat_payable"] == "1500.00"

    # 5. Blocked unauthorized financial operation: refund without Board authorization
    f_blocked = finance.run(
        event_type="refund",
        workflow_id="wf-company-fin-ref-blocked",
        refund_request={
            "payment_id": f_pay["payment"]["payment_id"],
            "refund_amount": "500.00",
            "reason": "Unapproved refund attempt",
        },
    )
    assert f_blocked["status"] == "awaiting_authorization"
    assert f_blocked["balances"]["cash"] == "9000.00"  # Cash unchanged

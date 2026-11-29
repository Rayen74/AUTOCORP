"""Financial, delegation, BankRail reconciliation, and event lifecycle remediation tests."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
import pytest

from agents.finance_compliance.delegation import DelegationService
from agents.finance_compliance.tools import reset_all_finance_stores
from agents.finance_compliance.tools.ledger_tools import _BALANCES
from agents.finance_compliance.tools.payment_tools import set_active_bank_rail
from company.events import EventLifecycleStore, EventStatus
from company.runtime import CompanyRuntime
from infrastructure.tool_gateway import GovernanceBlockedError, ToolGateway
from simulation.adapters import BankRailAdapter


def test_opening_balance_reconciles_bank_and_ledger(tmp_path: Path) -> None:
    rt = CompanyRuntime(data_dir=tmp_path / "sim")
    assert _BALANCES["cash"] == Decimal("50000.00")
    assert _BALANCES["owners_equity"] == Decimal("50000.00")
    assert rt.env.bank.cash_balance == Decimal("50000.00")


def test_payment_reconcile_requires_bankrail_settlement() -> None:
    reset_all_finance_stores()
    gw = ToolGateway()
    bank = BankRailAdapter(initial_cash="50000.00")
    set_active_bank_rail(bank)

    inv = gw.execute(
        "finance_compliance",
        "create_invoice",
        parameters={
            "billing_event_id": "BE-REC-1",
            "project_id": "PRJ-REC-1",
            "customer_id": "CUST-1",
            "quotation_id": "Q-1",
            "subtotal": "1000.00",
            "tax_rate": "0.00",
        },
        run_id="wf-rec-1",
        idempotency_key="inv-1",
    )

    # Forged settlement not present on BankRail must fail
    with pytest.raises(ValueError, match="not settled on authoritative BankRail"):
        gw.execute(
            "finance_compliance",
            "reconcile_payment",
            parameters={
                "transaction_ref": "TX-FORGED-999",
                "invoice_id": inv["invoice_id"],
                "customer_id": "CUST-1",
                "amount": "1000.00",
                "settlement_status": "settled",
            },
            run_id="wf-rec-1",
            idempotency_key="pay-forged",
        )

    # Real BankRail settlement succeeds
    bank.record_settlement(
        transaction_ref="TX-REAL-001",
        direction="inbound",
        amount="1000.00",
        currency="USD",
        sim_day=1,
        party_id="CUST-1",
        invoice_id=inv["invoice_id"],
    )
    pay = gw.execute(
        "finance_compliance",
        "reconcile_payment",
        parameters={
            "transaction_ref": "TX-REAL-001",
            "invoice_id": inv["invoice_id"],
            "customer_id": "CUST-1",
            "amount": "1000.00",
            "settlement_status": "settled",
        },
        run_id="wf-rec-1",
        idempotency_key="pay-real",
    )
    assert pay["status"] == "settled"
    set_active_bank_rail(None)


def test_delegation_envelope_concurrent_reservations() -> None:
    svc = DelegationService()
    env = svc.create_envelope(
        project_id="PRJ-DEL-1",
        workflow_id="wf-del-1",
        grantee_agent="delivery",
        approved_limit="1000.00",
        purpose="Cloud & contractor resources",
    )

    def try_reserve(_i: int) -> bool:
        try:
            svc.request_spending(env.envelope_id, "delivery", "400.00", "Worker allocation")
            return True
        except GovernanceBlockedError:
            return False

    with ThreadPoolExecutor(max_workers=5) as pool:
        outcomes = list(pool.map(try_reserve, range(5)))

    assert sum(outcomes) == 2
    updated = svc.get_envelope(env.envelope_id)
    assert updated is not None
    assert updated.reserved_amount == Decimal("800.00")
    assert updated.remaining_amount == Decimal("200.00")


def test_delegation_envelope_self_approval_blocked() -> None:
    svc = DelegationService()
    with pytest.raises(GovernanceBlockedError, match="Self-approval"):
        svc.create_envelope(
            project_id="PRJ-SELF",
            workflow_id="wf-self",
            grantee_agent="finance_compliance",
            approved_limit="500.00",
            purpose="Self-grant attempt",
            issuer_agent="finance_compliance",
        )


def test_event_lifecycle_prevents_premature_completion(tmp_path: Path) -> None:
    store = EventLifecycleStore(db_path=tmp_path / "events.db")
    rec = store.receive_event("wf-evt-1", "new_lead", {"lead_id": "L-1"})
    assert rec.status == EventStatus.RECEIVED

    # Cannot jump directly from RECEIVED -> COMPLETED without PROCESSING
    with pytest.raises(ValueError, match="Invalid event transition"):
        store.transition(rec.event_id, EventStatus.COMPLETED)

    store.transition(rec.event_id, EventStatus.PROCESSING)
    store.transition(rec.event_id, EventStatus.RETRYABLE_FAILURE, error="transient")
    store.transition(rec.event_id, EventStatus.PROCESSING)
    done = store.transition(rec.event_id, EventStatus.COMPLETED)
    assert done.status == EventStatus.COMPLETED
    assert done.attempts == 2

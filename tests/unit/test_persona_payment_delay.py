"""Unit tests for reactive CustomerPersona payment-delay integration.

Verifies that CompanyOrchestrator defers BankRail settlement by the number of
days returned by CustomerPersona.payment_delay_days(), and that
flush_deferred_payments() correctly settles them on the right simulated day.
"""

from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch
from typing import Any

import pytest

from company.runtime import CompanyRuntime


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _build_runtime(tmp_path: Path) -> CompanyRuntime:
    return CompanyRuntime(
        data_dir=tmp_path / "deferred",
        config_path="config/company.yaml",
        reset_stores=True,
    )


def _commercial_lead_event(lead_id: str, day: int) -> dict[str, Any]:
    return {
        "event_type": "new_lead",
        "workflow_id": f"wf-delay-{lead_id}-d{day}",
        "lead": {
            "lead_id": lead_id,
            "company_name": "DelayTest Corp",
            "contact_name": "Alice",
            "contact_email": "alice@delaytest.example.com",
            "estimated_budget": "9000",
            "deadline": "2026-12-28",
            "customer_accepted": True,
        },
    }


# ---------------------------------------------------------------------------
# Test 1 — payment is deferred, not immediately settled
# ---------------------------------------------------------------------------

def test_deferred_payment_not_settled_immediately(tmp_path: Path) -> None:
    """After _execute_commercial_cycle, BankRail balance must NOT increase immediately."""
    rt = _build_runtime(tmp_path)
    initial_cash = rt.env.bank.cash_balance

    evt = _commercial_lead_event("CUST-DEFER-01", day=2)
    rt.orchestrator.process_event(evt, sim_day=2, sim_month=1)

    # Payment must NOT have been settled yet — cash balance unchanged.
    assert rt.env.bank.cash_balance == initial_cash, (
        f"BankRail was settled immediately (balance changed from {initial_cash} "
        f"to {rt.env.bank.cash_balance}) instead of being deferred."
    )
    # At least one pending payment must be queued.
    total_pending = sum(len(v) for v in rt.orchestrator._pending_payments.values())
    assert total_pending == 1, f"Expected 1 pending payment, got {total_pending}"


# ---------------------------------------------------------------------------
# Test 2 — flush_deferred_payments settles on the correct day
# ---------------------------------------------------------------------------

def test_flush_deferred_payments_settles_correctly(tmp_path: Path) -> None:
    """flush_deferred_payments must settle the deferred payment and increase BankRail cash."""
    rt = _build_runtime(tmp_path)
    initial_cash = rt.env.bank.cash_balance

    evt = _commercial_lead_event("CUST-DEFER-02", day=2)
    rt.orchestrator.process_event(evt, sim_day=2, sim_month=1)

    # Determine the scheduled settlement day.
    pending_days = list(rt.orchestrator._pending_payments.keys())
    assert len(pending_days) == 1
    settle_on = pending_days[0]
    assert settle_on > 2, f"Payment should be deferred past sale day 2, but settle_on={settle_on}"

    # Flush early — nothing should be settled yet.
    settled_early = rt.orchestrator.flush_deferred_payments(sim_day=settle_on - 1, sim_month=1)
    assert settled_early == [], "Should not settle before due day"
    assert rt.env.bank.cash_balance == initial_cash, "Balance changed before settlement day"

    # Flush on the due day — payment must settle.
    settled_on_time = rt.orchestrator.flush_deferred_payments(sim_day=settle_on, sim_month=1)
    assert len(settled_on_time) == 1, f"Expected 1 payment settled, got {len(settled_on_time)}"
    assert rt.env.bank.cash_balance > initial_cash, (
        "BankRail cash balance must increase after deferred payment settles."
    )
    # Queue must be empty.
    assert rt.orchestrator._pending_payments == {}, "Pending queue not cleared after settlement"


# ---------------------------------------------------------------------------
# Test 3 — late flush still settles (settle_on_day <= sim_day)
# ---------------------------------------------------------------------------

def test_flush_on_later_day_still_settles(tmp_path: Path) -> None:
    """Flushing on a day later than settle_on_day must still settle the payment."""
    rt = _build_runtime(tmp_path)

    evt = _commercial_lead_event("CUST-DEFER-03", day=5)
    rt.orchestrator.process_event(evt, sim_day=5, sim_month=1)

    pending_days = list(rt.orchestrator._pending_payments.keys())
    settle_on = pending_days[0]

    # Flush many days after the due date.
    settled = rt.orchestrator.flush_deferred_payments(sim_day=settle_on + 10, sim_month=1)
    assert len(settled) == 1, "Late flush must still settle the payment"


# ---------------------------------------------------------------------------
# Test 4 — run_30_days settles all deferred payments within the window
# ---------------------------------------------------------------------------

def test_run_30_days_settles_all_deferred_payments(tmp_path: Path) -> None:
    """After run_30_days(), the pending payments queue must be empty."""
    rt = _build_runtime(tmp_path)
    # Use a minimal schedule with one pre-accepted lead.
    schedule: dict[int, list[dict[str, Any]]] = {
        1: [_commercial_lead_event("CUST-DEFER-04", day=1)],
    }
    summary = rt.run_30_days(schedule=schedule)

    # No pending payments must remain after the simulation.
    assert rt.orchestrator._pending_payments == {}, (
        "Pending payments were not fully flushed by run_30_days()"
    )
    # The BankRail must have received at least one inbound settlement.
    assert rt.env.bank.cash_balance > Decimal("50000.00"), (
        "No inbound BankRail settlement found — deferred payment may not have settled."
    )
    # Ledger must be reconciled.
    assert summary["bank_ledger_reconciled"] is True, (
        f"BankRail ↔ Ledger discrepancy: {summary['bank_ledger_discrepancy']}"
    )


# ---------------------------------------------------------------------------
# Test 5 — multiple leads produce multiple deferred payments, all flushed
# ---------------------------------------------------------------------------

def test_multiple_deferred_payments_all_settled(tmp_path: Path) -> None:
    """Two leads delivered on different days must both defer and both settle."""
    rt = _build_runtime(tmp_path)
    schedule: dict[int, list[dict[str, Any]]] = {
        1: [_commercial_lead_event("CUST-DEFER-05A", day=1)],
        3: [_commercial_lead_event("CUST-DEFER-05B", day=3)],
    }
    rt.run_30_days(schedule=schedule)

    # Both payments must have settled.
    assert rt.orchestrator._pending_payments == {}, (
        "Not all deferred payments were flushed after run_30_days()"
    )
    # At least 2 inbound transactions in BankRail.
    inbound_count = sum(
        1 for tx in rt.env.bank.transactions.values()
        if tx["direction"] == "inbound"
    )
    assert inbound_count >= 2, (
        f"Expected at least 2 inbound BankRail transactions, got {inbound_count}"
    )

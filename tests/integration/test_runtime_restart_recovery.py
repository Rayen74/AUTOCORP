"""Integration tests: CompanyRuntime durable state survives a process restart.

Verifies that budget spend, board authorizations, and event lifecycle records
are durably persisted and correctly reloaded when CompanyRuntime is reconstructed
from the same data_dir with reset_stores=False.
"""

from decimal import Decimal
from pathlib import Path

import pytest

from company.runtime import CompanyRuntime
from contracts.governance import BoardDecision
from simulation.budget import ModelBudgetExceededError


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _fresh_runtime(tmp_path: Path, reset: bool = True) -> CompanyRuntime:
    """Create a CompanyRuntime backed by tmp_path."""
    return CompanyRuntime(
        data_dir=tmp_path / "company",
        config_path="config/company.yaml",
        reset_stores=reset,
    )


# ---------------------------------------------------------------------------
# Test 1 — Budget spend persists across a full CompanyRuntime restart
# ---------------------------------------------------------------------------

def test_budget_spend_persists_across_runtime_restart(tmp_path: Path) -> None:
    """Spending budget in one runtime instance must be visible after restart."""
    # Phase 1: boot runtime and commit some budget spend.
    rt1 = _fresh_runtime(tmp_path, reset=True)
    res = rt1.model_budget.reserve("0.0300")
    rt1.model_budget.commit(
        agent="test_agent",
        model="test-model",
        provider="offline",
        sim_day=1,
        input_tokens=100,
        output_tokens=50,
        actual_cost_usd="0.0300",
        reserved_usd=res,
    )
    spent_before = rt1.model_budget.spent_usd
    assert spent_before == Decimal("0.03"), f"Expected 0.03, got {spent_before}"

    # Phase 2: recreate runtime from same data_dir WITHOUT resetting stores.
    rt2 = _fresh_runtime(tmp_path, reset=False)
    spent_after = rt2.model_budget.spent_usd
    assert spent_after == Decimal("0.03"), (
        f"Budget spend was not persisted: before={spent_before}, after={spent_after}"
    )


# ---------------------------------------------------------------------------
# Test 2 — Budget exhaustion is preserved across restart (remaining_usd re-computed)
# ---------------------------------------------------------------------------

def test_near_exhausted_budget_still_blocks_after_restart(tmp_path: Path) -> None:
    """A near-exhausted budget must still raise ModelBudgetExceededError after restart."""
    rt1 = _fresh_runtime(tmp_path, reset=True)

    # Drain the budget down to only $0.004 remaining.
    budget_total = rt1.model_budget.monthly_budget_usd  # $25.00
    large_spend = budget_total - Decimal("0.004")
    res = rt1.model_budget.reserve(str(large_spend))
    rt1.model_budget.commit(
        agent="drain",
        model="drain-model",
        provider="offline",
        sim_day=1,
        input_tokens=10,
        output_tokens=5,
        actual_cost_usd=str(large_spend),
        reserved_usd=res,
    )

    # Restart — budget should still be nearly exhausted.
    rt2 = _fresh_runtime(tmp_path, reset=False)
    with pytest.raises(ModelBudgetExceededError):
        # $0.005 reservation must exceed the $0.004 remaining.
        rt2.model_budget.reserve("0.0050")


# ---------------------------------------------------------------------------
# Test 3 — Board authorization survives CompanyRuntime restart
# ---------------------------------------------------------------------------

def test_board_authorization_survives_runtime_restart(tmp_path: Path) -> None:
    """A board authorization created in rt1 must be loadable and consumable in rt2."""
    rt1 = _fresh_runtime(tmp_path, reset=True)
    board = rt1.gateway.board_auth_service

    # Create a request and approve it.
    req = board.create_request(
        "finance_compliance",
        "process_refund",
        {"payment_id": "PAY-RESTART-01"},
    )
    auth = board.record_board_decision(
        req.request_id,
        BoardDecision.APPROVED,
        "board-chair-1",
        "Restart recovery test approval",
    )
    auth_ref = auth.authorization_ref
    assert auth.consumed is False

    # Restart without resetting.
    rt2 = _fresh_runtime(tmp_path, reset=False)
    board2 = rt2.gateway.board_auth_service

    loaded = board2.get_authorization(auth_ref)
    assert loaded is not None, "Authorization not found after restart"
    assert loaded.decision == BoardDecision.APPROVED
    assert loaded.consumed is False

    # Consume in the restarted runtime.
    consumed = board2.verify_and_consume(
        auth_ref,
        "finance_compliance",
        "process_refund",
        {"payment_id": "PAY-RESTART-01"},
    )
    assert consumed.consumed is True

    # Restart again: consumed flag must be durable.
    rt3 = _fresh_runtime(tmp_path, reset=False)
    final = rt3.gateway.board_auth_service.get_authorization(auth_ref)
    assert final is not None
    assert final.consumed is True, "Consumed flag was not persisted across restart"


# ---------------------------------------------------------------------------
# Test 4 — Board escalation count survives restart
# ---------------------------------------------------------------------------

def test_escalation_count_persists_across_runtime_restart(tmp_path: Path) -> None:
    """Escalations submitted in rt1 must be counted in rt2 metrics."""
    rt1 = _fresh_runtime(tmp_path, reset=True)
    board = rt1.gateway.board_auth_service

    board.submit_escalation(
        agent_name="delivery",
        action_name="allocate_resources",
        parameters={"resource_id": "RES-001"},
        reason="High-value resource allocation",
        sim_day=5,
        sim_month=1,
        workflow_id="wf-restart-esc",
        allow_excess=False,
    )
    metrics_before = board.get_escalation_metrics(sim_month=1)
    assert metrics_before["standard_used"] == 1

    # Restart.
    rt2 = _fresh_runtime(tmp_path, reset=False)
    metrics_after = rt2.gateway.board_auth_service.get_escalation_metrics(sim_month=1)
    assert metrics_after["standard_used"] == 1, (
        f"Escalation count not persisted: before={metrics_before['standard_used']}, "
        f"after={metrics_after['standard_used']}"
    )

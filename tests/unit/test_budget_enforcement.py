"""Unit tests for ModelBudgetTracker enforcement and SQLite persistence."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

import pytest

from company.runtime import CompanyRuntime
from simulation.budget import ModelBudgetExceededError, ModelBudgetTracker


def test_budget_exhaustion_blocks_orchestrator(tmp_path: Path) -> None:
    rt = CompanyRuntime(data_dir=tmp_path / "sim", reset_stores=True)
    rt.model_budget.monthly_budget_usd = Decimal("0.0010")
    with pytest.raises(ModelBudgetExceededError):
        rt.process_event({"event_type": "compliance", "workflow_id": "wf-bud-1", "jurisdiction": "EU"})


def test_negative_reservation_rejected() -> None:
    tracker = ModelBudgetTracker("10.00")
    with pytest.raises(ValueError, match="cannot be negative"):
        tracker.reserve("-1.00")


def test_concurrent_reservations_cannot_exceed_budget() -> None:
    tracker = ModelBudgetTracker("1.00")

    def _try_reserve(_: int) -> bool:
        try:
            tracker.reserve("0.60")
            return True
        except ModelBudgetExceededError:
            return False

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_try_reserve, range(4)))
    assert results.count(True) == 1
    assert results.count(False) == 3


def test_budget_persists_across_restart(tmp_path: Path) -> None:
    db_path = tmp_path / "budget.db"
    t1 = ModelBudgetTracker("25.00", persist_path=db_path)
    res = t1.reserve("0.0100")
    t1.commit("growth", "m1", "offline", 1, 100, 50, "0.0100", res)

    t2 = ModelBudgetTracker("25.00", persist_path=db_path)
    assert t2.spent_usd == Decimal("0.01")
    assert t2.summary()["calls"] == 1

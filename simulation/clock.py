"""Accelerated & deterministic Simulation Clock for 30-day AUTOCORP runs."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class ClockState(BaseModel):
    sim_day: int = 1
    sim_hour: int = 9
    sim_month: int = 1
    total_days: int = 30
    days_per_month: int = 30
    wall_clock_seconds_per_day: float = 120.0  # 30 days * 120s = 3600s (~1 hour default)
    started_at_iso: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    completed: bool = False


class SimulationClock:
    """Persisted simulation clock supporting both accelerated wall-clock and deterministic stepping."""

    def __init__(
        self,
        total_days: int = 30,
        days_per_month: int = 30,
        wall_clock_seconds_per_day: float = 120.0,
        persist_path: str | Path | None = None,
    ) -> None:
        self.persist_path = Path(persist_path) if persist_path else None
        if self.persist_path and self.persist_path.exists():
            data = json.loads(self.persist_path.read_text(encoding="utf-8"))
            self.state = ClockState(**data)
        else:
            self.state = ClockState(
                total_days=total_days,
                days_per_month=days_per_month,
                wall_clock_seconds_per_day=wall_clock_seconds_per_day,
            )
            self._save()

    def _save(self) -> None:
        if self.persist_path:
            self.persist_path.parent.mkdir(parents=True, exist_ok=True)
            self.persist_path.write_text(self.state.model_dump_json(indent=2), encoding="utf-8")

    @property
    def day(self) -> int:
        return self.state.sim_day

    @property
    def month(self) -> int:
        return self.state.sim_month

    @property
    def month_key(self) -> str:
        return f"sim-m{self.state.sim_month}"

    def sim_timestamp(self) -> str:
        base = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
        dt = base + timedelta(days=self.state.sim_day - 1, hours=self.state.sim_hour)
        return dt.isoformat()

    def advance_day(self, days: int = 1) -> tuple[int, bool]:
        """Advance simulation day deterministically. Returns (new_day, month_rolled_over)."""
        if days < 1:
            raise ValueError("days must be >= 1")
        prev_month = self.state.sim_month
        self.state.sim_day += days
        self.state.sim_hour = 9
        self.state.sim_month = ((self.state.sim_day - 1) // self.state.days_per_month) + 1
        if self.state.sim_day > self.state.total_days:
            self.state.completed = True
        self._save()
        return self.state.sim_day, (self.state.sim_month != prev_month)

    def snapshot(self) -> dict[str, Any]:
        return self.state.model_dump(mode="json")

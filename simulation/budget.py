"""Monthly model-call budget tracker with atomic reservation and offline fallback."""

from decimal import Decimal, ROUND_HALF_UP
from threading import Lock
from typing import Any

from pydantic import BaseModel, Field


class ModelBudgetExceededError(RuntimeError):
    """Raised when a model call would exceed the monthly company model budget."""


class ModelUsageEntry(BaseModel):
    agent: str
    model: str
    provider: str
    sim_day: int
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal


class ModelBudgetTracker:
    """Tracks company-wide monthly model-call budget with atomic reserve & commit."""

    def __init__(self, monthly_budget_usd: Decimal | str = Decimal("25.00")) -> None:
        self.monthly_budget_usd = Decimal(str(monthly_budget_usd)).quantize(Decimal("0.01"))
        self._reserved_usd = Decimal("0.00")
        self._spent_usd = Decimal("0.00")
        self._entries: list[ModelUsageEntry] = []
        self._lock = Lock()

    @property
    def remaining_usd(self) -> Decimal:
        with self._lock:
            return (self.monthly_budget_usd - self._spent_usd - self._reserved_usd).quantize(Decimal("0.01"))

    @property
    def spent_usd(self) -> Decimal:
        with self._lock:
            return self._spent_usd.quantize(Decimal("0.01"))

    def reserve(self, estimated_cost_usd: Decimal | str) -> Decimal:
        """Atomically reserve budget before model execution; raises if exhausted."""
        est = Decimal(str(estimated_cost_usd)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        if est < Decimal("0"):
            raise ValueError("Estimated model cost cannot be negative.")
        with self._lock:
            if self._spent_usd + self._reserved_usd + est > self.monthly_budget_usd:
                raise ModelBudgetExceededError(
                    f"Model budget exhausted: spent={self._spent_usd}, reserved={self._reserved_usd}, "
                    f"requested={est}, limit={self.monthly_budget_usd}."
                )
            self._reserved_usd += est
            return est

    def commit(
        self,
        agent: str,
        model: str,
        provider: str,
        sim_day: int,
        input_tokens: int,
        output_tokens: int,
        actual_cost_usd: Decimal | str,
        reserved_usd: Decimal | str = Decimal("0.00"),
    ) -> ModelUsageEntry:
        """Commit actual usage and release reservation."""
        actual = Decimal(str(actual_cost_usd)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        res = Decimal(str(reserved_usd)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        with self._lock:
            self._reserved_usd = max(Decimal("0.00"), self._reserved_usd - res)
            if self._spent_usd + actual > self.monthly_budget_usd:
                raise ModelBudgetExceededError(
                    f"Cannot commit {actual}: exceeds monthly budget {self.monthly_budget_usd}."
                )
            self._spent_usd += actual
            entry = ModelUsageEntry(
                agent=agent,
                model=model,
                provider=provider,
                sim_day=sim_day,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost_usd=actual,
            )
            self._entries.append(entry)
            return entry

    def release(self, reserved_usd: Decimal | str) -> None:
        res = Decimal(str(reserved_usd)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        with self._lock:
            self._reserved_usd = max(Decimal("0.00"), self._reserved_usd - res)

    def summary(self) -> dict[str, Any]:
        with self._lock:
            by_agent: dict[str, str] = {}
            for e in self._entries:
                prev = Decimal(by_agent.get(e.agent, "0.0000"))
                by_agent[e.agent] = str((prev + e.cost_usd).quantize(Decimal("0.0001")))
            return {
                "monthly_budget_usd": str(self.monthly_budget_usd),
                "spent_usd": str(self._spent_usd.quantize(Decimal("0.01"))),
                "reserved_usd": str(self._reserved_usd.quantize(Decimal("0.01"))),
                "remaining_usd": str((self.monthly_budget_usd - self._spent_usd - self._reserved_usd).quantize(Decimal("0.01"))),
                "calls": len(self._entries),
                "by_agent_usd": by_agent,
            }

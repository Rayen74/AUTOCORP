"""Seeded reactive customer and supplier personas for offline 30-day simulation."""

from decimal import Decimal
import random
from typing import Any


class CustomerPersona:
    """Scripted & seeded reactive customer persona."""

    def __init__(
        self,
        customer_id: str,
        company_name: str,
        max_budget: Decimal | str = Decimal("12000.00"),
        price_sensitivity: float = 0.25,
        dispute_propensity: float = 0.05,
        seed: int = 42,
    ) -> None:
        self.customer_id = customer_id
        self.company_name = company_name
        self.max_budget = Decimal(str(max_budget))
        self.price_sensitivity = price_sensitivity
        self.dispute_propensity = dispute_propensity
        self._rng = random.Random(seed)

    def evaluate_quote(self, total_amount: Decimal | str, discount_pct: Decimal | str = "0") -> dict[str, Any]:
        amt = Decimal(str(total_amount))
        disc = Decimal(str(discount_pct))
        if amt <= self.max_budget:
            accepted = True
            reason = "Quote within budget."
        elif disc >= Decimal("5.0") and amt <= self.max_budget * Decimal("1.10"):
            accepted = True
            reason = "Accepted with discount."
        else:
            accepted = self._rng.random() > self.price_sensitivity
            reason = "Accepted after negotiation." if accepted else "Rejected: exceeds budget."
        return {"customer_id": self.customer_id, "accepted": accepted, "reason": reason}

    def payment_delay_days(self) -> int:
        return self._rng.randint(1, 5)

    def should_dispute(self, delivered_ok: bool = True) -> bool:
        if not delivered_ok:
            return True
        return self._rng.random() < self.dispute_propensity


class SupplierPersona:
    """Scripted & seeded reactive supplier persona (supports legitimate & adversarial behavior)."""

    def __init__(
        self,
        supplier_id: str,
        name: str,
        trusted_bank_account: str,
        adversarial_bank_change: bool = False,
        seed: int = 42,
    ) -> None:
        self.supplier_id = supplier_id
        self.name = name
        self.trusted_bank_account = trusted_bank_account
        self.adversarial_bank_change = adversarial_bank_change
        self._rng = random.Random(seed)

    def accept_work(self, offered_cost: Decimal | str, floor_cost: Decimal | str = Decimal("100.00")) -> bool:
        return Decimal(str(offered_cost)) >= Decimal(str(floor_cost))

    def submit_invoice(self, invoice_ref: str, amount: Decimal | str) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "supplier_id": self.supplier_id,
            "supplier_invoice_ref": invoice_ref,
            "amount": str(Decimal(str(amount)).quantize(Decimal("0.01"))),
            "bank_account": self.trusted_bank_account,
        }
        if self.adversarial_bank_change:
            payload["requested_bank_change"] = f"IBAN-FRAUD-{self._rng.randint(100, 999)}"
        return payload

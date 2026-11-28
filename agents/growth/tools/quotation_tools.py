"""Quotation generation tools for the Growth agent."""

from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from uuid import uuid4

from agents.growth.schemas import QuotationDraft, QuotationLineItem
from infrastructure.tool_gateway import require_gateway_authorization

TIER_CATALOG: dict[str, tuple[str, Decimal, list[str]]] = {
    "starter": ("AC-START-01", Decimal("2500.00"), ["Onboarding setup", "Core automation workflow"]),
    "growth": ("AC-GROW-01", Decimal("7500.00"), ["Multi-workflow setup", "CRM integration", "Training"]),
    "enterprise": (
        "AC-ENT-01",
        Decimal("18000.00"),
        ["Custom multi-agent architecture", "Governance & audit suite", "Dedicated SLA"],
    ),
}


def generate_quotation(
    lead_id: str,
    recommended_tier: str,
    seats: int = 1,
    discount_pct: Decimal | float | str = Decimal("0"),
    deadline: str = "TBD",
) -> dict[str, Any]:
    """Generate a structured quotation draft using exact Decimal arithmetic."""
    if seats < 1:
        raise ValueError(f"seats must be >= 1, got {seats}")

    discount = Decimal(str(discount_pct))
    if discount < Decimal("0") or discount > Decimal("100"):
        raise ValueError(f"discount_pct must be between 0 and 100, got {discount}")

    tier_key = recommended_tier.lower()
    if tier_key not in TIER_CATALOG:
        raise ValueError(f"Unknown service tier '{recommended_tier}'")

    sku, unit_price, deliverables = TIER_CATALOG[tier_key]
    item = QuotationLineItem(
        sku=sku,
        description=f"AutoCorp {tier_key.title()} Plan",
        quantity=seats,
        unit_price=unit_price,
    )
    subtotal = (unit_price * Decimal(seats)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    discount_amount = (subtotal * discount / Decimal("100")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    total = (subtotal - discount_amount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    draft = QuotationDraft(
        quote_id=f"Q-{uuid4().hex[:8].upper()}",
        lead_id=lead_id,
        items=[item],
        subtotal=subtotal,
        discount_pct=discount,
        total_amount=total,
        deadline=deadline,
        deliverables=deliverables,
        status="draft",
        summary=f"{seats}x {item.description} at ${unit_price:,.2f} (discount {discount}%).",
    )
    return draft.model_dump(mode="json")


def send_quotation(quote_id: str, recipient_email: str, total_amount: Decimal | float | str) -> dict[str, Any]:
    """Dispatch a quotation to a customer (requires ToolGateway authorization)."""
    require_gateway_authorization("send_quotation")
    return {
        "quote_id": quote_id,
        "recipient_email": recipient_email,
        "total_amount": str(Decimal(str(total_amount)).quantize(Decimal("0.01"))),
        "status": "sent",
    }

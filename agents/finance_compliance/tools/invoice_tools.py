"""Invoice management tools for Finance & Compliance (simulated offline store)."""

from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from agents.finance_compliance.schemas import Invoice, InvoiceLineItem, InvoiceStatus
from infrastructure.tool_gateway import require_gateway_authorization

_INVOICES: dict[str, Invoice] = {}
_BILLING_INDEX: dict[str, str] = {}


def reset_invoice_store() -> None:
    """Clear in-memory invoice store (for isolated tests)."""
    _INVOICES.clear()
    _BILLING_INDEX.clear()


def create_invoice(
    project_id: str,
    customer_id: str,
    quotation_id: str,
    billing_event_id: str,
    subtotal: Decimal | str | float,
    tax_rate: Decimal | str | float = Decimal("0.00"),
    currency: str = "USD",
    deliverables: list[str] | None = None,
    evidence_references: list[str] | None = None,
) -> dict[str, Any]:
    """Create and issue an invoice for a verified completed milestone."""
    require_gateway_authorization("create_invoice")

    if billing_event_id in _BILLING_INDEX:
        existing_id = _BILLING_INDEX[billing_event_id]
        raise ValueError(
            f"Duplicate invoice blocked: billing_event_id '{billing_event_id}' already invoiced ({existing_id})."
        )

    sub_dec = Decimal(str(subtotal)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    rate_dec = Decimal(str(tax_rate))
    if sub_dec <= Decimal("0.00"):
        raise ValueError("Invoice subtotal must be > 0.")
    if rate_dec < Decimal("0.00"):
        raise ValueError("Tax rate cannot be negative.")

    tax_amt = (sub_dec * rate_dec).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    total_amt = (sub_dec + tax_amt).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    items = [
        InvoiceLineItem(description=d, quantity=1, unit_price=sub_dec if i == 0 else Decimal("0.00"))
        for i, d in enumerate(deliverables or ["Approved project deliverables"])
    ]

    inv = Invoice(
        project_id=project_id,
        customer_id=customer_id,
        quotation_id=quotation_id,
        billing_event_id=billing_event_id,
        currency=currency,
        line_items=items,
        subtotal=sub_dec,
        tax_rate=rate_dec,
        tax_amount=tax_amt,
        total_amount=total_amt,
        status=InvoiceStatus.ISSUED,
        evidence_references=list(evidence_references or []),
    )
    _INVOICES[inv.invoice_id] = inv
    _BILLING_INDEX[billing_event_id] = inv.invoice_id
    return inv.model_dump(mode="json")


def get_invoice(invoice_id: str) -> dict[str, Any] | None:
    """Retrieve an invoice record by ID."""
    require_gateway_authorization("get_invoice")
    inv = _INVOICES.get(invoice_id)
    return inv.model_dump(mode="json") if inv else None

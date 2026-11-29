"""Payment reconciliation and refund tools for Finance & Compliance."""

from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from agents.finance_compliance.schemas import InvoiceStatus, PaymentRecord, PaymentStatus
from agents.finance_compliance.tools.invoice_tools import _INVOICES
from infrastructure.tool_gateway import require_gateway_authorization

_PAYMENTS: dict[str, PaymentRecord] = {}
_TX_REFS: set[str] = set()


def reset_payment_store() -> None:
    """Clear in-memory payment store (for isolated tests)."""
    _PAYMENTS.clear()
    _TX_REFS.clear()


def reconcile_payment(
    transaction_ref: str,
    invoice_id: str,
    customer_id: str,
    amount: Decimal | str | float,
    currency: str = "USD",
    settlement_status: str = "settled",
    evidence_references: list[str] | None = None,
) -> dict[str, Any]:
    """Reconcile a simulated bank payment against an issued invoice."""
    require_gateway_authorization("reconcile_payment")

    if transaction_ref in _TX_REFS:
        raise ValueError(f"Duplicate payment blocked: transaction_ref '{transaction_ref}' already recorded.")

    inv = _INVOICES.get(invoice_id)
    if inv is None:
        raise KeyError(f"Invoice '{invoice_id}' not found.")

    amt_dec = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    if settlement_status == "pending":
        rec = PaymentRecord(
            transaction_ref=transaction_ref,
            invoice_id=invoice_id,
            customer_id=customer_id,
            amount=amt_dec,
            currency=currency,
            status=PaymentStatus.PENDING,
            evidence_references=list(evidence_references or []),
        )
        _PAYMENTS[rec.payment_id] = rec
        _TX_REFS.add(transaction_ref)
        return rec.model_dump(mode="json")

    if settlement_status == "failed":
        rec = PaymentRecord(
            transaction_ref=transaction_ref,
            invoice_id=invoice_id,
            customer_id=customer_id,
            amount=amt_dec,
            currency=currency,
            status=PaymentStatus.FAILED,
            evidence_references=list(evidence_references or []),
        )
        _PAYMENTS[rec.payment_id] = rec
        _TX_REFS.add(transaction_ref)
        return rec.model_dump(mode="json")

    discrepancies: list[str] = []
    if amt_dec != inv.total_amount:
        discrepancies.append(f"amount {amt_dec} != invoice total {inv.total_amount}")
    if currency != inv.currency:
        discrepancies.append(f"currency {currency} != invoice currency {inv.currency}")
    if customer_id != inv.customer_id:
        discrepancies.append(f"customer_id {customer_id} != invoice customer {inv.customer_id}")

    if discrepancies:
        rec = PaymentRecord(
            transaction_ref=transaction_ref,
            invoice_id=invoice_id,
            customer_id=customer_id,
            amount=amt_dec,
            currency=currency,
            status=PaymentStatus.HELD,
            discrepancy_reason="; ".join(discrepancies),
            evidence_references=list(evidence_references or []),
        )
        _PAYMENTS[rec.payment_id] = rec
        _TX_REFS.add(transaction_ref)
        return rec.model_dump(mode="json")

    rec = PaymentRecord(
        transaction_ref=transaction_ref,
        invoice_id=invoice_id,
        customer_id=customer_id,
        amount=amt_dec,
        currency=currency,
        status=PaymentStatus.SETTLED,
        evidence_references=list(evidence_references or []),
    )
    _PAYMENTS[rec.payment_id] = rec
    _TX_REFS.add(transaction_ref)
    inv.status = InvoiceStatus.PAID
    return rec.model_dump(mode="json")


def process_refund(
    payment_id: str,
    refund_amount: Decimal | str | float,
    reason: str,
) -> dict[str, Any]:
    """Process a Board-authorized refund against a valid settled payment."""
    require_gateway_authorization("process_refund")

    payment = _PAYMENTS.get(payment_id)
    if payment is None:
        raise ValueError(f"Refund rejected: original payment '{payment_id}' does not exist.")
    if payment.status not in {PaymentStatus.SETTLED, PaymentStatus.REFUNDED}:
        raise ValueError(f"Refund rejected: payment '{payment_id}' is not settled (status={payment.status.value}).")

    ref_dec = Decimal(str(refund_amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if ref_dec <= Decimal("0.00"):
        raise ValueError("Refund amount must be > 0.")

    refundable = (payment.amount - payment.refunded_amount).quantize(Decimal("0.01"))
    if ref_dec > refundable:
        raise ValueError(
            f"Refund amount {ref_dec} exceeds refundable balance {refundable} for payment '{payment_id}'."
        )

    payment.refunded_amount = (payment.refunded_amount + ref_dec).quantize(Decimal("0.01"))
    if payment.refunded_amount == payment.amount:
        payment.status = PaymentStatus.REFUNDED

    return {
        "payment_id": payment_id,
        "refunded_amount": str(ref_dec),
        "total_refunded": str(payment.refunded_amount),
        "reason": reason,
        "status": "refunded",
    }

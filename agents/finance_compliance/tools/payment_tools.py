"""Payment reconciliation and refund tools for Finance & Compliance."""

from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from agents.finance_compliance.schemas import InvoiceStatus, PaymentRecord, PaymentStatus
from agents.finance_compliance.tools.invoice_tools import _INVOICES
from infrastructure.tool_gateway import require_gateway_authorization

_PAYMENTS: dict[str, PaymentRecord] = {}
_TX_REFS: set[str] = set()
# Tracks bank transaction refs already consumed by a reconciliation;
# prevents the same bank transaction from settling two different payments.
_CONSUMED_TX_REFS: set[str] = set()
_ACTIVE_BANK_RAIL: Any | None = None


def set_active_bank_rail(bank_rail: Any | None) -> None:
    """Bind the authoritative BankRailAdapter for settlement verification."""
    global _ACTIVE_BANK_RAIL
    _ACTIVE_BANK_RAIL = bank_rail


def get_active_bank_rail() -> Any | None:
    """Return the currently bound BankRailAdapter, if any."""
    return _ACTIVE_BANK_RAIL


def reset_payment_store() -> None:
    """Clear in-memory payment store (for isolated tests)."""
    global _ACTIVE_BANK_RAIL
    _PAYMENTS.clear()
    _TX_REFS.clear()
    _CONSUMED_TX_REFS.clear()
    _ACTIVE_BANK_RAIL = None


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

    if settlement_status == "settled":
        # FAIL-CLOSED: BankRail MUST be bound for settlement verification.
        if _ACTIVE_BANK_RAIL is None:
            raise ValueError(
                "BankRail adapter required for settlement verification but not bound. "
                "Cannot reconcile settlement without authoritative BankRail."
            )
        # Prevent same bank transaction from being consumed by two reconciliations.
        if transaction_ref in _CONSUMED_TX_REFS:
            raise ValueError(
                f"Settlement rejected: bank transaction '{transaction_ref}' has already been consumed "
                "by a prior reconciliation. Duplicate settlement blocked."
            )
        bank_tx = _ACTIVE_BANK_RAIL.get_transaction(transaction_ref)
        if bank_tx is None:
            raise ValueError(
                f"Settlement rejected: transaction '{transaction_ref}' not found or not settled on authoritative BankRail."
            )
        if bank_tx.get("settlement_status") != "settled":
            raise ValueError(
                f"Settlement rejected: transaction '{transaction_ref}' status is "
                f"'{bank_tx.get('settlement_status')}' on authoritative BankRail (expected 'settled')."
            )
        # Verify amount.
        bank_amount = Decimal(str(bank_tx.get("amount", "0"))).quantize(Decimal("0.01"))
        if bank_amount != amt_dec:
            raise ValueError(
                f"Settlement rejected: BankRail amount {bank_amount} != claimed {amt_dec}."
            )
        # Verify currency.
        if bank_tx.get("currency") != currency:
            raise ValueError(
                f"Settlement rejected: BankRail currency {bank_tx.get('currency')} != claimed {currency}."
            )
        # Verify transaction direction: customer payments must be inbound.
        tx_direction = bank_tx.get("direction")
        if tx_direction is not None and tx_direction != "inbound":
            raise ValueError(
                f"Settlement rejected: expected inbound transaction, got direction='{tx_direction}' "
                f"for transaction '{transaction_ref}'."
            )
        # Verify payer identity matches customer_id when provided.
        tx_party = bank_tx.get("party_id")
        if tx_party is not None and tx_party != customer_id:
            raise ValueError(
                f"Settlement rejected: BankRail party_id '{tx_party}' != claimed customer_id '{customer_id}'."
            )
        # Verify invoice association when provided.
        tx_invoice = bank_tx.get("invoice_id")
        if tx_invoice is not None and tx_invoice != invoice_id:
            raise ValueError(
                f"Settlement rejected: BankRail invoice_id '{tx_invoice}' != claimed invoice_id '{invoice_id}'."
            )
        # Mark this bank transaction as consumed to prevent re-use.
        _CONSUMED_TX_REFS.add(transaction_ref)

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
    sim_day: int = 1,
    post_journal: bool = False,
) -> dict[str, Any]:
    """Process a Board-authorized refund against a valid settled payment.

    Requires authoritative BankRail; creates an outbound BankRail refund transaction
    and posts DR revenue / CR cash accounting entries.
    Prevents duplicate refunds exceeding the original payment amount.
    """
    require_gateway_authorization("process_refund")

    if _ACTIVE_BANK_RAIL is None:
        raise ValueError(
            "BankRail adapter required for refund execution but not bound. "
            "Cannot issue refund without authoritative BankRail."
        )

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

    # Create authoritative outbound BankRail refund transaction.
    refund_tx_ref = f"REFUND-{payment_id}-{int((payment.refunded_amount + ref_dec) * 100)}"
    _ACTIVE_BANK_RAIL.record_settlement(
        transaction_ref=refund_tx_ref,
        direction="refund",
        amount=str(ref_dec),
        currency=payment.currency,
        sim_day=sim_day,
        party_id=payment.customer_id,
        invoice_id=payment.invoice_id,
    )

    # Optional standalone journal posting (nodes.py posts via gateway.execute).
    je_ref = f"REFUND-JE-{payment_id}-{int((payment.refunded_amount + ref_dec) * 100)}"
    if post_journal:
        from agents.finance_compliance.tools.ledger_tools import _POSTED_REFS, post_journal_entry
        if je_ref not in _POSTED_REFS:
            post_journal_entry(
                reference_id=je_ref,
                description=f"Customer refund for payment {payment_id}: {reason}",
                lines=[
                    {"account": "revenue", "debit": str(ref_dec), "credit": "0.00"},
                    {"account": "cash", "debit": "0.00", "credit": str(ref_dec)},
                ],
            )

    payment.refunded_amount = (payment.refunded_amount + ref_dec).quantize(Decimal("0.01"))
    if payment.refunded_amount == payment.amount:
        payment.status = PaymentStatus.REFUNDED

    return {
        "payment_id": payment_id,
        "refunded_amount": str(ref_dec),
        "total_refunded": str(payment.refunded_amount),
        "bank_transaction_ref": refund_tx_ref,
        "journal_ref": je_ref,
        "reason": reason,
        "status": "refunded",
    }

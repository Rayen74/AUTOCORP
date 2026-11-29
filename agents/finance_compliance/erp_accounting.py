"""ERP & Accounting Operations specialist module for Finance & Compliance."""

from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from agents.finance_compliance.tools.ledger_tools import _BALANCES, _JOURNAL, post_journal_entry
from infrastructure.tool_gateway import require_gateway_authorization

CHART_OF_ACCOUNTS: dict[str, str] = {
    "cash": "asset",
    "accounts_receivable": "asset",
    "revenue": "revenue",
    "vat_payable": "liability",
    "accounts_payable": "liability",
    "expenses": "expense",
    "credit_notes": "contra_revenue",
}

_CLOSED_PERIODS: set[int] = set()
_CREDIT_NOTES: dict[str, dict[str, Any]] = {}


def reset_erp_stores() -> None:
    """Clear ERP period-close and credit-note stores (for isolated tests)."""
    _CLOSED_PERIODS.clear()
    _CREDIT_NOTES.clear()


def validate_commercial_margin(
    quoted_price: Decimal | str,
    estimated_cost: Decimal | str,
    min_margin_pct: Decimal | str = Decimal("20.0"),
    discount_pct: Decimal | str = Decimal("0.0"),
    max_auto_discount_pct: Decimal | str = Decimal("10.0"),
) -> dict[str, Any]:
    """Evaluate quotation pricing, gross margin, and delegated discount limits."""
    price = Decimal(str(quoted_price)).quantize(Decimal("0.01"))
    cost = Decimal(str(estimated_cost)).quantize(Decimal("0.01"))
    min_margin = Decimal(str(min_margin_pct))
    disc = Decimal(str(discount_pct))
    max_disc = Decimal(str(max_auto_discount_pct))

    if price <= Decimal("0.00"):
        return {"approved": False, "reason": "Quoted price must be positive.", "margin_pct": "0.00"}

    margin_pct = (((price - cost) / price) * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    reasons: list[str] = []
    if margin_pct < min_margin:
        reasons.append(f"Gross margin {margin_pct}% is below minimum {min_margin}%.")
    if disc > max_disc:
        reasons.append(f"Discount {disc}% exceeds delegated authority ({max_disc}%).")

    return {
        "approved": len(reasons) == 0,
        "margin_pct": str(margin_pct),
        "discount_pct": str(disc),
        "reasons": reasons,
        "reason": "; ".join(reasons) if reasons else "Commercial pricing and margin validated.",
    }


def match_three_way(
    po_amount: Decimal | str,
    receipt_amount: Decimal | str,
    invoice_amount: Decimal | str,
    po_supplier_id: str,
    invoice_supplier_id: str,
    tolerance_usd: Decimal | str = Decimal("0.01"),
) -> dict[str, Any]:
    """Perform 3-way Purchase Order / Delivery Receipt / Supplier Invoice matching."""
    require_gateway_authorization("match_three_way")
    po = Decimal(str(po_amount)).quantize(Decimal("0.01"))
    rec = Decimal(str(receipt_amount)).quantize(Decimal("0.01"))
    inv = Decimal(str(invoice_amount)).quantize(Decimal("0.01"))
    tol = Decimal(str(tolerance_usd))

    mismatches: list[str] = []
    if po_supplier_id != invoice_supplier_id:
        mismatches.append(f"supplier_id mismatch: PO={po_supplier_id} != Invoice={invoice_supplier_id}")
    if abs(inv - po) > tol:
        mismatches.append(f"invoice {inv} != PO {po}")
    if abs(inv - rec) > tol:
        mismatches.append(f"invoice {inv} != delivery receipt {rec}")

    return {
        "matched": len(mismatches) == 0,
        "mismatches": mismatches,
        "po_amount": str(po),
        "receipt_amount": str(rec),
        "invoice_amount": str(inv),
    }


def record_credit_note(
    credit_note_id: str,
    invoice_id: str,
    subtotal: Decimal | str,
    tax_amount: Decimal | str = Decimal("0.00"),
) -> dict[str, Any]:
    """Post a balanced credit-note reversal against Revenue, VAT Payable, and AR."""
    require_gateway_authorization("record_credit_note")
    if credit_note_id in _CREDIT_NOTES:
        raise ValueError(f"Duplicate credit note '{credit_note_id}' blocked.")
    sub = Decimal(str(subtotal)).quantize(Decimal("0.01"))
    tax = Decimal(str(tax_amount)).quantize(Decimal("0.01"))
    total = (sub + tax).quantize(Decimal("0.01"))
    if total <= Decimal("0.00"):
        raise ValueError("Credit note total must be positive.")

    lines = [
        {"account": "revenue", "debit": str(sub), "credit": "0.00"},
        {"account": "accounts_receivable", "debit": "0.00", "credit": str(total)},
    ]
    if tax > Decimal("0.00"):
        lines.append({"account": "vat_payable", "debit": str(tax), "credit": "0.00"})

    entry = post_journal_entry(
        reference_id=f"CN-{credit_note_id}",
        description=f"Credit note {credit_note_id} for invoice {invoice_id}",
        lines=lines,
    )
    rec = {
        "credit_note_id": credit_note_id,
        "invoice_id": invoice_id,
        "subtotal": str(sub),
        "tax_amount": str(tax),
        "total": str(total),
        "journal_entry_id": entry["entry_id"],
    }
    _CREDIT_NOTES[credit_note_id] = rec
    return rec


def close_accounting_period(sim_month: int) -> dict[str, Any]:
    """Close an accounting period after verifying Trial Balance consistency."""
    require_gateway_authorization("close_accounting_period")
    if sim_month in _CLOSED_PERIODS:
        raise ValueError(f"Accounting period month {sim_month} is already closed.")
    consistency = verify_ledger_consistency()
    if not consistency["balanced"]:
        raise ValueError(f"Cannot close period {sim_month}: ledger unbalanced ({consistency}).")
    _CLOSED_PERIODS.add(sim_month)
    return {
        "sim_month": sim_month,
        "status": "closed",
        "trial_balance": consistency,
    }


def is_period_closed(sim_month: int) -> bool:
    return sim_month in _CLOSED_PERIODS


def verify_ledger_consistency() -> dict[str, Any]:
    """Verify Trial Balance across all posted journal entries (total debits == total credits)."""
    total_debits = Decimal("0.00")
    total_credits = Decimal("0.00")
    for entry in _JOURNAL:
        for ln in entry.lines:
            total_debits += ln.debit
            total_credits += ln.credit
    return {
        "balanced": total_debits == total_credits,
        "total_debits": str(total_debits.quantize(Decimal("0.01"))),
        "total_credits": str(total_credits.quantize(Decimal("0.01"))),
        "journal_count": len(_JOURNAL),
        "balances": {k: str(v.quantize(Decimal("0.01"))) for k, v in _BALANCES.items()},
    }

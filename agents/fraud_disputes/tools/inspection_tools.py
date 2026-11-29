"""Read-only inspection and risk-control tools for the Fraud & Disputes Specialist Agent."""

from typing import Any

from agents.finance_compliance.tools.invoice_tools import _BILLING_INDEX, _INVOICES
from agents.finance_compliance.tools.ledger_tools import (
    _BALANCES,
    _EXPENSES,
    _JOURNAL,
    _POSTED_REFS,
    _SUPPLIER_INVOICES,
    _TRUSTED_SUPPLIERS,
)
from agents.finance_compliance.tools.payment_tools import _PAYMENTS, _TX_REFS
from agents.fraud_disputes.schemas import TransactionHoldRecord
from infrastructure.tool_gateway import require_gateway_authorization

# Append-only investigation history and active hold records (never overwritten)
_INVESTIGATIONS: list[dict[str, Any]] = []
_HOLDS: dict[str, TransactionHoldRecord] = {}


def reset_fraud_stores() -> None:
    """Clear in-memory investigation and hold stores (for isolated test runs)."""
    _INVESTIGATIONS.clear()
    _HOLDS.clear()


def inspect_invoice_records(
    invoice_id: str | None = None,
    project_id: str | None = None,
    billing_event_id: str | None = None,
) -> dict[str, Any]:
    """Read-only inspection of Finance invoice records."""
    require_gateway_authorization("inspect_invoice_records")
    invoices = [inv.model_dump(mode="json") for inv in _INVOICES.values()]
    if invoice_id:
        invoices = [i for i in invoices if i["invoice_id"] == invoice_id]
    if project_id:
        invoices = [i for i in invoices if i["project_id"] == project_id]
    if billing_event_id:
        invoices = [i for i in invoices if i["billing_event_id"] == billing_event_id]
    return {
        "invoices": invoices,
        "billing_index": dict(_BILLING_INDEX),
    }


def inspect_payment_records(
    payment_id: str | None = None,
    transaction_ref: str | None = None,
    invoice_id: str | None = None,
) -> dict[str, Any]:
    """Read-only inspection of Finance payment and bank reconciliation records."""
    require_gateway_authorization("inspect_payment_records")
    payments = [p.model_dump(mode="json") for p in _PAYMENTS.values()]
    if payment_id:
        payments = [p for p in payments if p["payment_id"] == payment_id]
    if transaction_ref:
        payments = [p for p in payments if p["transaction_ref"] == transaction_ref]
    if invoice_id:
        payments = [p for p in payments if p["invoice_id"] == invoice_id]
    return {
        "payments": payments,
        "recorded_tx_refs": sorted(_TX_REFS),
    }


def inspect_supplier_records(
    supplier_id: str | None = None,
    supplier_invoice_ref: str | None = None,
) -> dict[str, Any]:
    """Read-only inspection of trusted supplier registry, expenses, and supplier invoices."""
    require_gateway_authorization("inspect_supplier_records")
    expenses = [e.model_dump(mode="json") for e in _EXPENSES.values()]
    if supplier_id:
        expenses = [e for e in expenses if e["supplier_id"] == supplier_id]
    if supplier_invoice_ref:
        expenses = [e for e in expenses if e["supplier_invoice_ref"] == supplier_invoice_ref]

    trusted = dict(_TRUSTED_SUPPLIERS)
    if supplier_id:
        trusted = {supplier_id: _TRUSTED_SUPPLIERS[supplier_id]} if supplier_id in _TRUSTED_SUPPLIERS else {}

    return {
        "trusted_suppliers": trusted,
        "expenses": expenses,
        "recorded_supplier_invoices": [
            {"supplier_id": sid, "supplier_invoice_ref": ref}
            for sid, ref in sorted(_SUPPLIER_INVOICES)
        ],
    }


def inspect_ledger_entries(reference_id: str | None = None) -> dict[str, Any]:
    """Read-only inspection of double-entry journal entries and current balances."""
    require_gateway_authorization("inspect_ledger_entries")
    entries = [j.model_dump(mode="json") for j in _JOURNAL]
    if reference_id:
        entries = [e for e in entries if e["reference_id"] == reference_id]
    return {
        "journal_entries": entries,
        "posted_refs": sorted(_POSTED_REFS),
        "balances": {k: str(v) for k, v in _BALANCES.items()},
    }


def inspect_delivery_records(
    project_id: str | None = None,
    supporting_records: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Read-only inspection of Delivery completion & verification records."""
    require_gateway_authorization("inspect_delivery_records")
    # Also check Delivery's in-memory project store if present
    delivery_projects: dict[str, Any] = {}
    try:
        from agents.delivery.tools.project_tools import _PROJECTS  # type: ignore[attr-defined]
        for pid, proj in _PROJECTS.items():
            if project_id is None or pid == project_id:
                delivery_projects[pid] = proj.model_dump(mode="json") if hasattr(proj, "model_dump") else dict(proj)
    except Exception:
        pass

    return {
        "delivery_projects": delivery_projects,
        "submitted_delivery_record": (supporting_records or {}).get("delivery_result"),
    }


def inspect_quotation_records(
    quotation_id: str | None = None,
    supporting_records: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Read-only inspection of Growth quotation / CRM records."""
    require_gateway_authorization("inspect_quotation_records")
    return {
        "quotation_id": quotation_id,
        "submitted_quotation": (supporting_records or {}).get("quotation"),
        "submitted_handoff": (supporting_records or {}).get("handoff"),
    }


def record_investigation_finding(investigation_result: dict[str, Any]) -> dict[str, Any]:
    """Append an immutable investigation record to the Fraud & Disputes history."""
    require_gateway_authorization("record_investigation_finding")
    _INVESTIGATIONS.append(dict(investigation_result))
    return {"recorded": True, "total_investigations": len(_INVESTIGATIONS)}


def recommend_transaction_hold(
    investigation_id: str,
    transaction_id: str,
    action_type: str,
    reason: str,
    evidence_refs: list[str] | None = None,
) -> dict[str, Any]:
    """Record an authorized HOLD or BLOCK recommendation/control for a transaction."""
    require_gateway_authorization("recommend_transaction_hold")
    hold = TransactionHoldRecord(
        investigation_id=investigation_id,
        transaction_id=transaction_id,
        action_type=action_type,
        reason=reason,
        evidence_refs=list(evidence_refs or []),
    )
    _HOLDS[hold.hold_id] = hold
    return hold.model_dump(mode="json")

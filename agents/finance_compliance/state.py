"""Typed state definition for the Finance & Compliance agent workflow."""

from typing import Any, TypedDict


class FinanceState(TypedDict, total=False):
    """State passed across Finance & Compliance workflow nodes."""

    workflow_id: str
    event_type: str  # "invoice" | "payment" | "expense" | "refund" | "compliance"
    status: str
    error: str | None

    # Input payloads
    delivery_result: dict[str, Any] | None
    handoff_result: dict[str, Any] | None
    bank_event: dict[str, Any] | None
    expense_request: dict[str, Any] | None
    refund_request: dict[str, Any] | None
    jurisdiction: str
    tax_rates: dict[str, str]

    # Outputs
    invoice: dict[str, Any] | None
    payment: dict[str, Any] | None
    expense: dict[str, Any] | None
    journal_entries: list[dict[str, Any]]
    compliance: dict[str, Any] | None
    risks: list[dict[str, Any]]
    balances: dict[str, str]

    # Governance & provenance
    board_auth_refs: dict[str, str]
    pending_approval_requests: list[dict[str, Any]]
    authorization_references: list[str]
    evidence: list[dict[str, Any]]
    evidence_references: list[str]
    finance_result: dict[str, Any] | None

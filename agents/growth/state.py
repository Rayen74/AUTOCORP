"""Typed state definition for the Growth agent workflow."""

from typing import Any, TypedDict


class GrowthState(TypedDict, total=False):
    """State passed across Growth agent workflow nodes."""

    run_id: str
    lead: dict[str, Any]
    qualification: dict[str, Any]
    quotation: dict[str, Any]
    email_draft: dict[str, Any]
    crm_record: dict[str, Any]
    evidence: list[dict[str, Any]]
    authorization_references: list[str]
    clarification_questions: list[str]
    handoff: dict[str, Any] | None
    customer_accepted: bool
    approval_required: bool
    approved: bool
    status: str
    error: str | None

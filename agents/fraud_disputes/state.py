"""LangGraph state definition for the Fraud & Disputes Specialist Agent."""

from typing import Any, TypedDict


class FraudDisputesState(TypedDict, total=False):
    workflow_id: str
    investigation_id: str
    event_type: str
    transaction_id: str
    requesting_agent: str
    payload: dict[str, Any]
    supporting_records: dict[str, Any]
    untrusted_messages: list[str]
    request_board_escalation: bool
    blocking_authority_enabled: bool
    evidence: list[dict[str, Any]]
    retrieved_records: dict[str, Any]
    injection_flags: list[str]
    findings: list[dict[str, Any]]
    policy_references: list[str]
    missing_information: list[str]
    recommended_actions: list[str]
    risk_level: str
    risk_score: float | None
    confidence: float | None
    decision: str
    invoice_classification: str | None
    authorization_required: bool
    authorization_reference: str | None
    pending_approval_requests: list[dict[str, Any]]
    hold_record: dict[str, Any] | None
    escalation_quota_remaining: int | None
    explanation: str
    investigation_status: str
    result: dict[str, Any]
    status: str
    error: str | None

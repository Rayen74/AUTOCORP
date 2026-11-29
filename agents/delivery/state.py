"""Typed state definition for the Delivery agent workflow."""

from typing import Any, TypedDict


class DeliveryState(TypedDict, total=False):
    """State passed across Delivery agent workflow nodes."""

    # Workflow information
    workflow_id: str
    handoff_id: str
    current_node: str
    status: str
    current_iteration: int
    rework_count: int
    max_rework_cycles: int
    error: str | None

    # Project information
    handoff: dict[str, Any]
    project_id: str
    customer_id: str
    quotation_id: str
    approved_scope: str
    deliverables: list[str]
    deadline: str
    currency: str
    approved_budget: str

    # Planning information
    delivery_plan: dict[str, Any]
    tasks: list[dict[str, Any]]
    dependencies: dict[str, list[str]]
    resource_requirements: list[dict[str, Any]]
    feasibility: dict[str, Any]
    clarification_questions: list[str]
    scope_change_request: dict[str, Any] | None

    # Execution information
    current_task: str | None
    completed_tasks: list[str]
    failed_tasks: list[str]
    task_results: dict[str, Any]
    resource_allocations: list[dict[str, Any]]
    execution_attempts: int

    # Governance information
    policy_version: str
    authorization_references: list[str]
    board_auth_refs: dict[str, str]
    pending_approval_requests: list[dict[str, Any]]
    pending_authorization_request: dict[str, Any] | None
    authorization_status: str
    spending_total: str

    # Evidence & audit information
    evidence: list[dict[str, Any]]
    evidence_references: list[str]
    verification_results: dict[str, Any]
    audit_event_references: list[str]

    # Output
    delivery_result: dict[str, Any] | None
    handoff_result: dict[str, Any] | None

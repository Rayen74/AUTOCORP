"""Structured workflow outcome contracts for AUTOCORP."""

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class WorkflowStatus(str, Enum):
    """Canonical lifecycle outcome statuses for workflows and agent runs."""

    SUCCESS = "success"
    RETRYABLE_FAILURE = "retryable_failure"
    TERMINAL_FAILURE = "terminal_failure"
    POLICY_BLOCKED = "policy_blocked"
    WAITING_FOR_BOARD = "waiting_for_board"
    WAITING_FOR_CUSTOMER = "waiting_for_customer"
    WAITING_FOR_EVIDENCE = "waiting_for_evidence"
    COMPENSATION_REQUIRED = "compensation_required"


class WorkflowOutcome(BaseModel):
    """Structured outcome returned by CompanyOrchestrator and agent subgraphs."""

    workflow_id: str
    status: WorkflowStatus
    summary: str = ""
    reason: str | None = None
    agent_name: str = "company_orchestrator"
    evidence_references: list[str] = Field(default_factory=list)
    authorization_references: list[str] = Field(default_factory=list)
    execution_receipt_ids: list[str] = Field(default_factory=list)
    retryable: bool = False
    compensation_needed: bool = False
    data: dict[str, Any] = Field(default_factory=dict)
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

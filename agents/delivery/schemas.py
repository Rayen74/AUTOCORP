"""Pydantic schemas and enums for the Delivery agent domain."""

from decimal import Decimal
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class ProjectLifecycleStatus(str, Enum):
    RECEIVED = "RECEIVED"
    VALIDATING = "VALIDATING"
    REJECTED = "REJECTED"
    FEASIBILITY_CHECK = "FEASIBILITY_CHECK"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    INFEASIBLE = "INFEASIBLE"
    PLANNED = "PLANNED"
    AWAITING_AUTHORIZATION = "AWAITING_AUTHORIZATION"
    READY = "READY"
    IN_PROGRESS = "IN_PROGRESS"
    QUALITY_CHECK = "QUALITY_CHECK"
    REWORK = "REWORK"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class TaskStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    REWORK = "rework"


class FeasibilityStatus(str, Enum):
    FEASIBLE = "feasible"
    INFEASIBLE = "infeasible"
    UNCLEAR = "unclear"


class DeliveryTask(BaseModel):
    """Structured task decomposed from an approved deliverable."""

    task_id: str
    project_id: str
    deliverable: str
    title: str
    description: str
    required_inputs: list[str] = Field(default_factory=list)
    expected_output: str
    dependencies: list[str] = Field(default_factory=list)
    priority: str = "normal"
    estimated_effort_days: Decimal = Decimal("1.0")
    status: TaskStatus = TaskStatus.PENDING
    evidence_references: list[str] = Field(default_factory=list)


class ResourceRequirement(BaseModel):
    """Resource or contractor requirement for project execution."""

    resource_id: str
    resource_type: str
    purpose: str
    quantity: int = Field(ge=1, default=1)
    required_date: str
    estimated_cost: Decimal = Decimal("0.00")
    availability_status: str = "unknown"
    authorization_status: str = "pending"


class DeliveryPlan(BaseModel):
    """Structured execution plan built from approved deliverables."""

    project_id: str
    handoff_id: str
    original_scope: str
    planned_tasks: list[DeliveryTask] = Field(default_factory=list)
    dependencies: dict[str, list[str]] = Field(default_factory=dict)
    required_resources: list[ResourceRequirement] = Field(default_factory=list)
    proposed_schedule: dict[str, Any] = Field(default_factory=dict)
    feasibility_status: FeasibilityStatus = FeasibilityStatus.UNCLEAR
    identified_risks: list[str] = Field(default_factory=list)


class FeasibilityAssessment(BaseModel):
    """Outcome of deadline, resource, scope, and budget feasibility checks."""

    status: FeasibilityStatus
    deadline_feasible: bool
    resource_available: bool
    scope_complete: bool
    budget_ok: bool
    total_estimated_days: Decimal = Decimal("0")
    available_days: int = 0
    identified_risks: list[str] = Field(default_factory=list)
    supporting_evidence: list[str] = Field(default_factory=list)
    recommendation: str


class ScopeChangeRequest(BaseModel):
    """Structured escalation returned to Growth when scope creep is detected."""

    project_id: str
    handoff_id: str
    approved_deliverables: list[str]
    requested_additional_deliverables: list[str]
    reason: str
    requires_growth_reapproval: bool = True


class DeliveryResult(BaseModel):
    """Structured final output returned by the Delivery agent."""

    project_id: str
    handoff_id: str
    final_status: ProjectLifecycleStatus
    completed_tasks: list[str] = Field(default_factory=list)
    completed_deliverables: list[str] = Field(default_factory=list)
    failed_or_outstanding: list[str] = Field(default_factory=list)
    actual_costs: Decimal = Decimal("0.00")
    verification_evidence: list[str] = Field(default_factory=list)
    completion_summary: str

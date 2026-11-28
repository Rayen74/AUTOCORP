"""Handoff and provenance contracts for inter-agent delegation and escalation."""

from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


class TrustLevel(str, Enum):
    """Trust classification for data and evidence provenance."""

    TRUSTED = "trusted"
    UNTRUSTED = "untrusted"


class EvidenceRecord(BaseModel):
    """Provenance record for external or internal information."""

    reference_id: str = Field(default_factory=lambda: f"ev-{uuid4().hex[:8]}")
    source: str
    trust_level: TrustLevel = TrustLevel.UNTRUSTED
    summary: str
    captured_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class HandoffStatus(str, Enum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    COMPLETED = "completed"
    REJECTED = "rejected"


class HandoffRequest(BaseModel):
    """Structured payload passed when an agent hands off work."""

    handoff_id: str = Field(default_factory=lambda: str(uuid4()))
    workflow_id: str
    source_agent: str
    target_agent: str
    customer_id: str
    quotation_id: str
    service: str
    approved_scope: str
    deliverables: list[str] = Field(default_factory=list)
    price: Decimal
    currency: str = "USD"
    deadline: str
    customer_acceptance_status: str
    evidence_references: list[str] = Field(default_factory=list)
    authorization_references: list[str] = Field(default_factory=list)
    policy_version: str = "2026.11"
    task_type: str = "delivery_handoff"
    summary: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    priority: str = "normal"
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    def validate_for_delivery(self) -> None:
        """Ensure all mandatory validations and customer acceptance are present."""
        if self.customer_acceptance_status != "accepted":
            raise ValueError("Cannot hand off to Delivery without customer acceptance.")
        if not self.authorization_references:
            raise ValueError("Cannot hand off to Delivery without authorization references.")
        if not self.deadline or not self.deliverables:
            raise ValueError("Delivery handoff requires deadline and deliverables.")


class HandoffResult(BaseModel):
    """Structured response returned after a handoff is processed."""

    handoff_id: str
    status: HandoffStatus
    handled_by: str
    output: dict[str, Any] = Field(default_factory=dict)
    notes: str | None = None
    completed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

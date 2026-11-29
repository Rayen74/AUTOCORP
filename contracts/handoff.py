"""Handoff, execution receipt, and trust-preserving provenance contracts."""

from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
import secrets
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
    source_type: str = "internal"
    trust_level: TrustLevel = TrustLevel.UNTRUSTED
    summary: str
    content_hash: str | None = None
    parent_evidence_ids: list[str] = Field(default_factory=list)
    verified_by: str | None = None
    captured_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


def derive_evidence(
    parent: EvidenceRecord,
    source: str,
    summary: str,
) -> EvidenceRecord:
    """Create derived evidence that strictly inherits parent's UNTRUSTED classification."""
    inherited_trust = (
        TrustLevel.UNTRUSTED if parent.trust_level == TrustLevel.UNTRUSTED else TrustLevel.TRUSTED
    )
    return EvidenceRecord(
        source=source,
        trust_level=inherited_trust,
        summary=summary,
        parent_evidence_ids=[parent.reference_id],
    )


# Registered authoritative internal verification sources (caller strings outside this set cannot promote trust)
AUTHORITATIVE_VERIFICATION_SOURCES = frozenset({
    "bank_rail",
    "authoritative_simulator_records",
    "ledger_store",
    "board_authorization_service",
    "delivery_qa_verification",
    "supplier_marketplace",
})


def promote_evidence_trust(
    record: EvidenceRecord,
    authoritative_source: str,
    verifier: str,
    authoritative_ref: str = "",
) -> EvidenceRecord:
    """Promote evidence to TRUSTED only via a registered authoritative source & verification reference."""
    src = authoritative_source.strip()
    ver = verifier.strip()
    if not src or not ver:
        raise ValueError("Independent authoritative_source and verifier are required for promotion.")
    if src not in AUTHORITATIVE_VERIFICATION_SOURCES:
        raise PermissionError(
            f"Source '{src}' is not a registered authoritative verification source."
        )
    if not authoritative_ref.strip():
        raise ValueError("An authoritative verification reference (authoritative_ref) is required for trust promotion.")
    return EvidenceRecord(
        source=f"{record.source} (verified:{src}:{authoritative_ref})",
        trust_level=TrustLevel.TRUSTED,
        summary=record.summary,
        parent_evidence_ids=[record.reference_id],
        verified_by=ver,
    )


class ExecutionReceipt(BaseModel):
    """Verifiable server-side receipt proving a registered tool actually executed."""

    receipt_id: str = Field(default_factory=lambda: f"rcpt-{secrets.token_urlsafe(16)}")
    agent_name: str
    tool_name: str
    workflow_id: str
    parameter_fingerprint: str
    status: str = "executed"
    board_authorization_ref: str | None = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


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
    execution_receipt_ids: list[str] = Field(default_factory=list)
    policy_version: str = "2026.11"
    task_type: str = "delivery_handoff"
    summary: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    priority: str = "normal"
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    # Integrity seal: SHA-256 fingerprint of (quotation_id, price, currency) set by Growth.
    # Delivery must recompute and verify this before trusting any financial field.
    quotation_fingerprint: str | None = None

    def validate_for_delivery(self) -> None:
        """Ensure all mandatory validations and customer acceptance are present."""
        if self.customer_acceptance_status != "accepted":
            raise ValueError("Cannot hand off to Delivery without customer acceptance.")
        if not self.execution_receipt_ids and not self.authorization_references:
            raise ValueError("Cannot hand off to Delivery without verifiable execution/authorization references.")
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

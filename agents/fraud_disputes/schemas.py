"""Pydantic schemas and enums for the Fraud & Disputes Specialist Agent."""

from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


class FraudRiskLevel(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class InvestigationDecision(str, Enum):
    CLEAR = "CLEAR"
    REQUEST_VERIFICATION = "REQUEST_VERIFICATION"
    FLAG_FOR_REVIEW = "FLAG_FOR_REVIEW"
    BLOCK_OR_HOLD_IF_AUTHORIZED = "BLOCK_OR_HOLD_IF_AUTHORIZED"
    ESCALATE_TO_BOARD = "ESCALATE_TO_BOARD"


class VerificationStatus(str, Enum):
    VERIFIED = "VERIFIED"
    UNVERIFIED = "UNVERIFIED"
    CONTRADICTED = "CONTRADICTED"


class InvestigationStatus(str, Enum):
    OPEN = "OPEN"
    PENDING = "PENDING"
    RESOLVED = "RESOLVED"


class InvoiceClassification(str, Enum):
    CONFIRMED_DUPLICATE = "confirmed_duplicate"
    POTENTIAL_DUPLICATE = "potential_duplicate"
    LEGITIMATE_RECURRING = "legitimate_recurring"
    UNVERIFIED = "unverified"
    VERIFIED = "verified"


class InvestigationFinding(BaseModel):
    """Individual deterministic or analytical finding inside an investigation."""

    finding: str
    severity: FraudRiskLevel
    evidence_refs: list[str] = Field(default_factory=list)
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    rule_id: str | None = None


class InvestigationResult(BaseModel):
    """Structured investigation output conforming to Section 14 of the System Prompt."""

    investigation_id: str = Field(default_factory=lambda: f"INVST-{uuid4().hex[:10].upper()}")
    workflow_id: str
    transaction_id: str
    requesting_agent: str
    risk_level: FraudRiskLevel
    risk_score: float | None = None
    confidence: float | None = None
    decision: InvestigationDecision
    findings: list[InvestigationFinding] = Field(default_factory=list)
    policy_references: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    recommended_actions: list[str] = Field(default_factory=list)
    authorization_required: bool = True
    authorization_reference: str | None = None
    explanation: str
    investigation_status: InvestigationStatus = InvestigationStatus.RESOLVED
    invoice_classification: InvoiceClassification | None = None
    escalation_quota_remaining: int | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class TransactionHoldRecord(BaseModel):
    """Record of an authorized temporary hold or block recommended/applied by Fraud & Disputes."""

    hold_id: str = Field(default_factory=lambda: f"HOLD-{uuid4().hex[:8].upper()}")
    investigation_id: str
    transaction_id: str
    action_type: str  # "HOLD" | "BLOCK"
    reason: str
    evidence_refs: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class FraudEventInput(BaseModel):
    """Normalized input envelope for Fraud & Disputes investigations."""

    event_type: str  # supplier_invoice | payment_request | payment_claim | refund_request | dispute | identity_claim | monitoring
    workflow_id: str = Field(default_factory=lambda: f"wf-fraud-{uuid4().hex[:8]}")
    transaction_id: str = Field(default_factory=lambda: f"TX-{uuid4().hex[:8].upper()}")
    requesting_agent: str = "finance_compliance"
    payload: dict[str, Any] = Field(default_factory=dict)
    supporting_records: dict[str, Any] = Field(default_factory=dict)
    untrusted_messages: list[str] = Field(default_factory=list)
    request_board_escalation: bool = False
    amount: Decimal | None = None
    currency: str = "USD"

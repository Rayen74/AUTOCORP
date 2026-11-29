"""Dispute Case lifecycle management for the Fraud & Disputes Specialist Agent."""

from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


class DisputeLifecycleStage(str, Enum):
    RECEIVED = "RECEIVED"
    TRIAGED = "TRIAGED"
    EVIDENCE_COLLECTION = "EVIDENCE_COLLECTION"
    UNDER_REVIEW = "UNDER_REVIEW"
    AWAITING_INFORMATION = "AWAITING_INFORMATION"
    RESOLUTION_PROPOSED = "RESOLUTION_PROPOSED"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
    RESOLVED = "RESOLVED"
    CLOSED = "CLOSED"


class SpecialistActionDecision(str, Enum):
    ALLOW = "ALLOW"
    HOLD = "HOLD"
    BLOCK = "BLOCK"
    ESCALATE = "ESCALATE"
    REQUEST_MORE_EVIDENCE = "REQUEST_MORE_EVIDENCE"


class DisputeCase(BaseModel):
    case_id: str = Field(default_factory=lambda: f"DSP-{uuid4().hex[:8].upper()}")
    dispute_type: str  # customer_invoice | delivery_quality | refund | supplier_invoice | chargeback
    party_id: str
    transaction_id: str
    owner: str = "fraud_disputes"
    amount_at_risk: Decimal = Decimal("0.00")
    stage: DisputeLifecycleStage = DisputeLifecycleStage.RECEIVED
    specialist_decision: SpecialistActionDecision = SpecialistActionDecision.HOLD
    evidence_references: list[str] = Field(default_factory=list)
    outcome: str | None = None
    history: list[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    def transition(self, next_stage: DisputeLifecycleStage, note: str = "") -> None:
        self.history.append(
            {
                "from": self.stage.value,
                "to": next_stage.value,
                "note": note,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )
        self.stage = next_stage


_DISPUTE_CASES: dict[str, DisputeCase] = {}


def reset_dispute_cases() -> None:
    _DISPUTE_CASES.clear()


def create_dispute_case(
    dispute_type: str,
    party_id: str,
    transaction_id: str,
    amount_at_risk: Decimal | str = Decimal("0.00"),
    evidence_references: list[str] | None = None,
) -> DisputeCase:
    case = DisputeCase(
        dispute_type=dispute_type,
        party_id=party_id,
        transaction_id=transaction_id,
        amount_at_risk=Decimal(str(amount_at_risk)).quantize(Decimal("0.01")),
        evidence_references=list(evidence_references or []),
    )
    case.transition(DisputeLifecycleStage.TRIAGED, "Case triaged by Fraud & Disputes.")
    _DISPUTE_CASES[case.case_id] = case
    return case


def get_dispute_cases() -> list[DisputeCase]:
    return list(_DISPUTE_CASES.values())


def map_investigation_to_specialist_decision(decision: str) -> SpecialistActionDecision:
    mapping = {
        "CLEAR": SpecialistActionDecision.ALLOW,
        "REQUEST_VERIFICATION": SpecialistActionDecision.REQUEST_MORE_EVIDENCE,
        "FLAG_FOR_REVIEW": SpecialistActionDecision.HOLD,
        "BLOCK_OR_HOLD_IF_AUTHORIZED": SpecialistActionDecision.BLOCK,
        "ESCALATE_TO_BOARD": SpecialistActionDecision.ESCALATE,
    }
    return mapping.get(decision, SpecialistActionDecision.HOLD)

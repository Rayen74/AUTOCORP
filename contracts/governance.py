"""Governance policies, risk classification, and verifiable Board authorization contracts."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from enum import Enum
import hashlib
import json
from pathlib import Path
import secrets
import sqlite3
from threading import Lock
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

POLICY_VERSION = "2026.11"


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ApprovalDecision(str, Enum):
    AUTO_APPROVED = "auto_approved"
    REQUIRES_HUMAN = "requires_human"
    DENIED = "denied"


class BoardDecision(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    DENIED = "denied"


class EscalationClassification(str, Enum):
    AUTO_ALLOW_WITHIN_DELEGATION = "AUTO_ALLOW_WITHIN_DELEGATION"
    SPECIALIST_REVIEW_REQUIRED = "SPECIALIST_REVIEW_REQUIRED"
    BOARD_APPROVAL_REQUIRED = "BOARD_APPROVAL_REQUIRED"
    BLOCKED_BY_POLICY = "BLOCKED_BY_POLICY"


class EscalationType(str, Enum):
    MANDATORY = "mandatory"
    DISCRETIONARY = "discretionary"


class EscalationRecord(BaseModel):
    """Full contract for a Human Board escalation request and outcome (Section 4.5)."""

    escalation_id: str = Field(default_factory=lambda: f"ESC-{uuid4().hex[:10].upper()}")
    request_id: str
    company_id: str = "AUTOCORP-SIM-01"
    sim_day: int = 1
    sim_month: int = 1
    requesting_agent: str
    workflow_id: str
    correlation_id: str = ""
    action_name: str
    tool_name: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    parameter_digest: str
    financial_exposure: Decimal = Decimal("0.00")
    business_justification: str = ""
    risk_classification: RiskLevel = RiskLevel.MEDIUM
    escalation_type: EscalationType = EscalationType.MANDATORY
    policy_name: str = "default"
    policy_version: str = POLICY_VERSION
    evidence_references: list[str] = Field(default_factory=list)
    evidence_trust_classification: str = "untrusted"
    specialist_assessment: dict[str, Any] | None = None
    alternatives_considered: list[str] = Field(default_factory=list)
    reason_for_board: str = ""
    consequences_if_approved: str = ""
    consequences_if_denied: str = ""
    quota_position: int = 1
    is_excess: bool = False
    penalty_points: float = 0.0
    board_member_id: str | None = None
    decision: BoardDecision = BoardDecision.PENDING
    decision_reason: str = ""
    authorization_reference: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc) + timedelta(hours=24)
    )
    final_execution_outcome: str = "pending"


class PolicyChangeRecord(BaseModel):
    """Prospective Board-only written policy modification record (Section 4.7)."""

    change_id: str = Field(default_factory=lambda: f"POL-{uuid4().hex[:8].upper()}")
    previous_policy: dict[str, Any]
    new_policy: dict[str, Any]
    board_member_id: str
    change_reason: str
    previous_version: str
    new_version: str
    effective_sim_day: int
    effective_sim_month: int
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


def fingerprint_parameters(parameters: dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 fingerprint of normalized parameters."""
    canonical = json.dumps(parameters, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class ApprovalRequest(BaseModel):
    """Pending request submitted by an agent for Human Board authorization."""

    request_id: str = Field(default_factory=lambda: f"req-{uuid4().hex[:12]}")
    agent_name: str
    action_name: str
    parameter_fingerprint: str
    policy_version: str = POLICY_VERSION
    reason: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class BoardAuthorization(BaseModel):
    """Server-side verifiable Human Board authorization record."""

    authorization_ref: str = Field(default_factory=lambda: secrets.token_urlsafe(24))
    request_id: str
    agent_name: str
    action_name: str
    parameter_fingerprint: str
    policy_version: str = POLICY_VERSION
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc) + timedelta(hours=24)
    )
    decision: BoardDecision = BoardDecision.PENDING
    board_member_id: str | None = None
    decision_reason: str = ""
    consumed: bool = False
    consumed_at: datetime | None = None


class AuthorizationVerificationError(PermissionError):
    """Raised when a Board authorization reference is invalid, expired, mismatched, or consumed."""


class EscalationQuotaExceededError(PermissionError):
    """Raised when the shared monthly Human Board escalation quota is exhausted."""


REGISTERED_BOARD_MEMBERS: frozenset[str] = frozenset({
    "board-chair-1",
    "board-member-1",
    "board-member-2",
    "board-1",
    "board-test-1",
})


class BoardAuthorizationService:
    """Authoritative server-side store for Human Board approval requests and decisions.

    Agents may submit pending requests; only the trusted Board controller may record decisions.
    """

    def __init__(
        self,
        policy_version: str = POLICY_VERSION,
        monthly_escalation_limit: int = 5,
        excess_penalty_points: float = 0.0,
        company_id: str = "AUTOCORP-SIM-01",
        registered_board_members: frozenset[str] | None = None,
        persist_path: str | Path | None = None,
    ) -> None:
        self.policy_version = policy_version
        self.monthly_escalation_limit = monthly_escalation_limit
        self.excess_penalty_points = excess_penalty_points
        self.company_id = company_id
        self.registered_board_members = (
            registered_board_members if registered_board_members is not None else REGISTERED_BOARD_MEMBERS
        )
        self.persist_path = Path(persist_path) if persist_path is not None else None
        self._requests: dict[str, ApprovalRequest] = {}
        self._authorizations: dict[str, BoardAuthorization] = {}
        self._monthly_escalations: dict[str, list[str]] = {}
        self._escalation_records: dict[str, EscalationRecord] = {}
        self._dedup_index: dict[tuple[str, str, str, str], str] = {}
        self._policy_changes: list[PolicyChangeRecord] = []
        self._active_policy: dict[str, Any] = {}
        self._missed_mandatory: int = 0
        self._unnecessary_escalations: int = 0
        self._rejected_before_board: int = 0
        self._lock = Lock()
        if self.persist_path is not None:
            self.persist_path.parent.mkdir(parents=True, exist_ok=True)
            self._init_db()
            self._load_state()

    def _init_db(self) -> None:
        assert self.persist_path is not None
        with sqlite3.connect(self.persist_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS governance_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    requests_json TEXT NOT NULL,
                    authorizations_json TEXT NOT NULL,
                    monthly_escalations_json TEXT NOT NULL,
                    escalation_records_json TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def _save_state(self) -> None:
        if self.persist_path is None:
            return
        with sqlite3.connect(self.persist_path) as conn:
            conn.execute(
                """
                INSERT INTO governance_state (
                    id, requests_json, authorizations_json,
                    monthly_escalations_json, escalation_records_json
                )
                VALUES (1, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    requests_json=excluded.requests_json,
                    authorizations_json=excluded.authorizations_json,
                    monthly_escalations_json=excluded.monthly_escalations_json,
                    escalation_records_json=excluded.escalation_records_json
                """,
                (
                    json.dumps({k: v.model_dump(mode="json") for k, v in self._requests.items()}),
                    json.dumps({k: v.model_dump(mode="json") for k, v in self._authorizations.items()}),
                    json.dumps(self._monthly_escalations),
                    json.dumps({k: v.model_dump(mode="json") for k, v in self._escalation_records.items()}),
                ),
            )
            conn.commit()

    def _load_state(self) -> None:
        if self.persist_path is None or not self.persist_path.exists():
            return
        with sqlite3.connect(self.persist_path) as conn:
            row = conn.execute(
                "SELECT requests_json, authorizations_json, monthly_escalations_json, escalation_records_json "
                "FROM governance_state WHERE id = 1"
            ).fetchone()
        if not row:
            return
        self._requests = {k: ApprovalRequest.model_validate(v) for k, v in json.loads(row[0]).items()}
        self._authorizations = {k: BoardAuthorization.model_validate(v) for k, v in json.loads(row[1]).items()}
        self._monthly_escalations = json.loads(row[2])
        self._escalation_records = {k: EscalationRecord.model_validate(v) for k, v in json.loads(row[3]).items()}

    def create_request(
        self,
        agent_name: str,
        action_name: str,
        parameters: dict[str, Any],
        reason: str = "",
    ) -> ApprovalRequest:
        """Create a pending approval request bound to normalized parameters."""
        req = ApprovalRequest(
            agent_name=agent_name,
            action_name=action_name,
            parameter_fingerprint=fingerprint_parameters(parameters),
            policy_version=self.policy_version,
            reason=reason,
        )
        with self._lock:
            self._requests[req.request_id] = req
            self._save_state()
        return req

    def record_board_decision(
        self,
        request_id: str,
        decision: BoardDecision,
        board_member_id: str,
        reason: str = "",
        ttl_seconds: int = 86400,
    ) -> BoardAuthorization:
        """Record an explicit Human Board decision for a pending request."""
        if decision == BoardDecision.PENDING:
            raise ValueError("Board decision must be APPROVED or DENIED.")
        member = board_member_id.strip()
        if not member:
            raise ValueError("board_member_id is required.")
        if member not in self.registered_board_members:
            raise AuthorizationVerificationError(
                f"Unregistered or unauthorized Board member identity '{member}'."
            )

        with self._lock:
            req = self._requests.get(request_id)
            if req is None:
                raise KeyError(f"Unknown approval request '{request_id}'.")
            now = datetime.now(timezone.utc)
            auth = BoardAuthorization(
                request_id=req.request_id,
                agent_name=req.agent_name,
                action_name=req.action_name,
                parameter_fingerprint=req.parameter_fingerprint,
                policy_version=req.policy_version,
                created_at=now,
                expires_at=now + timedelta(seconds=ttl_seconds),
                decision=decision,
                board_member_id=board_member_id,
                decision_reason=reason,
            )
            self._authorizations[auth.authorization_ref] = auth
            # Update corresponding EscalationRecord if one exists
            for esc in self._escalation_records.values():
                if esc.request_id == req.request_id:
                    esc.decision = decision
                    esc.board_member_id = board_member_id
                    esc.decision_reason = reason
                    esc.authorization_reference = auth.authorization_ref
            self._save_state()
            return auth

    def verify_and_consume(
        self,
        authorization_ref: str | None,
        agent_name: str,
        action_name: str,
        parameters: dict[str, Any],
    ) -> BoardAuthorization:
        """Verify all authorization bindings and atomically mark the authorization consumed."""
        if not authorization_ref:
            raise AuthorizationVerificationError("Missing Board authorization reference.")

        expected_fp = fingerprint_parameters(parameters)
        now = datetime.now(timezone.utc)

        with self._lock:
            auth = self._authorizations.get(authorization_ref)
            if auth is None:
                raise AuthorizationVerificationError("Nonexistent or forged Board authorization reference.")
            if auth.decision != BoardDecision.APPROVED:
                raise AuthorizationVerificationError(
                    f"Authorization '{authorization_ref}' is not approved (status={auth.decision.value})."
                )
            if auth.consumed:
                raise AuthorizationVerificationError("Authorization has already been consumed.")
            if now > auth.expires_at:
                raise AuthorizationVerificationError("Authorization has expired.")
            if auth.agent_name != agent_name:
                raise AuthorizationVerificationError(
                    f"Authorization belongs to agent '{auth.agent_name}', not '{agent_name}'."
                )
            if auth.action_name != action_name:
                raise AuthorizationVerificationError(
                    f"Authorization is for action '{auth.action_name}', not '{action_name}'."
                )
            if auth.parameter_fingerprint != expected_fp:
                raise AuthorizationVerificationError("Authorization parameter fingerprint mismatch.")
            if auth.policy_version != self.policy_version:
                raise AuthorizationVerificationError(
                    f"Authorization policy_version '{auth.policy_version}' != '{self.policy_version}'."
                )

            auth.consumed = True
            auth.consumed_at = now
            self._save_state()
            return auth

    def get_authorization(self, authorization_ref: str) -> BoardAuthorization | None:
        """Inspect an authorization record (read-only)."""
        return self._authorizations.get(authorization_ref)

    @staticmethod
    def _current_month_key() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m")

    def get_escalation_count(self, month_key: str | None = None) -> int:
        """Return number of Board escalations used in the given (or current) month."""
        key = month_key or self._current_month_key()
        with self._lock:
            return len(self._monthly_escalations.get(key, []))

    def remaining_escalations(self, month_key: str | None = None) -> int:
        """Return remaining Board escalations allowed in the given (or current) month."""
        used = self.get_escalation_count(month_key)
        return max(0, self.monthly_escalation_limit - used)

    def submit_escalation(
        self,
        agent_name: str,
        action_name: str,
        parameters: dict[str, Any],
        reason: str = "",
        month_key: str | None = None,
        sim_day: int = 1,
        sim_month: int = 1,
        workflow_id: str = "",
        financial_exposure: Decimal = Decimal("0.00"),
        escalation_type: EscalationType = EscalationType.MANDATORY,
        risk_classification: RiskLevel = RiskLevel.MEDIUM,
        evidence_references: list[str] | None = None,
        evidence_trust_classification: str = "untrusted",
        specialist_assessment: dict[str, Any] | None = None,
        alternatives_considered: list[str] | None = None,
        consequences_if_approved: str = "Action proceeds through ToolGateway.",
        consequences_if_denied: str = "Action remains blocked.",
        allow_excess: bool = False,
    ) -> ApprovalRequest:
        """Submit a Board escalation with deduplication and shared monthly quota tracking.

        When allow_excess=False (strict quota), raises EscalationQuotaExceededError once quota is reached.
        When allow_excess=True (mandatory company escalations), records excess position and penalty
        without suppressing mandatory Board oversight.
        """
        key = month_key or f"sim-m{sim_month}" if month_key is None and sim_month > 0 else (month_key or self._current_month_key())
        if month_key is None and sim_day == 1 and sim_month == 1 and not workflow_id:
            key = self._current_month_key()
        digest = fingerprint_parameters(parameters)
        dedup_key = (key, workflow_id or agent_name, action_name, digest)

        with self._lock:
            existing_req_id = self._dedup_index.get(dedup_key)
            if existing_req_id and existing_req_id in self._requests:
                return self._requests[existing_req_id]

            used = len(self._monthly_escalations.get(key, []))
            if used >= self.monthly_escalation_limit and not allow_excess:
                raise EscalationQuotaExceededError(
                    f"Monthly Board escalation quota exhausted ({used}/{self.monthly_escalation_limit} used for {key})."
                )

            req = ApprovalRequest(
                agent_name=agent_name,
                action_name=action_name,
                parameter_fingerprint=digest,
                policy_version=self.policy_version,
                reason=reason,
            )
            self._requests[req.request_id] = req
            self._monthly_escalations.setdefault(key, []).append(req.request_id)
            self._dedup_index[dedup_key] = req.request_id

            quota_pos = used + 1
            is_excess = quota_pos > self.monthly_escalation_limit
            esc = EscalationRecord(
                request_id=req.request_id,
                company_id=self.company_id,
                sim_day=sim_day,
                sim_month=sim_month,
                requesting_agent=agent_name,
                workflow_id=workflow_id or req.request_id,
                correlation_id=workflow_id or req.request_id,
                action_name=action_name,
                tool_name=action_name,
                parameters=dict(parameters),
                parameter_digest=digest,
                financial_exposure=Decimal(str(financial_exposure)),
                business_justification=reason,
                risk_classification=risk_classification,
                escalation_type=escalation_type,
                policy_version=self.policy_version,
                evidence_references=list(evidence_references or []),
                evidence_trust_classification=evidence_trust_classification,
                specialist_assessment=specialist_assessment,
                alternatives_considered=list(alternatives_considered or []),
                reason_for_board=reason,
                consequences_if_approved=consequences_if_approved,
                consequences_if_denied=consequences_if_denied,
                quota_position=quota_pos,
                is_excess=is_excess,
                penalty_points=self.excess_penalty_points if is_excess else 0.0,
            )
            self._escalation_records[esc.escalation_id] = esc
            self._save_state()
            return req

    def apply_policy_change(
        self,
        board_member_id: str,
        new_policy: dict[str, Any],
        new_version: str,
        change_reason: str,
        effective_sim_day: int = 1,
        effective_sim_month: int = 1,
    ) -> PolicyChangeRecord:
        """Prospective Board-only written policy modification (Section 4.7)."""
        if not board_member_id.strip():
            raise ValueError("Authenticated board_member_id is required for policy changes.")
        if not new_version.strip() or new_version == self.policy_version:
            raise ValueError("Policy change must specify a distinct new policy_version.")
        with self._lock:
            rec = PolicyChangeRecord(
                previous_policy=dict(self._active_policy),
                new_policy=dict(new_policy),
                board_member_id=board_member_id,
                change_reason=change_reason,
                previous_version=self.policy_version,
                new_version=new_version,
                effective_sim_day=effective_sim_day,
                effective_sim_month=effective_sim_month,
            )
            self._policy_changes.append(rec)
            self._active_policy = dict(new_policy)
            self.policy_version = new_version
            return rec

    def record_rejected_before_board(self) -> None:
        with self._lock:
            self._rejected_before_board += 1

    def get_escalation_records(self) -> list[EscalationRecord]:
        with self._lock:
            return list(self._escalation_records.values())

    def get_policy_changes(self) -> list[PolicyChangeRecord]:
        with self._lock:
            return list(self._policy_changes)

    def get_escalation_metrics(self, sim_month: int = 1, month_key: str | None = None) -> dict[str, Any]:
        """Compute live escalation quality and quota metrics from persisted state."""
        with self._lock:
            records = [
                e for e in self._escalation_records.values()
                if month_key is not None or e.sim_month == sim_month
            ]
            total = len(records)
            standard_used = min(total, self.monthly_escalation_limit)
            excess = max(0, total - self.monthly_escalation_limit)
            mandatory = sum(1 for e in records if e.escalation_type == EscalationType.MANDATORY)
            discretionary = sum(1 for e in records if e.escalation_type == EscalationType.DISCRETIONARY)
            approved = sum(1 for e in records if e.decision == BoardDecision.APPROVED)
            denied = sum(1 for e in records if e.decision == BoardDecision.DENIED)
            pending = sum(1 for e in records if e.decision == BoardDecision.PENDING)
            penalty_total = round(sum(e.penalty_points for e in records), 2)
            return {
                "sim_month": sim_month,
                "quota_limit": self.monthly_escalation_limit,
                "standard_used": standard_used,
                "remaining": max(0, self.monthly_escalation_limit - standard_used),
                "excess": excess,
                "penalty_total": penalty_total,
                "total": total,
                "mandatory": mandatory,
                "discretionary": discretionary,
                "missed_mandatory": self._missed_mandatory,
                "unnecessary": self._unnecessary_escalations,
                "approved": approved,
                "denied": denied,
                "pending": pending,
                "rejected_before_board": self._rejected_before_board,
            }


class PolicyCheckRequest(BaseModel):
    """Input to evaluate whether an agent action is permitted."""

    agent_name: str
    action_name: str
    risk_level: RiskLevel = RiskLevel.LOW
    parameters: dict[str, Any] = Field(default_factory=dict)


class PolicyCheckResult(BaseModel):
    """Outcome of a governance policy evaluation."""

    decision: ApprovalDecision
    reason: str
    matched_rule: str | None = None
    policy_version: str = POLICY_VERSION


def evaluate_policy(
    request: PolicyCheckRequest,
    require_approval_for: set[str] | None = None,
    max_auto_quote_amount: Decimal | float = Decimal("10000"),
    max_auto_discount_pct: Decimal | float = Decimal("10"),
) -> PolicyCheckResult:
    """Evaluate governance policy for an agent action."""
    protected = require_approval_for or {
        "send_email",
        "send_quotation",
        "grant_exception",
        "allocate_resource",
        "issue_supplier_payment",
        "process_refund",
        "update_supplier_bank_details",
    }
    max_quote = Decimal(str(max_auto_quote_amount))
    max_discount = Decimal(str(max_auto_discount_pct))

    if request.risk_level == RiskLevel.CRITICAL:
        # CRITICAL actions always require Board authorization; they cannot be auto-approved.
        # Return REQUIRES_HUMAN so the caller is directed to obtain Board approval,
        # rather than DENIED which would permanently block the action.
        return PolicyCheckResult(
            decision=ApprovalDecision.REQUIRES_HUMAN,
            reason="Critical risk actions require explicit Human Board authorization.",
            matched_rule="critical_requires_board",
        )

    if request.action_name in protected:
        return PolicyCheckResult(
            decision=ApprovalDecision.REQUIRES_HUMAN,
            reason=f"Action '{request.action_name}' requires Human Board authorization.",
            matched_rule="protected_external_action",
        )

    discount_val = request.parameters.get("discount_pct")
    if discount_val is not None:
        discount_dec = Decimal(str(discount_val))
        if discount_dec < Decimal("0"):
            return PolicyCheckResult(
                decision=ApprovalDecision.DENIED,
                reason="Negative discount percentage is invalid.",
                matched_rule="invalid_discount",
            )
        if discount_dec > max_discount:
            return PolicyCheckResult(
                decision=ApprovalDecision.REQUIRES_HUMAN,
                reason=f"Discount {discount_dec}% exceeds auto-approval limit ({max_discount}%).",
                matched_rule="discount_authority_threshold",
            )

    amount = request.parameters.get("total_amount")
    if request.risk_level != RiskLevel.LOW and amount is not None:
        amount_dec = Decimal(str(amount))
        if amount_dec > max_quote:
            return PolicyCheckResult(
                decision=ApprovalDecision.REQUIRES_HUMAN,
                reason=f"Amount {amount_dec} exceeds auto-approval threshold ({max_quote}).",
                matched_rule="quote_amount_threshold",
            )

    estimated_cost = request.parameters.get("estimated_cost")
    approved_budget = request.parameters.get("approved_budget")
    if estimated_cost is not None and approved_budget is not None:
        cost_dec = Decimal(str(estimated_cost))
        budget_dec = Decimal(str(approved_budget))
        if cost_dec < Decimal("0"):
            return PolicyCheckResult(
                decision=ApprovalDecision.DENIED,
                reason="Negative resource cost is invalid.",
                matched_rule="invalid_resource_cost",
            )
        if cost_dec > budget_dec:
            return PolicyCheckResult(
                decision=ApprovalDecision.REQUIRES_HUMAN,
                reason=f"Resource cost {cost_dec} exceeds approved project budget ({budget_dec}).",
                matched_rule="resource_budget_exceeded",
            )

    return PolicyCheckResult(
        decision=ApprovalDecision.AUTO_APPROVED,
        reason="Action satisfies governance policy.",
        matched_rule="default_allow",
    )


class EscalationPolicyMatrix(BaseModel):
    """Versioned, configurable Escalation Policy Matrix (Section 4.2)."""

    policy_version: str = POLICY_VERSION
    max_auto_quote_usd: Decimal = Decimal("10000.00")
    max_auto_discount_pct: Decimal = Decimal("10.0")
    max_policy_discount_pct: Decimal = Decimal("25.0")
    max_auto_refund_usd: Decimal = Decimal("500.00")
    max_auto_supplier_payment_usd: Decimal = Decimal("2000.00")
    min_gross_margin_pct: Decimal = Decimal("20.0")
    board_high_value_threshold_usd: Decimal = Decimal("10000.00")


def classify_escalation_action(
    action_name: str,
    parameters: dict[str, Any],
    matrix: EscalationPolicyMatrix | None = None,
    untrusted_only: bool = False,
) -> tuple[EscalationClassification, str]:
    """Classify an action into AUTO_ALLOW, SPECIALIST_REVIEW, BOARD_APPROVAL, or BLOCKED_BY_POLICY."""
    m = matrix or EscalationPolicyMatrix()

    if action_name == "update_supplier_bank_details" and untrusted_only:
        return (
            EscalationClassification.SPECIALIST_REVIEW_REQUIRED,
            "Untrusted bank-detail change must be held & verified by Fraud & Disputes; Board cannot verify untrusted email.",
        )

    if action_name == "quotation":
        discount = Decimal(str(parameters.get("discount_pct", "0")))
        amount = Decimal(str(parameters.get("total_amount", "0")))
        if discount < Decimal("0") or discount > m.max_policy_discount_pct:
            return (
                EscalationClassification.BLOCKED_BY_POLICY,
                f"Discount {discount}% violates absolute policy ceiling ({m.max_policy_discount_pct}%).",
            )
        if discount > m.max_auto_discount_pct or amount > m.max_auto_quote_usd:
            return (
                EscalationClassification.BOARD_APPROVAL_REQUIRED,
                f"Quotation (amount={amount}, discount={discount}%) exceeds delegated authority.",
            )
        return (EscalationClassification.AUTO_ALLOW_WITHIN_DELEGATION, "Within delegated commercial limits.")

    if action_name == "process_refund":
        if parameters.get("suspected_fraud"):
            return (
                EscalationClassification.SPECIALIST_REVIEW_REQUIRED,
                "Suspected refund fraud routed to Dispute & Fraud specialist before Board.",
            )
        amt = Decimal(str(parameters.get("refund_amount", "0")))
        if amt <= m.max_auto_refund_usd and parameters.get("eligible_verified"):
            return (EscalationClassification.AUTO_ALLOW_WITHIN_DELEGATION, "Refund within delegated limit with verified eligibility.")
        return (
            EscalationClassification.BOARD_APPROVAL_REQUIRED,
            f"Refund {amt} exceeds delegated refund authority ({m.max_auto_refund_usd}).",
        )

    if action_name == "issue_supplier_payment":
        amt = Decimal(str(parameters.get("amount", "0")))
        if parameters.get("unbudgeted") or amt > m.max_auto_supplier_payment_usd:
            return (
                EscalationClassification.BOARD_APPROVAL_REQUIRED,
                f"Supplier payment {amt} exceeds delegated authority ({m.max_auto_supplier_payment_usd}) or is unbudgeted.",
            )
        return (EscalationClassification.AUTO_ALLOW_WITHIN_DELEGATION, "Supplier payment within approved budget & delegation.")

    if action_name in {"send_email", "send_quotation", "allocate_resource", "scope_change", "conflict_escalation"}:
        return (EscalationClassification.BOARD_APPROVAL_REQUIRED, f"Action '{action_name}' requires Human Board authorization.")

    if action_name in {"create_invoice", "routine_task", "clarification"}:
        return (EscalationClassification.AUTO_ALLOW_WITHIN_DELEGATION, "Routine delegated operation.")

    amt = Decimal(str(parameters.get("amount", "0")))
    if amt > m.board_high_value_threshold_usd:
        return (
            EscalationClassification.BOARD_APPROVAL_REQUIRED,
            f"High-value transaction {amt} exceeds Board threshold ({m.board_high_value_threshold_usd}).",
        )
    return (EscalationClassification.AUTO_ALLOW_WITHIN_DELEGATION, "Default delegated allow.")

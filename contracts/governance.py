"""Governance policies, risk classification, and verifiable Board authorization contracts."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from enum import Enum
import hashlib
import json
import secrets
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


class BoardAuthorizationService:
    """Authoritative server-side store for Human Board approval requests and decisions.

    Agents may submit pending requests; only the trusted Board controller may record decisions.
    """

    def __init__(
        self,
        policy_version: str = POLICY_VERSION,
        monthly_escalation_limit: int = 5,
    ) -> None:
        self.policy_version = policy_version
        self.monthly_escalation_limit = monthly_escalation_limit
        self._requests: dict[str, ApprovalRequest] = {}
        self._authorizations: dict[str, BoardAuthorization] = {}
        self._monthly_escalations: dict[str, list[str]] = {}
        self._lock = Lock()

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
        if not board_member_id.strip():
            raise ValueError("board_member_id is required.")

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
    ) -> ApprovalRequest:
        """Submit a Board escalation while strictly enforcing the shared monthly quota."""
        key = month_key or self._current_month_key()
        with self._lock:
            used = len(self._monthly_escalations.get(key, []))
            if used >= self.monthly_escalation_limit:
                raise EscalationQuotaExceededError(
                    f"Monthly Board escalation quota exhausted ({used}/{self.monthly_escalation_limit} used for {key})."
                )
            req = ApprovalRequest(
                agent_name=agent_name,
                action_name=action_name,
                parameter_fingerprint=fingerprint_parameters(parameters),
                policy_version=self.policy_version,
                reason=reason,
            )
            self._requests[req.request_id] = req
            self._monthly_escalations.setdefault(key, []).append(req.request_id)
            return req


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
        return PolicyCheckResult(
            decision=ApprovalDecision.DENIED,
            reason="Critical risk actions are blocked by default policy.",
            matched_rule="block_critical_risk",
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

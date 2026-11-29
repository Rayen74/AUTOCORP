"""Governance policies, approval gates, and risk classification contracts."""

from decimal import Decimal
from enum import Enum
from typing import Any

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
            reason=f"Action '{request.action_name}' requires human-in-the-loop approval.",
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

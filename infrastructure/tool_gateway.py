"""Centralized gateway for executing tools with governance, idempotency, and audit logging."""

from collections.abc import Callable
from contextvars import ContextVar
from decimal import Decimal
from typing import Any
from uuid import uuid4

from contracts.governance import (
    ApprovalDecision,
    PolicyCheckRequest,
    RiskLevel,
    evaluate_policy,
)
from infrastructure.audit_logger import AuditLogger

_GATEWAY_AUTH_TOKEN: ContextVar[str | None] = ContextVar("gateway_auth_token", default=None)

# Authoritative server-side risk registry; callers cannot downgrade a tool's risk level.
TOOL_RISK_REGISTRY: dict[str, RiskLevel] = {
    "generate_quotation": RiskLevel.LOW,
    "draft_outreach_email": RiskLevel.LOW,
    "upsert_crm_lead": RiskLevel.LOW,
    "get_crm_lead": RiskLevel.LOW,
    "send_email": RiskLevel.MEDIUM,
    "send_quotation": RiskLevel.MEDIUM,
}

NON_IDEMPOTENT_TOOLS: set[str] = {"send_email", "send_quotation"}


class GovernanceBlockedError(PermissionError):
    """Raised when a tool call is denied, requires approval, or bypasses the gateway."""


def require_gateway_authorization(tool_name: str) -> None:
    """Ensure restricted tools are executed only inside ToolGateway.execute()."""
    if _GATEWAY_AUTH_TOKEN.get() is None:
        raise GovernanceBlockedError(
            f"Direct call to restricted tool '{tool_name}' is forbidden; use ToolGateway."
        )


class ToolGateway:
    """Executes registered tools after policy evaluation, idempotency checks, and audit logging."""

    def __init__(
        self,
        audit_logger: AuditLogger | None = None,
        require_approval_for: set[str] | None = None,
        max_auto_quote_amount: Decimal | float = Decimal("10000"),
        max_auto_discount_pct: Decimal | float = Decimal("10"),
    ) -> None:
        self.audit_logger = audit_logger or AuditLogger()
        self.require_approval_for = require_approval_for
        self.max_auto_quote_amount = Decimal(str(max_auto_quote_amount))
        self.max_auto_discount_pct = Decimal(str(max_auto_discount_pct))
        self._executed_cache: dict[tuple[str, str], Any] = {}

    def execute(
        self,
        agent_name: str,
        tool_name: str,
        tool_fn: Callable[..., Any],
        parameters: dict[str, Any] | None = None,
        risk_level: RiskLevel = RiskLevel.LOW,
        approved: bool = False,
        run_id: str | None = None,
    ) -> Any:
        params = parameters or {}
        effective_risk = TOOL_RISK_REGISTRY.get(tool_name, risk_level)
        if risk_level == RiskLevel.CRITICAL:
            effective_risk = RiskLevel.CRITICAL

        if run_id and tool_name in NON_IDEMPOTENT_TOOLS:
            cache_key = (run_id, tool_name)
            if cache_key in self._executed_cache:
                self.audit_logger.log(
                    agent_name,
                    tool_name,
                    "skipped_duplicate",
                    {"run_id": run_id},
                )
                return self._executed_cache[cache_key]

        policy = evaluate_policy(
            PolicyCheckRequest(
                agent_name=agent_name,
                action_name=tool_name,
                risk_level=effective_risk,
                parameters=params,
            ),
            require_approval_for=self.require_approval_for,
            max_auto_quote_amount=self.max_auto_quote_amount,
            max_auto_discount_pct=self.max_auto_discount_pct,
        )

        if policy.decision == ApprovalDecision.DENIED:
            self.audit_logger.log(agent_name, tool_name, "denied", {"reason": policy.reason})
            raise GovernanceBlockedError(policy.reason)

        if policy.decision == ApprovalDecision.REQUIRES_HUMAN and not approved:
            self.audit_logger.log(
                agent_name,
                tool_name,
                "pending_approval",
                {"reason": policy.reason, "parameters": params},
            )
            raise GovernanceBlockedError(policy.reason)

        auth_id = f"auth-{uuid4().hex[:8]}"
        token = _GATEWAY_AUTH_TOKEN.set(auth_id)
        try:
            result = tool_fn(**params)
        except Exception as exc:
            self.audit_logger.log(
                agent_name,
                tool_name,
                "failed",
                {"error": repr(exc), "parameters": params},
            )
            raise
        finally:
            _GATEWAY_AUTH_TOKEN.reset(token)

        if run_id and tool_name in NON_IDEMPOTENT_TOOLS:
            self._executed_cache[(run_id, tool_name)] = result

        self.audit_logger.log(
            agent_name,
            tool_name,
            "executed",
            {"authorization_id": auth_id, "parameters": params},
        )
        return result

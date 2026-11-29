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
    # Growth tools
    "generate_quotation": RiskLevel.LOW,
    "draft_outreach_email": RiskLevel.LOW,
    "upsert_crm_lead": RiskLevel.LOW,
    "get_crm_lead": RiskLevel.LOW,
    "send_email": RiskLevel.MEDIUM,
    "send_quotation": RiskLevel.MEDIUM,
    # Delivery tools
    "create_project": RiskLevel.LOW,
    "get_project": RiskLevel.LOW,
    "update_project_status": RiskLevel.LOW,
    "create_task": RiskLevel.LOW,
    "execute_task": RiskLevel.LOW,
    "update_task_status": RiskLevel.LOW,
    "check_resource_availability": RiskLevel.LOW,
    "search_suppliers": RiskLevel.LOW,
    "allocate_resource": RiskLevel.MEDIUM,
    "inspect_deliverable": RiskLevel.LOW,
    "record_verification": RiskLevel.LOW,
}

NON_IDEMPOTENT_TOOLS: set[str] = {
    "send_email",
    "send_quotation",
    "create_project",
    "create_task",
    "allocate_resource",
}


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
        self._executed_cache: dict[tuple[str, str, str], Any] = {}

    def execute(
        self,
        agent_name: str,
        tool_name: str,
        tool_fn: Callable[..., Any],
        parameters: dict[str, Any] | None = None,
        risk_level: RiskLevel = RiskLevel.LOW,
        approved: bool = False,
        run_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> Any:
        params = parameters or {}

        # Unknown tools are not allowed to run permissively without human approval.
        if tool_name not in TOOL_RISK_REGISTRY and not approved:
            reason = f"Unregistered tool '{tool_name}' requires explicit approval."
            self.audit_logger.log(agent_name, tool_name, "pending_approval", {"reason": reason})
            raise GovernanceBlockedError(reason)

        effective_risk = TOOL_RISK_REGISTRY.get(tool_name, risk_level)
        if risk_level == RiskLevel.CRITICAL:
            effective_risk = RiskLevel.CRITICAL

        resolved_key = idempotency_key or "default"
        if run_id and tool_name in NON_IDEMPOTENT_TOOLS:
            cache_key = (run_id, tool_name, resolved_key)
            if cache_key in self._executed_cache:
                self.audit_logger.log(
                    agent_name,
                    tool_name,
                    "skipped_duplicate",
                    {"run_id": run_id, "idempotency_key": resolved_key},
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
            self._executed_cache[(run_id, tool_name, resolved_key)] = result

        self.audit_logger.log(
            agent_name,
            tool_name,
            "executed",
            {"authorization_id": auth_id, "parameters": params},
        )
        return result

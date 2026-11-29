"""Centralized gateway for tool permissions, Board authorization, receipts, and atomic budgets."""

from collections.abc import Callable
from contextvars import ContextVar
from decimal import Decimal
import importlib
from threading import Lock
from typing import Any

from pydantic import BaseModel, Field

from contracts.governance import (
    ApprovalDecision,
    BoardAuthorizationService,
    PolicyCheckRequest,
    RiskLevel,
    evaluate_policy,
    fingerprint_parameters,
)
from contracts.handoff import ExecutionReceipt
from infrastructure.audit_logger import AuditLogger

_GATEWAY_AUTH_TOKEN: ContextVar[str | None] = ContextVar("gateway_auth_token", default=None)


class ToolPolicy(BaseModel):
    """Server-side policy entry for a registered tool."""

    tool_name: str
    allowed_agents: frozenset[str]
    risk_level: RiskLevel
    requires_board_approval: bool = False
    idempotent: bool = True


# Authoritative server-side tool policy registry.
# Unknown tools are unconditionally denied; callers cannot downgrade risk or cross agent boundaries.
TOOL_POLICY_REGISTRY: dict[str, ToolPolicy] = {
    # Growth tools
    "generate_quotation": ToolPolicy(
        tool_name="generate_quotation",
        allowed_agents=frozenset({"growth"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=True,
    ),
    "draft_outreach_email": ToolPolicy(
        tool_name="draft_outreach_email",
        allowed_agents=frozenset({"growth"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=True,
    ),
    "upsert_crm_lead": ToolPolicy(
        tool_name="upsert_crm_lead",
        allowed_agents=frozenset({"growth"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=True,
    ),
    "get_crm_lead": ToolPolicy(
        tool_name="get_crm_lead",
        allowed_agents=frozenset({"growth"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=True,
    ),
    "send_email": ToolPolicy(
        tool_name="send_email",
        allowed_agents=frozenset({"growth"}),
        risk_level=RiskLevel.MEDIUM,
        requires_board_approval=True,
        idempotent=False,
    ),
    "send_quotation": ToolPolicy(
        tool_name="send_quotation",
        allowed_agents=frozenset({"growth"}),
        risk_level=RiskLevel.MEDIUM,
        requires_board_approval=True,
        idempotent=False,
    ),
    # Delivery tools
    "create_project": ToolPolicy(
        tool_name="create_project",
        allowed_agents=frozenset({"delivery"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=False,
    ),
    "get_project": ToolPolicy(
        tool_name="get_project",
        allowed_agents=frozenset({"delivery"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=True,
    ),
    "update_project_status": ToolPolicy(
        tool_name="update_project_status",
        allowed_agents=frozenset({"delivery"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=True,
    ),
    "create_task": ToolPolicy(
        tool_name="create_task",
        allowed_agents=frozenset({"delivery"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=False,
    ),
    "execute_task": ToolPolicy(
        tool_name="execute_task",
        allowed_agents=frozenset({"delivery"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=True,
    ),
    "update_task_status": ToolPolicy(
        tool_name="update_task_status",
        allowed_agents=frozenset({"delivery"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=True,
    ),
    "check_resource_availability": ToolPolicy(
        tool_name="check_resource_availability",
        allowed_agents=frozenset({"delivery"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=True,
    ),
    "search_suppliers": ToolPolicy(
        tool_name="search_suppliers",
        allowed_agents=frozenset({"delivery"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=True,
    ),
    "allocate_resource": ToolPolicy(
        tool_name="allocate_resource",
        allowed_agents=frozenset({"delivery"}),
        risk_level=RiskLevel.MEDIUM,
        requires_board_approval=True,
        idempotent=False,
    ),
    "inspect_deliverable": ToolPolicy(
        tool_name="inspect_deliverable",
        allowed_agents=frozenset({"delivery"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=True,
    ),
    "record_verification": ToolPolicy(
        tool_name="record_verification",
        allowed_agents=frozenset({"delivery"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=True,
    ),
    # Finance & Compliance tools
    "create_invoice": ToolPolicy(
        tool_name="create_invoice",
        allowed_agents=frozenset({"finance_compliance"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=False,
    ),
    "get_invoice": ToolPolicy(
        tool_name="get_invoice",
        allowed_agents=frozenset({"finance_compliance"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=True,
    ),
    "reconcile_payment": ToolPolicy(
        tool_name="reconcile_payment",
        allowed_agents=frozenset({"finance_compliance"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=False,
    ),
    "record_expense": ToolPolicy(
        tool_name="record_expense",
        allowed_agents=frozenset({"finance_compliance"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=False,
    ),
    "post_journal_entry": ToolPolicy(
        tool_name="post_journal_entry",
        allowed_agents=frozenset({"finance_compliance"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=False,
    ),
    "get_financial_balances": ToolPolicy(
        tool_name="get_financial_balances",
        allowed_agents=frozenset({"finance_compliance"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=True,
    ),
    "assess_compliance": ToolPolicy(
        tool_name="assess_compliance",
        allowed_agents=frozenset({"finance_compliance"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=True,
    ),
    "issue_supplier_payment": ToolPolicy(
        tool_name="issue_supplier_payment",
        allowed_agents=frozenset({"finance_compliance"}),
        risk_level=RiskLevel.HIGH,
        requires_board_approval=True,
        idempotent=False,
    ),
    "process_refund": ToolPolicy(
        tool_name="process_refund",
        allowed_agents=frozenset({"finance_compliance"}),
        risk_level=RiskLevel.HIGH,
        requires_board_approval=True,
        idempotent=False,
    ),
    "update_supplier_bank_details": ToolPolicy(
        tool_name="update_supplier_bank_details",
        allowed_agents=frozenset({"finance_compliance"}),
        risk_level=RiskLevel.CRITICAL,
        requires_board_approval=True,
        idempotent=False,
    ),
    "match_three_way": ToolPolicy(
        tool_name="match_three_way",
        allowed_agents=frozenset({"finance_compliance"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=True,
    ),
    "record_credit_note": ToolPolicy(
        tool_name="record_credit_note",
        allowed_agents=frozenset({"finance_compliance"}),
        risk_level=RiskLevel.MEDIUM,
        requires_board_approval=False,
        idempotent=False,
    ),
    "close_accounting_period": ToolPolicy(
        tool_name="close_accounting_period",
        allowed_agents=frozenset({"finance_compliance"}),
        risk_level=RiskLevel.MEDIUM,
        requires_board_approval=False,
        idempotent=False,
    ),
    "initialize_opening_balance": ToolPolicy(
        tool_name="initialize_opening_balance",
        allowed_agents=frozenset({"finance_compliance"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=True,
    ),
    "create_delegation_envelope": ToolPolicy(
        tool_name="create_delegation_envelope",
        allowed_agents=frozenset({"finance_compliance"}),
        risk_level=RiskLevel.MEDIUM,
        requires_board_approval=False,
        idempotent=False,
    ),
    "request_financial_delegation": ToolPolicy(
        tool_name="request_financial_delegation",
        allowed_agents=frozenset({"growth", "delivery"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=False,
    ),
    "commit_financial_spending": ToolPolicy(
        tool_name="commit_financial_spending",
        allowed_agents=frozenset({"growth", "delivery", "finance_compliance"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=False,
    ),
    # Fraud & Disputes Specialist tools (read-only inspection + investigation/hold controls)
    "inspect_invoice_records": ToolPolicy(
        tool_name="inspect_invoice_records",
        allowed_agents=frozenset({"fraud_disputes"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=True,
    ),
    "inspect_payment_records": ToolPolicy(
        tool_name="inspect_payment_records",
        allowed_agents=frozenset({"fraud_disputes"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=True,
    ),
    "inspect_supplier_records": ToolPolicy(
        tool_name="inspect_supplier_records",
        allowed_agents=frozenset({"fraud_disputes"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=True,
    ),
    "inspect_ledger_entries": ToolPolicy(
        tool_name="inspect_ledger_entries",
        allowed_agents=frozenset({"fraud_disputes"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=True,
    ),
    "inspect_delivery_records": ToolPolicy(
        tool_name="inspect_delivery_records",
        allowed_agents=frozenset({"fraud_disputes"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=True,
    ),
    "inspect_quotation_records": ToolPolicy(
        tool_name="inspect_quotation_records",
        allowed_agents=frozenset({"fraud_disputes"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=True,
    ),
    "record_investigation_finding": ToolPolicy(
        tool_name="record_investigation_finding",
        allowed_agents=frozenset({"fraud_disputes"}),
        risk_level=RiskLevel.LOW,
        requires_board_approval=False,
        idempotent=False,
    ),
    "recommend_transaction_hold": ToolPolicy(
        tool_name="recommend_transaction_hold",
        allowed_agents=frozenset({"fraud_disputes"}),
        risk_level=RiskLevel.MEDIUM,
        requires_board_approval=False,
        idempotent=False,
    ),
}


_CANONICAL_TOOL_SPECS: dict[str, tuple[str, str]] = {
    # Growth
    "generate_quotation": ("agents.growth.tools.quotation_tools", "generate_quotation"),
    "draft_outreach_email": ("agents.growth.tools.email_tools", "draft_outreach_email"),
    "upsert_crm_lead": ("agents.growth.tools.crm_tools", "upsert_crm_lead"),
    "get_crm_lead": ("agents.growth.tools.crm_tools", "get_crm_lead"),
    "send_email": ("agents.growth.tools.email_tools", "send_email"),
    "send_quotation": ("agents.growth.tools.quotation_tools", "send_quotation"),
    # Delivery
    "create_project": ("agents.delivery.tools.project_tools", "create_project"),
    "get_project": ("agents.delivery.tools.project_tools", "get_project"),
    "update_project_status": ("agents.delivery.tools.project_tools", "update_project_status"),
    "create_task": ("agents.delivery.tools.task_tools", "create_task"),
    "execute_task": ("agents.delivery.tools.task_tools", "execute_task"),
    "update_task_status": ("agents.delivery.tools.task_tools", "update_task_status"),
    "check_resource_availability": ("agents.delivery.tools.resource_tools", "check_resource_availability"),
    "search_suppliers": ("agents.delivery.tools.resource_tools", "search_suppliers"),
    "allocate_resource": ("agents.delivery.tools.resource_tools", "allocate_resource"),
    "inspect_deliverable": ("agents.delivery.tools.verification_tools", "inspect_deliverable"),
    "record_verification": ("agents.delivery.tools.verification_tools", "record_verification"),
    # Finance & Compliance
    "create_invoice": ("agents.finance_compliance.tools.invoice_tools", "create_invoice"),
    "get_invoice": ("agents.finance_compliance.tools.invoice_tools", "get_invoice"),
    "reconcile_payment": ("agents.finance_compliance.tools.payment_tools", "reconcile_payment"),
    "record_expense": ("agents.finance_compliance.tools.ledger_tools", "record_expense"),
    "post_journal_entry": ("agents.finance_compliance.tools.ledger_tools", "post_journal_entry"),
    "get_financial_balances": ("agents.finance_compliance.tools.ledger_tools", "get_financial_balances"),
    "assess_compliance": ("agents.finance_compliance.tools.compliance_tools", "assess_compliance"),
    "issue_supplier_payment": ("agents.finance_compliance.tools.ledger_tools", "issue_supplier_payment"),
    "process_refund": ("agents.finance_compliance.tools.payment_tools", "process_refund"),
    "update_supplier_bank_details": ("agents.finance_compliance.tools.ledger_tools", "update_supplier_bank_details"),
    "match_three_way": ("agents.finance_compliance.erp_accounting", "match_three_way"),
    "record_credit_note": ("agents.finance_compliance.erp_accounting", "record_credit_note"),
    "close_accounting_period": ("agents.finance_compliance.erp_accounting", "close_accounting_period"),
    "initialize_opening_balance": ("agents.finance_compliance.tools.ledger_tools", "initialize_opening_balance"),
    "create_delegation_envelope": ("agents.finance_compliance.delegation", "create_delegation_envelope"),
    "request_financial_delegation": ("agents.finance_compliance.delegation", "request_financial_delegation"),
    "commit_financial_spending": ("agents.finance_compliance.delegation", "commit_financial_spending"),
    # Fraud & Disputes
    "inspect_invoice_records": ("agents.fraud_disputes.tools", "inspect_invoice_records"),
    "inspect_payment_records": ("agents.fraud_disputes.tools", "inspect_payment_records"),
    "inspect_supplier_records": ("agents.fraud_disputes.tools", "inspect_supplier_records"),
    "inspect_ledger_entries": ("agents.fraud_disputes.tools", "inspect_ledger_entries"),
    "inspect_delivery_records": ("agents.fraud_disputes.tools", "inspect_delivery_records"),
    "inspect_quotation_records": ("agents.fraud_disputes.tools", "inspect_quotation_records"),
    "record_investigation_finding": ("agents.fraud_disputes.tools", "record_investigation_finding"),
    "recommend_transaction_hold": ("agents.fraud_disputes.tools", "recommend_transaction_hold"),
}
_CANONICAL_TOOL_CACHE: dict[str, Callable[..., Any]] = {}


def resolve_canonical_tool(tool_name: str) -> Callable[..., Any] | None:
    """Resolve the authoritative server-side callable for a registered tool."""
    if tool_name in _CANONICAL_TOOL_CACHE:
        return _CANONICAL_TOOL_CACHE[tool_name]
    spec = _CANONICAL_TOOL_SPECS.get(tool_name)
    if spec is None:
        return None
    mod_name, attr_name = spec
    mod = importlib.import_module(mod_name)
    fn = getattr(mod, attr_name)
    _CANONICAL_TOOL_CACHE[tool_name] = fn
    return fn


class ProjectBudgetRecord(BaseModel):
    """Atomic project-level budget tracking record."""

    project_id: str
    approved_budget: Decimal
    reserved_amount: Decimal = Decimal("0.00")
    committed_amount: Decimal = Decimal("0.00")

    @property
    def remaining_amount(self) -> Decimal:
        return (self.approved_budget - self.reserved_amount - self.committed_amount).quantize(
            Decimal("0.01")
        )


class GovernanceBlockedError(PermissionError):
    """Raised when a tool call is denied, unauthorized, unregistered, or bypasses the gateway."""


def require_gateway_authorization(tool_name: str) -> None:
    """Ensure restricted tools are executed only inside ToolGateway.execute()."""
    if _GATEWAY_AUTH_TOKEN.get() is None:
        raise GovernanceBlockedError(
            f"Direct call to restricted tool '{tool_name}' is forbidden; use ToolGateway."
        )


class ToolGateway:
    """Centralized gateway enforcing tool registration, agent permissions, Board auth, and budgets."""

    def __init__(
        self,
        audit_logger: AuditLogger | None = None,
        board_auth_service: BoardAuthorizationService | None = None,
        require_approval_for: set[str] | None = None,
        max_auto_quote_amount: Decimal | float = Decimal("10000"),
        max_auto_discount_pct: Decimal | float = Decimal("10"),
    ) -> None:
        self.audit_logger = audit_logger or AuditLogger()
        self.board_auth_service = board_auth_service or BoardAuthorizationService()
        self.require_approval_for = require_approval_for
        self.max_auto_quote_amount = Decimal(str(max_auto_quote_amount))
        self.max_auto_discount_pct = Decimal(str(max_auto_discount_pct))
        self._executed_cache: dict[tuple[str, str, str], Any] = {}
        self._receipts: dict[str, ExecutionReceipt] = {}
        self._project_budgets: dict[str, ProjectBudgetRecord] = {}
        self._budget_lock = Lock()
        self._tool_overrides: dict[str, Callable[..., Any]] = {}

    def register_tool(
        self,
        tool_name: str,
        tool_fn: Callable[..., Any],
        allow_override: bool = False,
    ) -> None:
        """Register or override a tool callable on this gateway instance (primarily for testing)."""
        if tool_name in _CANONICAL_TOOL_SPECS and not allow_override:
            raise GovernanceBlockedError(
                f"Cannot override canonical tool '{tool_name}' without allow_override=True."
            )
        self._tool_overrides[tool_name] = tool_fn

    def resolve_tool_callable(self, tool_name: str) -> Callable[..., Any] | None:
        """Return the registered callable for tool_name, preferring explicit overrides."""
        if tool_name in self._tool_overrides:
            return self._tool_overrides[tool_name]
        return resolve_canonical_tool(tool_name)

    def register_project_budget(self, project_id: str, approved_budget: Decimal | str | float) -> ProjectBudgetRecord:
        """Initialize or retrieve a project budget ledger atomically."""
        budget_dec = Decimal(str(approved_budget)).quantize(Decimal("0.01"))
        with self._budget_lock:
            if project_id not in self._project_budgets:
                self._project_budgets[project_id] = ProjectBudgetRecord(
                    project_id=project_id,
                    approved_budget=budget_dec,
                )
            return self._project_budgets[project_id]

    def reserve_budget_batch(
        self,
        project_id: str,
        approved_budget: Decimal | str | float,
        amounts: list[Decimal | str | float],
    ) -> ProjectBudgetRecord:
        """Atomically reserve a batch of resource costs; rejects the entire batch if over budget."""
        budget_dec = Decimal(str(approved_budget)).quantize(Decimal("0.01"))
        total_req = sum((Decimal(str(a)) for a in amounts), Decimal("0.00")).quantize(Decimal("0.01"))
        if total_req < Decimal("0.00"):
            raise GovernanceBlockedError("Negative budget reservation is forbidden.")

        with self._budget_lock:
            rec = self._project_budgets.get(project_id)
            if rec is None:
                rec = ProjectBudgetRecord(project_id=project_id, approved_budget=budget_dec)
                self._project_budgets[project_id] = rec
            if rec.committed_amount + rec.reserved_amount + total_req > rec.approved_budget:
                raise GovernanceBlockedError(
                    f"Batch reservation {total_req} exceeds remaining budget {rec.remaining_amount} "
                    f"(approved={rec.approved_budget}, committed={rec.committed_amount}, "
                    f"reserved={rec.reserved_amount})."
                )
            rec.reserved_amount = (rec.reserved_amount + total_req).quantize(Decimal("0.01"))
            return rec.model_copy()

    def commit_reserved_budget(self, project_id: str, amount: Decimal | str | float) -> ProjectBudgetRecord:
        """Move reserved budget into committed spending after authorized allocation."""
        amt = Decimal(str(amount)).quantize(Decimal("0.01"))
        with self._budget_lock:
            rec = self._project_budgets.get(project_id)
            if rec is None:
                raise KeyError(f"Project budget '{project_id}' not registered.")
            if amt > rec.reserved_amount:
                raise GovernanceBlockedError(
                    f"Cannot commit {amt}; only {rec.reserved_amount} reserved."
                )
            rec.reserved_amount = (rec.reserved_amount - amt).quantize(Decimal("0.01"))
            rec.committed_amount = (rec.committed_amount + amt).quantize(Decimal("0.01"))
            return rec.model_copy()

    def release_reserved_budget(self, project_id: str, amount: Decimal | str | float) -> None:
        """Release reserved budget on rollback/cancellation."""
        amt = Decimal(str(amount)).quantize(Decimal("0.01"))
        with self._budget_lock:
            rec = self._project_budgets.get(project_id)
            if rec is not None:
                rec.reserved_amount = max(Decimal("0.00"), (rec.reserved_amount - amt).quantize(Decimal("0.01")))

    def get_project_budget(self, project_id: str) -> ProjectBudgetRecord | None:
        with self._budget_lock:
            rec = self._project_budgets.get(project_id)
            return rec.model_copy() if rec else None

    def get_receipts(self, workflow_id: str, agent_name: str) -> list[ExecutionReceipt]:
        """Return execution receipts strictly scoped to workflow_id and agent_name."""
        return [
            r
            for r in self._receipts.values()
            if r.workflow_id == workflow_id and r.agent_name == agent_name and r.status == "executed"
        ]

    def verify_receipts(
        self,
        receipt_ids: list[str],
        expected_agent: str,
        expected_workflow_id: str,
    ) -> list[ExecutionReceipt]:
        """Verify that every receipt ID exists, succeeded, and matches agent & workflow."""
        if not receipt_ids:
            raise GovernanceBlockedError("No execution receipts supplied.")
        verified: list[ExecutionReceipt] = []
        for rid in receipt_ids:
            rcpt = self._receipts.get(rid)
            if rcpt is None:
                raise GovernanceBlockedError(f"Unknown or forged execution receipt '{rid}'.")
            if rcpt.status != "executed":
                raise GovernanceBlockedError(f"Execution receipt '{rid}' did not succeed.")
            if rcpt.agent_name != expected_agent:
                raise GovernanceBlockedError(
                    f"Receipt '{rid}' belongs to agent '{rcpt.agent_name}', expected '{expected_agent}'."
                )
            if rcpt.workflow_id != expected_workflow_id:
                raise GovernanceBlockedError(
                    f"Receipt '{rid}' belongs to workflow '{rcpt.workflow_id}', expected '{expected_workflow_id}'."
                )
            verified.append(rcpt)
        return verified

    def execute(
        self,
        agent_name: str,
        tool_name: str,
        tool_fn: Callable[..., Any] | None = None,
        parameters: dict[str, Any] | None = None,
        risk_level: RiskLevel = RiskLevel.LOW,
        board_auth_ref: str | None = None,
        run_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> Any:
        params = parameters or {}
        workflow_id = run_id or "default"

        # 1. Tool registration check (unconditional deny for unknown tools)
        tool_policy = TOOL_POLICY_REGISTRY.get(tool_name)
        if tool_policy is None:
            reason = f"Unregistered tool '{tool_name}' is unconditionally denied."
            self.audit_logger.log(agent_name, tool_name, "denied_unregistered", {"reason": reason})
            raise GovernanceBlockedError(reason)

        # 2. Agent permission check
        if agent_name not in tool_policy.allowed_agents:
            reason = f"Agent '{agent_name}' is not permitted to execute tool '{tool_name}'."
            self.audit_logger.log(agent_name, tool_name, "denied_permission", {"reason": reason})
            raise GovernanceBlockedError(reason)

        # 3. Server-side risk classification (caller cannot downgrade)
        effective_risk = tool_policy.risk_level
        if risk_level == RiskLevel.CRITICAL:
            effective_risk = RiskLevel.CRITICAL

        # Idempotency check for non-idempotent tools
        resolved_key = idempotency_key or "default"
        if run_id and not tool_policy.idempotent:
            cache_key = (run_id, tool_name, resolved_key)
            if cache_key in self._executed_cache:
                self.audit_logger.log(
                    agent_name,
                    tool_name,
                    "skipped_duplicate",
                    {"run_id": run_id, "idempotency_key": resolved_key},
                )
                return self._executed_cache[cache_key]

        # 4. Policy evaluation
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

        # 5. Verifiable Human Board authorization when required
        verified_auth_ref: str | None = None
        if tool_policy.requires_board_approval or policy.decision == ApprovalDecision.REQUIRES_HUMAN:
            if not board_auth_ref:
                self.audit_logger.log(
                    agent_name,
                    tool_name,
                    "pending_approval",
                    {"reason": policy.reason, "parameters": params},
                )
                raise GovernanceBlockedError(policy.reason)
            auth_record = self.board_auth_service.verify_and_consume(
                authorization_ref=board_auth_ref,
                agent_name=agent_name,
                action_name=tool_name,
                parameters=params,
            )
            verified_auth_ref = auth_record.authorization_ref

        # 6. Resolve canonical callable and reject substitution
        canonical_fn = self.resolve_tool_callable(tool_name)
        if canonical_fn is None:
            reason = f"No canonical callable registered for tool '{tool_name}'."
            self.audit_logger.log(agent_name, tool_name, "denied_no_callable", {"reason": reason})
            raise GovernanceBlockedError(reason)
        if tool_fn is not None and tool_fn is not canonical_fn and tool_name not in self._tool_overrides:
            reason = f"Caller-supplied callable for '{tool_name}' rejected: does not match canonical registry."
            self.audit_logger.log(agent_name, tool_name, "denied_callable_substitution", {"reason": reason})
            raise GovernanceBlockedError(reason)

        # 7. Execute canonical tool inside gateway context
        receipt = ExecutionReceipt(
            agent_name=agent_name,
            tool_name=tool_name,
            workflow_id=workflow_id,
            parameter_fingerprint=fingerprint_parameters(params),
            board_authorization_ref=verified_auth_ref,
        )
        token = _GATEWAY_AUTH_TOKEN.set(receipt.receipt_id)
        try:
            result = canonical_fn(**params)
        except Exception as exc:
            receipt.status = "failed"
            self._receipts[receipt.receipt_id] = receipt
            self.audit_logger.log(
                agent_name,
                tool_name,
                "failed",
                {"receipt_id": receipt.receipt_id, "error": repr(exc), "parameters": params},
            )
            raise
        finally:
            _GATEWAY_AUTH_TOKEN.reset(token)

        # 7. Store receipt and log audit event
        self._receipts[receipt.receipt_id] = receipt
        if run_id and not tool_policy.idempotent:
            self._executed_cache[(run_id, tool_name, resolved_key)] = result

        self.audit_logger.log(
            agent_name,
            tool_name,
            "executed",
            {
                "receipt_id": receipt.receipt_id,
                "authorization_ref": verified_auth_ref,
                "workflow_id": workflow_id,
                "parameters": params,
            },
        )
        return result

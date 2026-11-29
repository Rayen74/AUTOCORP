"""High-level FinanceComplianceAgent wrapper coordinating config, graph, and persistence."""

import inspect
from pathlib import Path
from typing import Any
from uuid import uuid4

import yaml

from agents.finance_compliance.graph import build_finance_graph
from agents.finance_compliance.state import FinanceState
from infrastructure.audit_logger import AuditLogger
from infrastructure.persistence import StateStore
from infrastructure.tool_gateway import ToolGateway


def load_finance_config(config_path: str | Path = "config/finance_compliance.yaml") -> dict[str, Any]:
    """Load Finance & Compliance YAML configuration if available."""
    path = Path(config_path)
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


class FinanceComplianceAgent:
    """Orchestrates invoicing, payment reconciliation, expenses, refunds, and compliance."""

    def __init__(
        self,
        gateway: ToolGateway | None = None,
        state_store: StateStore | None = None,
        config_path: str | Path = "config/finance_compliance.yaml",
    ) -> None:
        self.config = load_finance_config(config_path)
        acct_cfg = self.config.get("accounting", {})
        self.tax_rates: dict[str, str] = dict(acct_cfg.get("tax_rates", {"US": "0.00", "EU": "0.20"}))

        self.gateway = gateway or ToolGateway(audit_logger=AuditLogger())
        self.state_store = state_store or StateStore()
        self.graph = build_finance_graph(self.gateway)

    def _invoke_graph(self, state: FinanceState, workflow_id: str) -> FinanceState:
        sig = inspect.signature(self.graph.invoke)
        if "config" in sig.parameters:
            final_state: FinanceState = self.graph.invoke(
                state,
                config={"configurable": {"thread_id": workflow_id}},
            )
        else:
            final_state = self.graph.invoke(state)
        self.state_store.save(workflow_id, dict(final_state))
        return final_state

    def run(
        self,
        event_type: str,
        workflow_id: str | None = None,
        delivery_result: dict[str, Any] | None = None,
        handoff_result: dict[str, Any] | None = None,
        bank_event: dict[str, Any] | None = None,
        expense_request: dict[str, Any] | None = None,
        refund_request: dict[str, Any] | None = None,
        jurisdiction: str = "US",
        board_auth_refs: dict[str, str] | None = None,
    ) -> FinanceState:
        """Execute a Finance & Compliance workflow for the given event."""
        resolved_wf_id = workflow_id or f"fin-{uuid4().hex[:8]}"
        initial_state: FinanceState = {
            "workflow_id": resolved_wf_id,
            "event_type": event_type,
            "delivery_result": delivery_result,
            "handoff_result": handoff_result,
            "bank_event": bank_event,
            "expense_request": expense_request,
            "refund_request": refund_request,
            "jurisdiction": jurisdiction,
            "tax_rates": self.tax_rates,
            "board_auth_refs": dict(board_auth_refs or {}),
            "pending_approval_requests": [],
            "journal_entries": [],
            "risks": [],
            "status": "started",
            "error": None,
        }
        return self._invoke_graph(initial_state, resolved_wf_id)

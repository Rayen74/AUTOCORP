"""High-level FraudDisputesAgent wrapper coordinating config, LangGraph, and persistence."""

import inspect
from pathlib import Path
from typing import Any
from uuid import uuid4

import yaml

from agents.fraud_disputes.graph import build_fraud_disputes_graph
from agents.fraud_disputes.schemas import FraudEventInput
from agents.fraud_disputes.state import FraudDisputesState
from infrastructure.audit_logger import AuditLogger
from infrastructure.persistence import StateStore
from infrastructure.tool_gateway import ToolGateway


def load_fraud_config(config_path: str | Path = "config/fraud_disputes.yaml") -> dict[str, Any]:
    """Load Fraud & Disputes YAML configuration if available."""
    path = Path(config_path)
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


class FraudDisputesAgent:
    """Orchestrates transaction risk assessment, fraud detection, and dispute investigation."""

    def __init__(
        self,
        gateway: ToolGateway | None = None,
        state_store: StateStore | None = None,
        config_path: str | Path = "config/fraud_disputes.yaml",
    ) -> None:
        self.config = load_fraud_config(config_path)
        gov_cfg = self.config.get("governance", {})
        self.blocking_authority_enabled: bool = bool(gov_cfg.get("blocking_authority_enabled", True))

        self.gateway = gateway or ToolGateway(audit_logger=AuditLogger())
        self.state_store = state_store or StateStore()
        self.graph = build_fraud_disputes_graph(self.gateway)

    def _invoke_graph(self, state: FraudDisputesState, workflow_id: str) -> FraudDisputesState:
        sig = inspect.signature(self.graph.invoke)
        if "config" in sig.parameters:
            final_state: FraudDisputesState = self.graph.invoke(
                state,
                config={"configurable": {"thread_id": workflow_id}},
            )
        else:
            final_state = self.graph.invoke(state)
        self.state_store.save(workflow_id, dict(final_state))
        return final_state

    def run(
        self,
        event_type: str | None = None,
        workflow_id: str | None = None,
        transaction_id: str | None = None,
        requesting_agent: str = "finance_compliance",
        payload: dict[str, Any] | None = None,
        supporting_records: dict[str, Any] | None = None,
        untrusted_messages: list[str] | None = None,
        request_board_escalation: bool = False,
        event: FraudEventInput | None = None,
    ) -> FraudDisputesState:
        """Run a Fraud & Disputes investigation for an event or FraudEventInput."""
        if event is not None:
            resolved_wf = event.workflow_id
            resolved_tx = event.transaction_id
            resolved_type = event.event_type
            resolved_req_agent = event.requesting_agent
            resolved_payload = dict(event.payload)
            resolved_supporting = dict(event.supporting_records)
            resolved_untrusted = list(event.untrusted_messages)
            resolved_escalate = event.request_board_escalation
        else:
            resolved_wf = workflow_id or f"wf-fraud-{uuid4().hex[:8]}"
            resolved_tx = transaction_id or f"TX-{uuid4().hex[:8].upper()}"
            resolved_type = event_type or "transaction"
            resolved_req_agent = requesting_agent
            resolved_payload = dict(payload or {})
            resolved_supporting = dict(supporting_records or {})
            resolved_untrusted = list(untrusted_messages or [])
            resolved_escalate = request_board_escalation

        initial_state: FraudDisputesState = {
            "workflow_id": resolved_wf,
            "event_type": resolved_type,
            "transaction_id": resolved_tx,
            "requesting_agent": resolved_req_agent,
            "payload": resolved_payload,
            "supporting_records": resolved_supporting,
            "untrusted_messages": resolved_untrusted,
            "request_board_escalation": resolved_escalate,
            "blocking_authority_enabled": self.blocking_authority_enabled,
            "evidence": [],
            "pending_approval_requests": [],
            "status": "started",
            "error": None,
        }
        return self._invoke_graph(initial_state, resolved_wf)

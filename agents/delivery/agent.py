"""High-level DeliveryAgent wrapper coordinating config, graph execution, and persistence."""

import inspect
from pathlib import Path
from typing import Any
from uuid import uuid4

import yaml

from agents.delivery.graph import build_delivery_graph
from agents.delivery.schemas import ProjectLifecycleStatus
from agents.delivery.state import DeliveryState
from contracts.handoff import HandoffRequest
from infrastructure.audit_logger import AuditLogger
from infrastructure.persistence import StateStore
from infrastructure.tool_gateway import ToolGateway


def load_delivery_config(config_path: str | Path = "config/delivery.yaml") -> dict[str, Any]:
    """Load Delivery agent YAML configuration if available."""
    path = Path(config_path)
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


class DeliveryAgent:
    """Orchestrates Growth handoff intake, planning, feasibility, execution, and QA."""

    def __init__(
        self,
        gateway: ToolGateway | None = None,
        state_store: StateStore | None = None,
        config_path: str | Path = "config/delivery.yaml",
    ) -> None:
        self.config = load_delivery_config(config_path)
        gov_cfg = self.config.get("governance", {})
        exec_cfg = self.config.get("execution", {})

        self.max_rework_cycles = int(exec_cfg.get("max_rework_cycles", 1))
        self.gateway = gateway or ToolGateway(
            audit_logger=AuditLogger(),
            require_approval_for=set(
                gov_cfg.get(
                    "require_approval_for",
                    ["send_email", "send_quotation", "grant_exception", "allocate_resource"],
                )
            ),
        )
        self.state_store = state_store or StateStore()
        self.graph = build_delivery_graph(self.gateway)

    def _invoke_graph(self, state: DeliveryState, workflow_id: str) -> DeliveryState:
        sig = inspect.signature(self.graph.invoke)
        if "config" in sig.parameters:
            final_state: DeliveryState = self.graph.invoke(
                state,
                config={"configurable": {"thread_id": workflow_id}},
            )
        else:
            final_state = self.graph.invoke(state)
        self.state_store.save(workflow_id, dict(final_state))
        return final_state

    def run(
        self,
        handoff: HandoffRequest | dict[str, Any],
        board_auth_refs: dict[str, str] | None = None,
        workflow_id: str | None = None,
        extra_context: dict[str, Any] | None = None,
    ) -> DeliveryState:
        """Execute the Delivery workflow for a validated Growth handoff."""
        handoff_dict = handoff.model_dump(mode="json") if isinstance(handoff, HandoffRequest) else dict(handoff)
        resolved_wf_id = workflow_id or handoff_dict.get("workflow_id") or f"delivery-{uuid4().hex[:8]}"

        initial_state: DeliveryState = {
            "workflow_id": resolved_wf_id,
            "handoff": handoff_dict,
            "handoff_id": handoff_dict.get("handoff_id", f"ho-{uuid4().hex[:8]}"),
            "status": ProjectLifecycleStatus.RECEIVED.value,
            "board_auth_refs": dict(board_auth_refs or {}),
            "pending_approval_requests": [],
            "rework_count": 0,
            "max_rework_cycles": self.max_rework_cycles,
            "execution_attempts": 0,
            "pending_authorization_request": dict(extra_context or {}),
            "error": None,
        }
        return self._invoke_graph(initial_state, resolved_wf_id)

    def resume(
        self,
        workflow_id: str,
        board_auth_refs: dict[str, str] | None = None,
        handoff_updates: dict[str, Any] | None = None,
        extra_context_updates: dict[str, Any] | None = None,
    ) -> DeliveryState:
        """Resume a persisted Delivery workflow safely without duplicating completed tasks."""
        saved = self.state_store.load(workflow_id)
        if saved is None:
            raise KeyError(f"No saved Delivery state found for workflow_id '{workflow_id}'")

        updated_handoff = {**saved.get("handoff", {}), **(handoff_updates or {})}
        merged_refs = {**saved.get("board_auth_refs", {}), **(board_auth_refs or {})}
        updated_extra = {
            **(saved.get("pending_authorization_request") or {}),
            **(extra_context_updates or {}),
        }
        next_state: DeliveryState = {  # type: ignore[typeddict-item]
            **saved,
            "handoff": updated_handoff,
            "board_auth_refs": merged_refs,
            "pending_approval_requests": [],
            "pending_authorization_request": updated_extra,
            "error": None,
        }
        return self._invoke_graph(next_state, workflow_id)

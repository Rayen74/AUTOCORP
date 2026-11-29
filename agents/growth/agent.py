"""High-level GrowthAgent wrapper coordinating config, graph execution, and persistence."""

import inspect
from pathlib import Path
from typing import Any
from uuid import uuid4

import yaml

from agents.growth.graph import build_growth_graph
from agents.growth.schemas import LeadProfile
from agents.growth.state import GrowthState
from infrastructure.audit_logger import AuditLogger
from infrastructure.persistence import StateStore
from infrastructure.tool_gateway import ToolGateway


def load_growth_config(config_path: str | Path = "config/growth.yaml") -> dict[str, Any]:
    """Load Growth agent YAML configuration if available."""
    path = Path(config_path)
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


class GrowthAgent:
    """Orchestrates inbound lead qualification, quotation, outreach, and delivery handoff."""

    def __init__(
        self,
        gateway: ToolGateway | None = None,
        state_store: StateStore | None = None,
        config_path: str | Path = "config/growth.yaml",
    ) -> None:
        self.config = load_growth_config(config_path)
        gov_cfg = self.config.get("governance", {})

        self.gateway = gateway or ToolGateway(
            audit_logger=AuditLogger(),
            require_approval_for=set(
                gov_cfg.get("require_approval_for", ["send_email", "send_quotation", "grant_exception"])
            ),
            max_auto_quote_amount=gov_cfg.get("max_auto_quote_amount_usd", 10_000),
            max_auto_discount_pct=gov_cfg.get("max_auto_discount_pct", 10),
        )
        self.state_store = state_store or StateStore()
        self.graph = build_growth_graph(self.gateway)

    def _invoke_graph(self, state: GrowthState, run_id: str) -> GrowthState:
        sig = inspect.signature(self.graph.invoke)
        if "config" in sig.parameters:
            final_state: GrowthState = self.graph.invoke(
                state,
                config={"configurable": {"thread_id": run_id}},
            )
        else:
            final_state = self.graph.invoke(state)
        self.state_store.save(run_id, dict(final_state))
        return final_state

    def run(
        self,
        lead: LeadProfile | dict[str, Any],
        board_auth_refs: dict[str, str] | None = None,
        run_id: str | None = None,
    ) -> GrowthState:
        """Execute the Growth workflow for a single lead."""
        lead_model = lead if isinstance(lead, LeadProfile) else LeadProfile(**lead)
        resolved_run_id = run_id or f"growth-{uuid4().hex[:8]}"

        initial_state: GrowthState = {
            "run_id": resolved_run_id,
            "lead": lead_model.model_dump(mode="json"),
            "customer_accepted": lead_model.customer_accepted,
            "board_auth_refs": dict(board_auth_refs or {}),
            "pending_approval_requests": [],
            "status": "started",
            "error": None,
        }
        return self._invoke_graph(initial_state, resolved_run_id)

    def resume(
        self,
        run_id: str,
        lead_updates: dict[str, Any] | None = None,
        board_auth_refs: dict[str, str] | None = None,
        customer_accepted: bool | None = None,
    ) -> GrowthState:
        """Resume a persisted workflow run safely with updated inputs or Board authorizations."""
        saved = self.state_store.load(run_id)
        if saved is None:
            raise KeyError(f"No saved state found for run_id '{run_id}'")

        updated_lead = {**saved.get("lead", {}), **(lead_updates or {})}
        merged_refs = {**saved.get("board_auth_refs", {}), **(board_auth_refs or {})}
        next_state: GrowthState = {  # type: ignore[typeddict-item]
            **saved,
            "lead": updated_lead,
            "board_auth_refs": merged_refs,
            "pending_approval_requests": [],
            "customer_accepted": (
                saved.get("customer_accepted", False)
                if customer_accepted is None
                else customer_accepted
            ),
        }
        return self._invoke_graph(next_state, run_id)

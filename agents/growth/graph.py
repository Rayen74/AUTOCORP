"""Workflow graph builder for the Growth agent."""

from typing import Any

from agents.growth.nodes import (
    dispatch_outreach_node,
    prepare_handoff_node,
    prepare_quotation_node,
    qualify_lead_node,
)
from agents.growth.state import GrowthState
from infrastructure.tool_gateway import ToolGateway

try:
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.graph import END, StateGraph
except ImportError:  # pragma: no cover - optional runtime dependency
    END = "__end__"
    MemorySaver = None
    StateGraph = None


class _FallbackCompiledGraph:
    """Minimal sequential runner when langgraph is not installed."""

    def __init__(self, gateway: ToolGateway) -> None:
        self.gateway = gateway

    def invoke(self, state: GrowthState, config: dict[str, Any] | None = None) -> GrowthState:
        current = qualify_lead_node(state, self.gateway)
        if current.get("status") != "qualified":
            return current
        current = prepare_quotation_node(current, self.gateway)
        if current.get("status") != "proposal_prepared":
            return current
        current = dispatch_outreach_node(current, self.gateway)
        if current.get("status") != "outreach_sent":
            return current
        return prepare_handoff_node(current, self.gateway)


def _route_after_qualification(state: GrowthState) -> str:
    if state.get("status") == "qualified":
        return "prepare_quotation"
    return END


def _route_after_quotation(state: GrowthState) -> str:
    if state.get("status") == "proposal_prepared":
        return "dispatch_outreach"
    return END


def _route_after_dispatch(state: GrowthState) -> str:
    if state.get("status") == "outreach_sent" and state.get("customer_accepted"):
        return "prepare_handoff"
    return END


def build_growth_graph(gateway: ToolGateway, checkpointer: Any | None = None) -> Any:
    """Build and compile the Growth agent workflow graph."""
    if StateGraph is None:
        return _FallbackCompiledGraph(gateway)

    graph = StateGraph(GrowthState)

    graph.add_node("qualify_lead", lambda s: qualify_lead_node(s, gateway))
    graph.add_node("prepare_quotation", lambda s: prepare_quotation_node(s, gateway))
    graph.add_node("dispatch_outreach", lambda s: dispatch_outreach_node(s, gateway))
    graph.add_node("prepare_handoff", lambda s: prepare_handoff_node(s, gateway))

    graph.set_entry_point("qualify_lead")
    graph.add_conditional_edges(
        "qualify_lead",
        _route_after_qualification,
        {"prepare_quotation": "prepare_quotation", END: END},
    )
    graph.add_conditional_edges(
        "prepare_quotation",
        _route_after_quotation,
        {"dispatch_outreach": "dispatch_outreach", END: END},
    )
    graph.add_conditional_edges(
        "dispatch_outreach",
        _route_after_dispatch,
        {"prepare_handoff": "prepare_handoff", END: END},
    )
    graph.add_edge("prepare_handoff", END)

    resolved_checkpointer = checkpointer if checkpointer is not None else (MemorySaver() if MemorySaver else None)
    return graph.compile(checkpointer=resolved_checkpointer)

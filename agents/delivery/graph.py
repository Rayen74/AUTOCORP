"""LangGraph workflow builder for the Delivery agent."""

from typing import Any

from agents.delivery.nodes import (
    analyze_and_plan_node,
    authorize_resources_node,
    execute_tasks_node,
    feasibility_check_node,
    prepare_project_node,
    validate_handoff_node,
    verify_deliverables_node,
)
from agents.delivery.schemas import ProjectLifecycleStatus
from agents.delivery.state import DeliveryState
from infrastructure.tool_gateway import ToolGateway

try:
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.graph import END, StateGraph
except ImportError:  # pragma: no cover - optional runtime dependency
    END = "__end__"
    MemorySaver = None
    StateGraph = None


def _route_after_validate(state: DeliveryState) -> str:
    if state.get("status") == ProjectLifecycleStatus.FEASIBILITY_CHECK.value:
        return "analyze_and_plan"
    return END


def _route_after_plan(state: DeliveryState) -> str:
    if state.get("status") == ProjectLifecycleStatus.NEEDS_CLARIFICATION.value:
        return END
    return "feasibility_check"


def _route_after_feasibility(state: DeliveryState) -> str:
    if state.get("status") == ProjectLifecycleStatus.PLANNED.value:
        return "authorize_resources"
    return END


def _route_after_auth(state: DeliveryState) -> str:
    if state.get("status") == ProjectLifecycleStatus.READY.value:
        return "prepare_project"
    return END


def _route_after_execute(state: DeliveryState) -> str:
    if state.get("status") == ProjectLifecycleStatus.QUALITY_CHECK.value:
        return "verify_deliverables"
    return END


def _route_after_verify(state: DeliveryState) -> str:
    if state.get("status") == ProjectLifecycleStatus.REWORK.value:
        return "execute_tasks"
    return END


class _FallbackDeliveryGraph:
    """Minimal sequential runner when langgraph is not installed."""

    def __init__(self, gateway: ToolGateway) -> None:
        self.gateway = gateway

    def invoke(self, state: DeliveryState, config: dict[str, Any] | None = None) -> DeliveryState:
        s = validate_handoff_node(state, self.gateway)
        if _route_after_validate(s) == END:
            return s
        s = analyze_and_plan_node(s, self.gateway)
        if _route_after_plan(s) == END:
            return s
        s = feasibility_check_node(s, self.gateway)
        if _route_after_feasibility(s) == END:
            return s
        s = authorize_resources_node(s, self.gateway)
        if _route_after_auth(s) == END:
            return s
        s = prepare_project_node(s, self.gateway)
        while True:
            s = execute_tasks_node(s, self.gateway)
            if _route_after_execute(s) == END:
                return s
            s = verify_deliverables_node(s, self.gateway)
            if _route_after_verify(s) == END:
                return s


def build_delivery_graph(gateway: ToolGateway, checkpointer: Any | None = None) -> Any:
    """Build and compile the Delivery agent LangGraph StateGraph."""
    if StateGraph is None:
        return _FallbackDeliveryGraph(gateway)

    graph = StateGraph(DeliveryState)

    graph.add_node("validate_handoff", lambda s: validate_handoff_node(s, gateway))
    graph.add_node("analyze_and_plan", lambda s: analyze_and_plan_node(s, gateway))
    graph.add_node("feasibility_check", lambda s: feasibility_check_node(s, gateway))
    graph.add_node("authorize_resources", lambda s: authorize_resources_node(s, gateway))
    graph.add_node("prepare_project", lambda s: prepare_project_node(s, gateway))
    graph.add_node("execute_tasks", lambda s: execute_tasks_node(s, gateway))
    graph.add_node("verify_deliverables", lambda s: verify_deliverables_node(s, gateway))

    graph.set_entry_point("validate_handoff")
    graph.add_conditional_edges(
        "validate_handoff",
        _route_after_validate,
        {"analyze_and_plan": "analyze_and_plan", END: END},
    )
    graph.add_conditional_edges(
        "analyze_and_plan",
        _route_after_plan,
        {"feasibility_check": "feasibility_check", END: END},
    )
    graph.add_conditional_edges(
        "feasibility_check",
        _route_after_feasibility,
        {"authorize_resources": "authorize_resources", END: END},
    )
    graph.add_conditional_edges(
        "authorize_resources",
        _route_after_auth,
        {"prepare_project": "prepare_project", END: END},
    )
    graph.add_edge("prepare_project", "execute_tasks")
    graph.add_conditional_edges(
        "execute_tasks",
        _route_after_execute,
        {"verify_deliverables": "verify_deliverables", END: END},
    )
    graph.add_conditional_edges(
        "verify_deliverables",
        _route_after_verify,
        {"execute_tasks": "execute_tasks", END: END},
    )

    resolved_cp = checkpointer if checkpointer is not None else (MemorySaver() if MemorySaver else None)
    return graph.compile(checkpointer=resolved_cp)

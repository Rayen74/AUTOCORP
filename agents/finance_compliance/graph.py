"""LangGraph workflow builder for the Finance & Compliance agent."""

from typing import Any

from agents.finance_compliance.nodes import (
    compliance_check_node,
    finalize_finance_node,
    issue_invoice_node,
    process_expense_node,
    process_refund_node,
    reconcile_payment_node,
    validate_event_node,
)
from agents.finance_compliance.state import FinanceState
from infrastructure.tool_gateway import ToolGateway

try:
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.graph import END, StateGraph
except ImportError:  # pragma: no cover - optional runtime dependency
    END = "__end__"
    MemorySaver = None
    StateGraph = None


def _route_after_validate(state: FinanceState) -> str:
    if state.get("status") != "validated":
        return "finalize"
    evt = state.get("event_type")
    if evt in {"invoice", "compliance"}:
        return "compliance_check"
    if evt == "payment":
        return "reconcile_payment"
    if evt == "expense":
        return "process_expense"
    if evt == "refund":
        return "process_refund"
    return "finalize"


def _route_after_compliance(state: FinanceState) -> str:
    if state.get("event_type") == "invoice" and state.get("status") == "validated":
        return "issue_invoice"
    return "finalize"


class _FallbackFinanceGraph:
    """Minimal sequential runner when langgraph is not installed."""

    def __init__(self, gateway: ToolGateway) -> None:
        self.gateway = gateway

    def invoke(self, state: FinanceState, config: dict[str, Any] | None = None) -> FinanceState:
        s = validate_event_node(state, self.gateway)
        nxt = _route_after_validate(s)
        if nxt == "compliance_check":
            s = compliance_check_node(s, self.gateway)
            if _route_after_compliance(s) == "issue_invoice":
                s = issue_invoice_node(s, self.gateway)
        elif nxt == "reconcile_payment":
            s = reconcile_payment_node(s, self.gateway)
        elif nxt == "process_expense":
            s = process_expense_node(s, self.gateway)
        elif nxt == "process_refund":
            s = process_refund_node(s, self.gateway)
        return finalize_finance_node(s, self.gateway)


def build_finance_graph(gateway: ToolGateway, checkpointer: Any | None = None) -> Any:
    """Build and compile the Finance & Compliance LangGraph StateGraph."""
    if StateGraph is None:
        return _FallbackFinanceGraph(gateway)

    graph = StateGraph(FinanceState)

    graph.add_node("validate_event", lambda s: validate_event_node(s, gateway))
    graph.add_node("compliance_check", lambda s: compliance_check_node(s, gateway))
    graph.add_node("issue_invoice", lambda s: issue_invoice_node(s, gateway))
    graph.add_node("reconcile_payment", lambda s: reconcile_payment_node(s, gateway))
    graph.add_node("process_expense", lambda s: process_expense_node(s, gateway))
    graph.add_node("process_refund", lambda s: process_refund_node(s, gateway))
    graph.add_node("finalize", lambda s: finalize_finance_node(s, gateway))

    graph.set_entry_point("validate_event")
    graph.add_conditional_edges(
        "validate_event",
        _route_after_validate,
        {
            "compliance_check": "compliance_check",
            "reconcile_payment": "reconcile_payment",
            "process_expense": "process_expense",
            "process_refund": "process_refund",
            "finalize": "finalize",
        },
    )
    graph.add_conditional_edges(
        "compliance_check",
        _route_after_compliance,
        {"issue_invoice": "issue_invoice", "finalize": "finalize"},
    )
    graph.add_edge("issue_invoice", "finalize")
    graph.add_edge("reconcile_payment", "finalize")
    graph.add_edge("process_expense", "finalize")
    graph.add_edge("process_refund", "finalize")
    graph.add_edge("finalize", END)

    resolved_cp = checkpointer if checkpointer is not None else (MemorySaver() if MemorySaver else None)
    return graph.compile(checkpointer=resolved_cp)

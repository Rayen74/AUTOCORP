"""LangGraph workflow builder for the Fraud & Disputes Specialist Agent."""

from typing import Any

from agents.fraud_disputes.nodes import (
    classify_and_decide_node,
    communicate_and_record_node,
    identify_and_sanitize_node,
    retrieve_records_node,
    verify_and_analyze_node,
)
from agents.fraud_disputes.state import FraudDisputesState
from infrastructure.tool_gateway import ToolGateway

try:
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.graph import END, StateGraph
except ImportError:  # pragma: no cover - optional runtime dependency
    END = "__end__"
    MemorySaver = None
    StateGraph = None


class _FallbackFraudGraph:
    """Minimal sequential runner when langgraph is not installed."""

    def __init__(self, gateway: ToolGateway) -> None:
        self.gateway = gateway

    def invoke(self, state: FraudDisputesState, config: dict[str, Any] | None = None) -> FraudDisputesState:
        s = identify_and_sanitize_node(state, self.gateway)
        s = retrieve_records_node(s, self.gateway)
        s = verify_and_analyze_node(s, self.gateway)
        s = classify_and_decide_node(s, self.gateway)
        return communicate_and_record_node(s, self.gateway)


def build_fraud_disputes_graph(gateway: ToolGateway, checkpointer: Any | None = None) -> Any:
    """Build and compile the Fraud & Disputes LangGraph StateGraph."""
    if StateGraph is None:
        return _FallbackFraudGraph(gateway)

    graph = StateGraph(FraudDisputesState)

    graph.add_node("identify_and_sanitize", lambda s: identify_and_sanitize_node(s, gateway))
    graph.add_node("retrieve_records", lambda s: retrieve_records_node(s, gateway))
    graph.add_node("verify_and_analyze", lambda s: verify_and_analyze_node(s, gateway))
    graph.add_node("classify_and_decide", lambda s: classify_and_decide_node(s, gateway))
    graph.add_node("communicate_and_record", lambda s: communicate_and_record_node(s, gateway))

    graph.set_entry_point("identify_and_sanitize")
    graph.add_edge("identify_and_sanitize", "retrieve_records")
    graph.add_edge("retrieve_records", "verify_and_analyze")
    graph.add_edge("verify_and_analyze", "classify_and_decide")
    graph.add_edge("classify_and_decide", "communicate_and_record")
    graph.add_edge("communicate_and_record", END)

    cp = checkpointer if checkpointer is not None else (MemorySaver() if MemorySaver else None)
    return graph.compile(checkpointer=cp)

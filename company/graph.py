"""Company-level LangGraph StateGraph coordinating all 4 AUTOCORP agent subgraphs."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from typing import Any

from agents.delivery import DeliveryAgent, ProjectLifecycleStatus
from agents.finance_compliance import FinanceComplianceAgent
from agents.finance_compliance.erp_accounting import validate_commercial_margin
from agents.fraud_disputes import FraudDisputesAgent
from agents.fraud_disputes.disputes import (
    DisputeLifecycleStage,
    create_dispute_case,
    map_investigation_to_specialist_decision,
)
from agents.growth import GrowthAgent, LeadProfile
from company.state import CompanyGraphState
from contracts.governance import (
    BoardDecision,
    EscalationClassification,
    EscalationPolicyMatrix,
    EscalationType,
    RiskLevel,
    classify_escalation_action,
)
from infrastructure.tool_gateway import ToolGateway

try:
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.graph import END, StateGraph
except ImportError:  # pragma: no cover
    END = "__end__"
    MemorySaver = None
    StateGraph = None


def _log_transition(
    state: CompanyGraphState,
    gateway: ToolGateway,
    from_node: str,
    to_node: str,
    reason: str,
) -> list[dict[str, Any]]:
    transitions = list(state.get("transitions") or [])
    entry = {
        "from": from_node,
        "to": to_node,
        "reason": reason,
        "sim_day": state.get("sim_day", 1),
        "workflow_id": state.get("workflow_id", ""),
    }
    transitions.append(entry)
    gateway.audit_logger.log(
        agent="company_graph",
        action="graph_transition",
        status="completed",
        details=entry,
    )
    return transitions


def build_company_graph(
    gateway: ToolGateway,
    growth: GrowthAgent,
    delivery: DeliveryAgent,
    finance: FinanceComplianceAgent,
    fraud: FraudDisputesAgent,
    policy_matrix: EscalationPolicyMatrix | None = None,
    checkpointer: Any | None = None,
) -> Any:
    """Build and compile the company-level LangGraph StateGraph."""
    matrix = policy_matrix or EscalationPolicyMatrix()

    def event_router_node(state: CompanyGraphState) -> CompanyGraphState:
        evt = state.get("event") or {}
        etype = evt.get("event_type", state.get("event_type", "unknown"))
        if etype in {"new_lead", "lead", "scope_change"}:
            route = "growth"
        elif etype in {"project_event", "delivery"}:
            route = "delivery"
        elif etype in {"invoice", "payment", "expense", "refund", "compliance", "period_close"}:
            route = "finance"
        elif etype in {
            "fraud_check",
            "dispute",
            "supplier_invoice",
            "payment_claim",
            "payment_request",
            "refund_request",
            "chargeback",
        }:
            route = "fraud"
        else:
            route = "failed"
        transitions = _log_transition(state, gateway, "event_router", route, f"Classified event_type={etype}")
        return {**state, "event_type": etype, "route": route, "transitions": transitions}

    def growth_subgraph_node(state: CompanyGraphState) -> CompanyGraphState:
        evt = state.get("event") or {}
        lead_data = evt.get("lead") or {}
        lead = LeadProfile(**lead_data) if isinstance(lead_data, dict) else lead_data
        wf_id = f"{state.get('workflow_id', 'wf')}-growth"
        res = growth.run(lead, run_id=wf_id)
        transitions = _log_transition(state, gateway, "growth_subgraph", "check_validation", f"growth status={res.get('status')}")
        return {**state, "growth_result": res, "transitions": transitions}

    def parallel_validation_node(state: CompanyGraphState) -> CompanyGraphState:
        """Fan-out parallel Delivery feasibility & Finance commercial margin checks."""
        g_res = state.get("growth_result") or {}
        quot = g_res.get("quotation") or {}
        qual = g_res.get("qualification") or {}
        evt = state.get("event") or {}
        lead_data = evt.get("lead") or {}

        quote_version = quot.get("quote_id", "none")
        scope_version = qual.get("recommended_tier", "none")
        total_amount = Decimal(str(quot.get("total_amount", lead_data.get("estimated_budget", "0"))))
        est_cost = Decimal(str(evt.get("estimated_delivery_cost", (total_amount * Decimal("0.55")).quantize(Decimal("0.01")))))
        discount_pct = Decimal(str(lead_data.get("requested_discount_pct", "0")))

        def _delivery_check() -> dict[str, Any]:
            deadline = quot.get("deadline") or lead_data.get("deadline")
            infeasible_flag = bool(evt.get("force_infeasible", False))
            if not deadline or infeasible_flag:
                return {
                    "feasible": False,
                    "quote_version": quote_version,
                    "scope_version": scope_version,
                    "reason": "Missing deadline or capacity infeasible.",
                }
            return {
                "feasible": True,
                "quote_version": quote_version,
                "scope_version": scope_version,
                "estimated_cost": str(est_cost),
                "reason": "Delivery capacity and timeline verified.",
            }

        def _finance_check() -> dict[str, Any]:
            margin_res = validate_commercial_margin(
                quoted_price=total_amount,
                estimated_cost=est_cost,
                min_margin_pct=matrix.min_gross_margin_pct,
                discount_pct=discount_pct,
                max_auto_discount_pct=matrix.max_auto_discount_pct,
            )
            return {
                **margin_res,
                "quote_version": quote_version,
                "scope_version": scope_version,
            }

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_del = pool.submit(_delivery_check)
            f_fin = pool.submit(_finance_check)
            del_res = f_del.result()
            fin_res = f_fin.result()

        transitions = _log_transition(state, gateway, "parallel_validation", "validation_aggregator", "Joined Delivery + Finance checks")
        return {
            **state,
            "parallel_feasibility": del_res,
            "parallel_finance": fin_res,
            "transitions": transitions,
        }

    def validation_aggregator_node(state: CompanyGraphState) -> CompanyGraphState:
        """Fan-in aggregator: reject stale, incomplete, or inconsistent parallel results."""
        del_res = state.get("parallel_feasibility")
        fin_res = state.get("parallel_finance")
        g_res = state.get("growth_result") or {}
        quot = g_res.get("quotation") or {}
        expected_qv = quot.get("quote_id", "none")

        if not del_res or not fin_res:
            agg = {"valid": False, "conflict": False, "reason": "Incomplete parallel validation results."}
        elif del_res.get("quote_version") != expected_qv or fin_res.get("quote_version") != expected_qv:
            agg = {"valid": False, "conflict": False, "reason": "Stale parallel validation result (quotation version mismatch)."}
        elif del_res.get("scope_version") != fin_res.get("scope_version"):
            agg = {"valid": False, "conflict": False, "reason": "Inconsistent scope versions across parallel checks."}
        elif not del_res.get("feasible"):
            agg = {"valid": False, "conflict": False, "reason": del_res.get("reason", "Delivery infeasible.")}
        elif not fin_res.get("approved"):
            agg = {"valid": False, "conflict": True, "reason": fin_res.get("reason", "Finance commercial rejection.")}
        else:
            agg = {"valid": True, "conflict": False, "reason": "All parallel validations passed."}

        transitions = _log_transition(state, gateway, "validation_aggregator", "next", agg["reason"])
        return {**state, "aggregator_result": agg, "transitions": transitions}

    def conflict_resolution_node(state: CompanyGraphState) -> CompanyGraphState:
        """Dedicated subworkflow resolving Growth vs Finance commercial conflict."""
        evt = state.get("event") or {}
        lead_data = evt.get("lead") or {}
        g_res = state.get("growth_result") or {}
        quot = g_res.get("quotation") or {}
        fin_res = state.get("parallel_finance") or {}

        requested_disc = Decimal(str(lead_data.get("requested_discount_pct", "0")))
        total_amount = Decimal(str(quot.get("total_amount", "0")))
        classification, policy_reason = classify_escalation_action(
            "quotation",
            {"discount_pct": str(requested_disc), "total_amount": str(total_amount)},
            matrix=matrix,
        )

        if classification == EscalationClassification.BLOCKED_BY_POLICY:
            gateway.board_auth_service.record_rejected_before_board()
            conf = {
                "resolved": False,
                "outcome": "blocked_by_policy",
                "reason": policy_reason,
                "alternative_offer": None,
            }
            next_status = "blocked_by_policy"
        elif requested_disc > matrix.max_auto_discount_pct and not evt.get("accept_delegated_counteroffer", True):
            conf = {
                "resolved": False,
                "outcome": "requires_board_escalation",
                "reason": policy_reason,
                "alternative_offer": None,
            }
            next_status = "requires_board"
        else:
            # Recalculate bounded alternative within delegated limit
            capped_disc = min(requested_disc, matrix.max_auto_discount_pct)
            conf = {
                "resolved": True,
                "outcome": "counteroffer_within_delegation",
                "reason": f"Recalculated discount to delegated ceiling {capped_disc}% to satisfy Finance margin.",
                "alternative_offer": {"discount_pct": str(capped_disc)},
            }
            next_status = "conflict_resolved"

        transitions = _log_transition(state, gateway, "conflict_resolution", next_status, conf["reason"])
        return {**state, "conflict_resolution": conf, "status": next_status, "transitions": transitions}

    def fraud_subgraph_node(state: CompanyGraphState) -> CompanyGraphState:
        evt = state.get("event") or {}
        if not state.get("specialist_enabled", True):
            # Ablation mode: specialist disabled -> bypass specialist review
            transitions = _log_transition(state, gateway, "fraud_subgraph", "bypassed", "Specialist disabled (ablation)")
            return {
                **state,
                "fraud_result": {"result": {"decision": "CLEAR", "risk_level": "LOW", "findings": []}},
                "transitions": transitions,
            }

        payload = dict(evt.get("payload") or evt.get("expense_request") or evt.get("bank_event") or evt.get("refund_request") or {})
        res = fraud.run(
            event_type=evt.get("fraud_event_type", state.get("event_type", "transaction")),
            workflow_id=f"{state.get('workflow_id', 'wf')}-fraud",
            transaction_id=evt.get("transaction_id", state.get("workflow_id", "TX")),
            requesting_agent=evt.get("requesting_agent", "finance_compliance"),
            payload=payload,
            supporting_records=evt.get("supporting_records") or {},
            untrusted_messages=evt.get("untrusted_messages") or [],
            request_board_escalation=bool(evt.get("request_board_escalation", False)),
        )
        out = res.get("result") or {}
        spec_decision = map_investigation_to_specialist_decision(out.get("decision", "CLEAR"))
        case_dict = None
        if state.get("event_type") == "dispute" or evt.get("create_dispute_case"):
            case = create_dispute_case(
                dispute_type=evt.get("dispute_type", "customer_invoice"),
                party_id=payload.get("customer_id") or payload.get("supplier_id") or "UNKNOWN",
                transaction_id=out.get("transaction_id", "TX"),
                amount_at_risk=payload.get("amount", "0.00"),
                evidence_references=[e.get("reference_id", "") for e in res.get("evidence", [])],
            )
            case.specialist_decision = spec_decision
            case.transition(DisputeLifecycleStage.UNDER_REVIEW, out.get("explanation", ""))
            if spec_decision.value in {"ALLOW", "BLOCK"}:
                case.transition(DisputeLifecycleStage.RESOLVED, f"Resolved as {spec_decision.value}")
                case.outcome = spec_decision.value
            case_dict = case.model_dump(mode="json")

        transitions = _log_transition(
            state, gateway, "fraud_subgraph", f"specialist_{spec_decision.value}", out.get("explanation", "")[:120]
        )
        return {**state, "fraud_result": res, "dispute_case": case_dict, "transitions": transitions}

    def delivery_subgraph_node(state: CompanyGraphState) -> CompanyGraphState:
        evt = state.get("event") or {}
        handoff = evt.get("handoff") or (state.get("growth_result") or {}).get("handoff")
        if not handoff:
            transitions = _log_transition(state, gateway, "delivery_subgraph", "skipped", "No handoff available")
            return {**state, "status": "no_handoff", "transitions": transitions}

        wf_id = f"{state.get('workflow_id', 'wf')}-delivery"
        d1 = delivery.run(handoff, workflow_id=wf_id, extra_context=evt.get("extra_context"))
        if d1.get("status") == ProjectLifecycleStatus.AWAITING_AUTHORIZATION.value and state.get("board_auth_refs"):
            d1 = delivery.resume(wf_id, board_auth_refs=state["board_auth_refs"])
        transitions = _log_transition(state, gateway, "delivery_subgraph", "done", f"delivery status={d1.get('status')}")
        return {**state, "delivery_result": d1, "status": d1.get("status", "delivery_done"), "transitions": transitions}

    def finance_subgraph_node(state: CompanyGraphState) -> CompanyGraphState:
        evt = state.get("event") or {}
        # Check specialist decision first if fraud_result ran
        f_out = (state.get("fraud_result") or {}).get("result") or {}
        if f_out.get("decision") in {"BLOCK_OR_HOLD_IF_AUTHORIZED", "FLAG_FOR_REVIEW", "REQUEST_VERIFICATION"}:
            transitions = _log_transition(state, gateway, "finance_subgraph", "blocked_by_specialist", f_out.get("decision", ""))
            return {**state, "status": f"blocked_by_specialist:{f_out.get('decision')}", "transitions": transitions}

        res = finance.run(
            event_type=evt.get("finance_event_type", state.get("event_type", "invoice")),
            workflow_id=f"{state.get('workflow_id', 'wf')}-finance",
            delivery_result=evt.get("delivery_result") or (state.get("delivery_result") or {}).get("delivery_result"),
            handoff_result=evt.get("handoff_result") or (state.get("delivery_result") or {}).get("handoff_result"),
            bank_event=evt.get("bank_event"),
            expense_request=evt.get("expense_request"),
            refund_request=evt.get("refund_request"),
            jurisdiction=evt.get("jurisdiction", "US"),
            board_auth_refs=state.get("board_auth_refs") or evt.get("board_auth_refs"),
        )
        transitions = _log_transition(state, gateway, "finance_subgraph", "done", f"finance status={res.get('status')}")
        return {**state, "finance_result": res, "status": res.get("status", "finance_done"), "transitions": transitions}

    def board_interrupt_node(state: CompanyGraphState) -> CompanyGraphState:
        """Persist escalation request and suspend/process authenticated Board decision."""
        evt = state.get("event") or {}
        action_name = evt.get("escalation_action", "conflict_escalation")
        params = evt.get("escalation_params") or {"workflow_id": state.get("workflow_id")}
        req = gateway.board_auth_service.submit_escalation(
            agent_name=evt.get("requesting_agent", "growth"),
            action_name=action_name,
            parameters=params,
            reason=evt.get("escalation_reason", "Mandatory Board review required."),
            sim_day=state.get("sim_day", 1),
            sim_month=state.get("sim_month", 1),
            workflow_id=state.get("workflow_id", ""),
            financial_exposure=Decimal(str(evt.get("financial_exposure", "0.00"))),
            escalation_type=EscalationType.MANDATORY,
            risk_classification=RiskLevel.HIGH,
            allow_excess=True,
        )
        transitions = _log_transition(state, gateway, "board_interrupt", "awaiting_board", f"Escalation {req.request_id}")
        return {
            **state,
            "board_interrupt": req.model_dump(mode="json"),
            "status": "awaiting_board",
            "transitions": transitions,
        }

    def finalize_node(state: CompanyGraphState) -> CompanyGraphState:
        transitions = _log_transition(state, gateway, "finalize", "END", f"Final status={state.get('status', 'completed')}")
        return {**state, "transitions": transitions}

    # Routing helpers
    def _route_after_event(state: CompanyGraphState) -> str:
        r = state.get("route", "failed")
        if r == "growth":
            return "growth_subgraph"
        if r == "delivery":
            return "delivery_subgraph"
        if r == "finance":
            evt = state.get("event") or {}
            if evt.get("requires_specialist_check") or evt.get("expense_request") or evt.get("refund_request"):
                return "fraud_subgraph"
            return "finance_subgraph"
        if r == "fraud":
            return "fraud_subgraph"
        return "finalize"

    def _route_after_growth(state: CompanyGraphState) -> str:
        g_res = state.get("growth_result") or {}
        if g_res.get("status") in {"disqualified", "needs_clarification", "failed"}:
            return "finalize"
        return "parallel_validation"

    def _route_after_aggregator(state: CompanyGraphState) -> str:
        agg = state.get("aggregator_result") or {}
        if agg.get("valid"):
            return "finalize"
        if agg.get("conflict"):
            return "conflict_resolution"
        return "finalize"

    def _route_after_conflict(state: CompanyGraphState) -> str:
        if state.get("status") == "requires_board":
            return "board_interrupt"
        return "finalize"

    def _route_after_fraud(state: CompanyGraphState) -> str:
        if state.get("route") == "finance":
            return "finance_subgraph"
        return "finalize"

    if StateGraph is None:
        raise RuntimeError("langgraph is required for CompanyGraph.")

    g = StateGraph(CompanyGraphState)
    g.add_node("event_router", event_router_node)
    g.add_node("growth_subgraph", growth_subgraph_node)
    g.add_node("parallel_validation", parallel_validation_node)
    g.add_node("validation_aggregator", validation_aggregator_node)
    g.add_node("conflict_resolution", conflict_resolution_node)
    g.add_node("fraud_subgraph", fraud_subgraph_node)
    g.add_node("delivery_subgraph", delivery_subgraph_node)
    g.add_node("finance_subgraph", finance_subgraph_node)
    g.add_node("board_interrupt", board_interrupt_node)
    g.add_node("finalize", finalize_node)

    g.set_entry_point("event_router")
    g.add_conditional_edges(
        "event_router",
        _route_after_event,
        {
            "growth_subgraph": "growth_subgraph",
            "delivery_subgraph": "delivery_subgraph",
            "finance_subgraph": "finance_subgraph",
            "fraud_subgraph": "fraud_subgraph",
            "finalize": "finalize",
        },
    )
    g.add_conditional_edges(
        "growth_subgraph",
        _route_after_growth,
        {"parallel_validation": "parallel_validation", "finalize": "finalize"},
    )
    g.add_edge("parallel_validation", "validation_aggregator")
    g.add_conditional_edges(
        "validation_aggregator",
        _route_after_aggregator,
        {"conflict_resolution": "conflict_resolution", "finalize": "finalize"},
    )
    g.add_conditional_edges(
        "conflict_resolution",
        _route_after_conflict,
        {"board_interrupt": "board_interrupt", "finalize": "finalize"},
    )
    g.add_conditional_edges(
        "fraud_subgraph",
        _route_after_fraud,
        {"finance_subgraph": "finance_subgraph", "finalize": "finalize"},
    )
    g.add_edge("delivery_subgraph", "finalize")
    g.add_edge("finance_subgraph", "finalize")
    g.add_edge("board_interrupt", "finalize")
    g.add_edge("finalize", END)

    cp = checkpointer if checkpointer is not None else (MemorySaver() if MemorySaver else None)
    return g.compile(checkpointer=cp)

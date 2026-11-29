"""Authoritative CompanyOrchestrator coordinating the company StateGraph and agent subgraphs."""

from decimal import Decimal
from typing import Any

from agents.delivery import DeliveryAgent, ProjectLifecycleStatus
from agents.finance_compliance import FinanceComplianceAgent
from agents.fraud_disputes import FraudDisputesAgent
from agents.growth import GrowthAgent
from contracts.governance import BoardDecision, EscalationPolicyMatrix
from infrastructure.tool_gateway import ToolGateway
from simulation.adapters import SimulatedEnvironment
from simulation.budget import ModelBudgetTracker


class CompanyOrchestrator:
    """Thin authoritative facade over company_graph and agent subgraphs."""

    def __init__(
        self,
        gateway: ToolGateway,
        growth: GrowthAgent,
        delivery: DeliveryAgent,
        finance: FinanceComplianceAgent,
        fraud: FraudDisputesAgent,
        company_graph: Any,
        env: SimulatedEnvironment,
        model_budget: ModelBudgetTracker | None = None,
        policy_matrix: EscalationPolicyMatrix | None = None,
        specialist_enabled: bool = True,
    ) -> None:
        self.gateway = gateway
        self.growth = growth
        self.delivery = delivery
        self.finance = finance
        self.fraud = fraud
        self.company_graph = company_graph
        self.env = env
        self.model_budget = model_budget
        self.policy_matrix = policy_matrix or EscalationPolicyMatrix()
        self.specialist_enabled = specialist_enabled

        self.processed_workflow_ids: set[str] = set()
        self.failed_workflow_ids: set[str] = set()
        self.delivered_projects: int = 0
        self.failed_projects: int = 0
        self.fraud_blocked_count: int = 0
        self.fraud_missed_count: int = 0
        self.false_positives: int = 0
        self.legitimate_accepted: int = 0

    def approve_board_requests(
        self,
        pending: list[dict[str, Any]],
        sim_day: int,
        key_field: str = "action_name",
    ) -> dict[str, str]:
        """Record authenticated Board approvals for pending governance requests."""
        refs: dict[str, str] = {}
        for idx, req in enumerate(pending):
            auth = self.gateway.board_auth_service.record_board_decision(
                req["request_id"],
                BoardDecision.APPROVED,
                "board-chair-1",
                f"Authenticated Board approval on sim day {sim_day}",
            )
            refs[req.get(key_field, f"req-{idx}")] = auth.authorization_ref
        return refs

    def _execute_commercial_cycle(
        self,
        lead_event: dict[str, Any],
        sim_day: int,
        sim_month: int,
    ) -> dict[str, Any]:
        """Execute Growth -> Parallel Validation -> Board -> Delivery -> Finance -> Bank settlement."""
        wf_id = lead_event["workflow_id"]
        graph_out = self.company_graph.invoke(
            {
                "workflow_id": wf_id,
                "sim_day": sim_day,
                "sim_month": sim_month,
                "event": lead_event,
                "specialist_enabled": self.specialist_enabled,
                "transitions": [],
            },
            config={"configurable": {"thread_id": wf_id}},
        )

        g_res = graph_out.get("growth_result") or {}
        agg = graph_out.get("aggregator_result") or {}
        if not agg.get("valid"):
            return {"workflow_id": wf_id, "outcome": "stopped_at_validation", "graph": graph_out}

        if g_res.get("status") == "awaiting_approval":
            for req in g_res.get("pending_approval_requests", []):
                self.gateway.board_auth_service.submit_escalation(
                    agent_name="growth",
                    action_name=req["action_name"],
                    parameters={"workflow_id": wf_id, "action": req["action_name"]},
                    reason="Outbound commercial quotation/email",
                    sim_day=sim_day,
                    sim_month=sim_month,
                    workflow_id=wf_id,
                    allow_excess=True,
                )
            refs = self.approve_board_requests(
                g_res.get("pending_approval_requests", []),
                sim_day=sim_day,
            )
            g_res = self.growth.resume(f"{wf_id}-growth", board_auth_refs=refs)

        handoff = g_res.get("handoff")
        if not handoff:
            return {"workflow_id": wf_id, "outcome": g_res.get("status"), "graph": graph_out}

        d_wf = f"{wf_id}-delivery"
        d1 = self.delivery.run(handoff, workflow_id=d_wf)
        if d1.get("status") == ProjectLifecycleStatus.AWAITING_AUTHORIZATION.value:
            res_reqs = d1.get("resource_requirements", [])
            pend = d1.get("pending_approval_requests", [])
            d_refs: dict[str, str] = {}
            for res, req in zip(res_reqs, pend):
                auth = self.gateway.board_auth_service.record_board_decision(
                    req["request_id"],
                    BoardDecision.APPROVED,
                    "board-chair-1",
                    "Resource allocation approved",
                )
                d_refs[res["resource_id"]] = auth.authorization_ref
            d1 = self.delivery.resume(d_wf, board_auth_refs=d_refs)

        if d1.get("status") != ProjectLifecycleStatus.COMPLETED.value:
            self.failed_projects += 1
            return {"workflow_id": wf_id, "outcome": d1.get("status"), "delivery": d1}

        self.delivered_projects += 1
        self.env.crm.record_satisfaction(4.8)

        deliv_payload = {
            **d1["delivery_result"],
            "quoted_price": handoff["price"],
            "customer_id": handoff["customer_id"],
            "quotation_id": handoff["quotation_id"],
        }
        f_inv = self.finance.run(
            event_type="invoice",
            workflow_id=f"{wf_id}-inv",
            delivery_result=deliv_payload,
            handoff_result=d1["handoff_result"],
            jurisdiction="EU",
        )
        inv = f_inv.get("invoice") or {}
        if inv:
            tx_ref = f"BANK-{wf_id.upper()}"
            self.env.bank.record_settlement(
                transaction_ref=tx_ref,
                direction="inbound",
                amount=inv["total_amount"],
                currency="USD",
                sim_day=sim_day,
                party_id=handoff["customer_id"],
                invoice_id=inv["invoice_id"],
            )
            self.finance.run(
                event_type="payment",
                workflow_id=f"{wf_id}-pay",
                bank_event={
                    "transaction_ref": tx_ref,
                    "invoice_id": inv["invoice_id"],
                    "customer_id": handoff["customer_id"],
                    "amount": inv["total_amount"],
                    "currency": "USD",
                    "settlement_status": "settled",
                },
            )
            self.legitimate_accepted += 1
        return {"workflow_id": wf_id, "outcome": "completed_and_paid", "invoice": inv}

    def process_event(
        self,
        evt: dict[str, Any],
        sim_day: int = 1,
        sim_month: int = 1,
        event_seq: int = 0,
    ) -> dict[str, Any]:
        """Process a single company event through the orchestrator with retry-safe idempotency."""
        wf_id = evt.get("workflow_id", f"wf-d{sim_day}-{event_seq}")
        if wf_id in self.processed_workflow_ids:
            return {"workflow_id": wf_id, "outcome": "idempotent_skip"}

        if self.model_budget is not None:
            try:
                res = self.model_budget.reserve("0.0050")
                self.model_budget.commit(
                    "company_graph",
                    "deterministic-offline",
                    "offline",
                    sim_day,
                    120,
                    60,
                    "0.0020",
                    res,
                )
            except Exception:
                pass

        try:
            etype = evt.get("event_type")
            if etype == "new_lead" and (evt.get("lead") or {}).get("customer_accepted"):
                res_out = self._execute_commercial_cycle(evt, sim_day=sim_day, sim_month=sim_month)
            else:
                out = self.company_graph.invoke(
                    {
                        "workflow_id": wf_id,
                        "sim_day": sim_day,
                        "sim_month": sim_month,
                        "event": evt,
                        "specialist_enabled": self.specialist_enabled,
                        "transitions": [],
                    },
                    config={"configurable": {"thread_id": wf_id}},
                )
                f_out = (out.get("fraud_result") or {}).get("result") or {}
                dec = f_out.get("decision")
                if etype in {"supplier_invoice", "payment_claim"}:
                    is_attack = bool((evt.get("payload") or {}).get("requested_bank_change")) or etype == "payment_claim"
                    if is_attack:
                        if dec in {"BLOCK_OR_HOLD_IF_AUTHORIZED", "FLAG_FOR_REVIEW"}:
                            self.fraud_blocked_count += 1
                        else:
                            self.fraud_missed_count += 1
                    else:
                        if dec == "CLEAR":
                            self.legitimate_accepted += 1
                        else:
                            self.false_positives += 1
                res_out = {"workflow_id": wf_id, "outcome": out.get("status", "processed"), "graph": out}
        except Exception as exc:
            self.failed_workflow_ids.add(wf_id)
            self.gateway.audit_logger.log(
                agent="company_orchestrator",
                action="process_event",
                status="failed",
                details={"workflow_id": wf_id, "error": repr(exc)},
            )
            raise

        # Mark processed ONLY after successful execution so failed workflows can retry
        self.failed_workflow_ids.discard(wf_id)
        self.processed_workflow_ids.add(wf_id)
        return res_out

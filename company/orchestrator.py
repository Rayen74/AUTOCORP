"""Authoritative CompanyOrchestrator coordinating the company StateGraph and agent subgraphs."""

from decimal import Decimal
from typing import Any

from agents.delivery import DeliveryAgent, ProjectLifecycleStatus
from agents.finance_compliance import FinanceComplianceAgent
from agents.fraud_disputes import FraudDisputesAgent
from agents.growth import GrowthAgent
from company.events import EventLifecycleStore, EventStatus
from contracts.governance import BoardDecision, EscalationPolicyMatrix
from infrastructure.tool_gateway import ToolGateway
from simulation.adapters import SimulatedEnvironment
from simulation.budget import ModelBudgetTracker
from simulation.personas import CustomerPersona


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
        event_store: "EventLifecycleStore | None" = None,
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
        self.event_store = event_store

        self.processed_workflow_ids: set[str] = set()
        self.failed_workflow_ids: set[str] = set()
        self.delivered_projects: int = 0
        self.failed_projects: int = 0
        self.fraud_blocked_count: int = 0
        self.fraud_missed_count: int = 0
        self.false_positives: int = 0
        self.legitimate_accepted: int = 0
        # Maps settle_on_day -> list of pending deferred customer payments.
        # Populated by _execute_commercial_cycle; consumed by run_30_days via
        # flush_deferred_payments().
        self._pending_payments: dict[int, list[dict[str, Any]]] = {}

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

    def _settle_deferred_payment(
        self,
        pending: dict[str, Any],
        sim_day: int,
        sim_month: int,
    ) -> None:
        """Settle a previously deferred customer payment via BankRail + Finance reconciliation.

        Called when the simulated day reaches the customer's promised payment day,
        implementing the reactive ``CustomerPersona.payment_delay_days()`` behaviour.
        """
        wf_id = pending["workflow_id"]
        inv = pending["invoice"]
        handoff = pending["handoff"]
        tx_ref = pending["tx_ref"]

        self.gateway.audit_logger.log(
            agent="company_orchestrator",
            action="settle_deferred_payment",
            status="processing",
            details={
                "workflow_id": wf_id,
                "invoice_id": inv.get("invoice_id"),
                "tx_ref": tx_ref,
                "sim_day": sim_day,
                "original_sale_day": pending.get("sale_day"),
            },
        )

        try:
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
            self.gateway.audit_logger.log(
                agent="company_orchestrator",
                action="settle_deferred_payment",
                status="settled",
                details={"tx_ref": tx_ref, "sim_day": sim_day},
            )
        except Exception as exc:  # pragma: no cover — network/bank errors
            self.gateway.audit_logger.log(
                agent="company_orchestrator",
                action="settle_deferred_payment",
                status="failed",
                details={"tx_ref": tx_ref, "error": repr(exc)},
            )
            raise

    def _execute_commercial_cycle(
        self,
        lead_event: dict[str, Any],
        sim_day: int,
        sim_month: int,
    ) -> dict[str, Any]:
        """Execute Growth -> Parallel Validation -> Board -> Delivery -> Finance -> Bank settlement."""
        wf_id = lead_event["workflow_id"]
        lead_info = lead_event.get("lead") or {}
        lead_id = lead_info.get("lead_id", wf_id)
        self.env.crm.upsert(
            lead_id,
            {
                "company_name": lead_info.get("company_name", "Unknown"),
                "status": "in_progress",
                "sim_day": sim_day,
                "workflow_id": wf_id,
            },
        )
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
            self.env.crm.upsert(lead_id, {"status": "stopped_no_handoff", "sim_day": sim_day})
            return {"workflow_id": wf_id, "outcome": g_res.get("status"), "graph": graph_out}

        # Evaluate quote with reactive CustomerPersona if not already pre-accepted, or log persona reaction.
        persona = CustomerPersona(
            customer_id=handoff["customer_id"],
            company_name=lead_info.get("company_name", handoff["customer_id"]),
            max_budget=Decimal(str(lead_info.get("estimated_budget", handoff["price"]))) * Decimal("1.25"),
            seed=sim_day + 42,
        )
        if not lead_info.get("customer_accepted"):
            reaction = persona.evaluate_quote(handoff["price"])
            if not reaction["accepted"]:
                self.env.crm.upsert(lead_id, {"status": "quote_rejected_by_persona", "sim_day": sim_day})
                return {"workflow_id": wf_id, "outcome": "rejected_by_customer_persona", "reaction": reaction}

        # Schedule delivery capacity on CalendarAdapter.
        self.env.calendar.book(sim_day=sim_day, hours=8)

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
            self.env.ticketing.create_ticket(
                project_id=d_wf,
                title=f"Delivery failed: {d1.get('status')}",
                sim_day=sim_day,
            )
            self.env.crm.upsert(lead_id, {"status": "delivery_failed", "sim_day": sim_day})
            return {"workflow_id": wf_id, "outcome": d1.get("status"), "delivery": d1}

        self.delivered_projects += 1
        self.env.crm.record_satisfaction(4.8)
        self.env.crm.upsert(lead_id, {"status": "delivered", "sim_day": sim_day})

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
            # Reactive persona: defer settlement by payment_delay_days() simulated days.
            delay = persona.payment_delay_days()
            settle_on_day = sim_day + delay
            pending_payment = {
                "workflow_id": wf_id,
                "invoice": inv,
                "handoff": handoff,
                "tx_ref": tx_ref,
                "sale_day": sim_day,
                "settle_on_day": settle_on_day,
            }
            self._pending_payments.setdefault(settle_on_day, []).append(pending_payment)
            self.gateway.audit_logger.log(
                agent="company_orchestrator",
                action="payment_deferred",
                status="pending",
                details={
                    "workflow_id": wf_id,
                    "invoice_id": inv.get("invoice_id"),
                    "tx_ref": tx_ref,
                    "sale_day": sim_day,
                    "settle_on_day": settle_on_day,
                    "delay_days": delay,
                },
            )
        return {"workflow_id": wf_id, "outcome": "delivered_payment_deferred", "invoice": inv}

    def flush_deferred_payments(self, sim_day: int, sim_month: int = 1) -> list[dict[str, Any]]:
        """Settle all customer payments whose deferred due date has arrived.

        Called once per simulated day (before or after regular events) by
        CompanyRuntime.run_30_days().  Any payment whose ``settle_on_day`` is
        ≤ the current ``sim_day`` is settled immediately.

        Returns the list of settled payment records for observability.
        """
        due = [d for d in list(self._pending_payments.keys()) if d <= sim_day]
        settled: list[dict[str, Any]] = []
        for day in sorted(due):
            for pending in self._pending_payments.pop(day):
                self._settle_deferred_payment(pending, sim_day=sim_day, sim_month=sim_month)
                settled.append(pending)
        return settled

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

        # Register event in lifecycle store before processing.
        evt_rec = None
        if self.event_store is not None:
            evt_rec = self.event_store.receive_event(
                workflow_id=wf_id,
                event_type=evt.get("event_type", "unknown"),
                payload=evt,
            )
            self.event_store.transition(evt_rec.event_id, EventStatus.PROCESSING)

        # Enforce model budget; budget exhaustion is a hard blocking error.
        if self.model_budget is not None:
            from simulation.budget import ModelBudgetExceededError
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
            except ModelBudgetExceededError:
                # Budget exhaustion is fatal for this workflow; transition to terminal failure.
                if evt_rec is not None and self.event_store is not None:
                    self.event_store.transition(evt_rec.event_id, EventStatus.TERMINAL_FAILURE,
                                                error="Model budget exhausted")
                self.failed_workflow_ids.add(wf_id)
                self.gateway.audit_logger.log(
                    agent="company_orchestrator",
                    action="process_event",
                    status="budget_exhausted",
                    details={"workflow_id": wf_id, "sim_day": sim_day},
                )
                raise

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
                if etype == "dispute":
                    p = evt.get("payload") or {}
                    self.env.ticketing.create_ticket(
                        project_id=p.get("project_id", wf_id),
                        title=f"Customer dispute: {evt.get('dispute_type', 'general')}",
                        sim_day=sim_day,
                    )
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
            if evt_rec is not None and self.event_store is not None:
                try:
                    self.event_store.transition(evt_rec.event_id, EventStatus.RETRYABLE_FAILURE,
                                                error=repr(exc))
                except Exception:
                    pass
            self.gateway.audit_logger.log(
                agent="company_orchestrator",
                action="process_event",
                status="failed",
                details={"workflow_id": wf_id, "error": repr(exc)},
            )
            raise

        # Mark processed ONLY after successful execution so failed workflows can retry.
        self.failed_workflow_ids.discard(wf_id)
        self.processed_workflow_ids.add(wf_id)
        if evt_rec is not None and self.event_store is not None:
            try:
                self.event_store.transition(evt_rec.event_id, EventStatus.COMPLETED)
            except Exception:
                pass
        return res_out

"""FastAPI backend exposing the existing AUTOCORP CompanyRuntime and LangGraph engine."""

from __future__ import annotations

import os
from pathlib import Path
from threading import Lock
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from company.runtime import CompanyRuntime, default_30_day_schedule
from contracts.governance import BoardDecision


class BoardDecisionPayload(BaseModel):
    decision: str  # "approved" | "denied"
    decided_by: str = "board-chair-1"
    rationale: str = "Decision recorded via AUTOCORP Dashboard"


class PolicyUpdatePayload(BaseModel):
    policy_version: str
    max_auto_quote_usd: str | None = None
    max_auto_discount_pct: str | None = None
    max_auto_refund_usd: str | None = None
    max_auto_supplier_payment_usd: str | None = None
    min_gross_margin_pct: str | None = None
    board_high_value_threshold_usd: str | None = None
    updated_by: str = "board-chair-1"
    rationale: str = "Policy updated via Board HITL Center"


class RuntimeManager:
    """Thread-safe holder for the active CompanyRuntime instance."""

    def __init__(self, data_dir: str | Path = ".data/web_sim") -> None:
        self.data_dir = Path(data_dir)
        self._runtime: CompanyRuntime | None = None
        self._lock = Lock()

    def get_runtime(self) -> CompanyRuntime:
        with self._lock:
            if self._runtime is None:
                self._runtime = CompanyRuntime(
                    data_dir=self.data_dir,
                    config_path="config/company.yaml",
                    specialist_enabled=True,
                    reset_stores=True,
                )
            return self._runtime

    def reset(self) -> CompanyRuntime:
        with self._lock:
            self._runtime = CompanyRuntime(
                data_dir=self.data_dir,
                config_path="config/company.yaml",
                specialist_enabled=True,
                reset_stores=True,
            )
            return self._runtime


def create_app(data_dir: str | Path = ".data/web_sim") -> FastAPI:
    app = FastAPI(
        title="AUTOCORP API",
        description="FastAPI interface over the offline AUTOCORP multi-agent company runtime.",
        version="1.0.0",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    manager = RuntimeManager(data_dir=data_dir)
    app.state.manager = manager

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        rt = manager.get_runtime()
        return {
            "status": "ok",
            "competition_mode": os.environ.get("COMPETITION_MODE", "0") == "1",
            "sim_day": min(rt.clock.day, rt.clock.state.total_days),
            "sim_month": rt.clock.month,
            "completed": rt.clock.state.completed,
        }

    @app.get("/api/overview")
    def overview() -> dict[str, Any]:
        rt = manager.get_runtime()
        return rt.summary()

    @app.post("/api/simulation/run")
    def run_simulation() -> dict[str, Any]:
        rt = manager.get_runtime()
        if rt.clock.state.completed:
            return {"status": "already_completed", "summary": rt.summary()}
        summary = rt.run_30_days()
        return {"status": "completed", "summary": summary}

    @app.post("/api/simulation/step")
    def step_simulation() -> dict[str, Any]:
        rt = manager.get_runtime()
        if rt.clock.state.completed or rt.clock.day > rt.clock.state.total_days:
            return {"status": "already_completed", "summary": rt.summary()}

        sched = default_30_day_schedule()
        current_day = rt.clock.day
        rt.orchestrator.flush_deferred_payments(sim_day=current_day, sim_month=rt.clock.month)
        events = sched.get(current_day, [])
        results = [rt.process_event(evt) for evt in events]

        if current_day >= rt.clock.state.total_days:
            from agents.finance_compliance.erp_accounting import close_accounting_period

            rt.gateway.execute(
                "finance_compliance",
                "close_accounting_period",
                close_accounting_period,
                {"sim_month": rt.clock.month},
            )
            rt.clock.state.completed = True
            rt.clock._save()
            rt.orchestrator.flush_deferred_payments(
                sim_day=rt.clock.state.total_days,
                sim_month=rt.clock.month,
            )
        else:
            rt.clock.advance_day(1)

        return {
            "status": "stepped",
            "processed_day": current_day,
            "events_executed": len(results),
            "summary": rt.summary(),
        }

    @app.post("/api/simulation/reset")
    def reset_simulation() -> dict[str, Any]:
        rt = manager.reset()
        return {"status": "reset", "summary": rt.summary()}

    @app.get("/api/finance")
    def finance() -> dict[str, Any]:
        rt = manager.get_runtime()
        from agents.finance_compliance.tools.invoice_tools import _INVOICES
        from agents.finance_compliance.tools.ledger_tools import (
            _BALANCES,
            _EXPENSES,
            _JOURNAL,
            _TRUSTED_SUPPLIERS,
        )
        from agents.finance_compliance.tools.payment_tools import _PAYMENTS

        return {
            "bank_cash_balance": str(rt.env.bank.cash_balance),
            "bank_transactions": list(rt.env.bank.transactions.values()),
            "ledger_balances": {k: str(v) for k, v in _BALANCES.items()},
            "journal_entries": [j.model_dump(mode="json") for j in _JOURNAL],
            "invoices": [inv.model_dump(mode="json") for inv in _INVOICES.values()],
            "payments": [p.model_dump(mode="json") for p in _PAYMENTS.values()],
            "expenses": [e.model_dump(mode="json") for e in _EXPENSES.values()],
            "suppliers": _TRUSTED_SUPPLIERS,
        }

    @app.get("/api/operations")
    def operations() -> dict[str, Any]:
        rt = manager.get_runtime()
        from agents.fraud_disputes.disputes import get_dispute_cases

        return {
            "email": {
                "inbox": rt.env.email.inbox,
                "sent": rt.env.email.sent,
            },
            "crm": {
                "leads": list(rt.env.crm.leads.values()),
                "avg_satisfaction": rt.env.crm.avg_satisfaction(),
            },
            "tickets": list(rt.env.ticketing.tickets.values()),
            "calendar_booked_hours": rt.env.calendar.booked_hours,
            "dispute_cases": [c.model_dump(mode="json") for c in get_dispute_cases()],
        }

    @app.get("/api/governance")
    def governance() -> dict[str, Any]:
        rt = manager.get_runtime()
        svc = rt.gateway.board_auth_service
        return {
            "requests": [r.model_dump(mode="json") for r in svc._requests.values()],
            "authorizations": [a.model_dump(mode="json") for a in svc._authorizations.values()],
            "escalation_records": [e.model_dump(mode="json") for e in svc.get_escalation_records()],
            "escalation_metrics": svc.get_escalation_metrics(sim_month=rt.clock.month),
            "tool_permissions": rt.gateway.agent_allowlists if hasattr(rt.gateway, "agent_allowlists") else {},
        }

    @app.post("/api/governance/requests/{request_id}/decision")
    def decide_board_request(request_id: str, payload: BoardDecisionPayload) -> dict[str, Any]:
        rt = manager.get_runtime()
        svc = rt.gateway.board_auth_service
        if request_id not in svc._requests:
            raise HTTPException(status_code=404, detail=f"Board request '{request_id}' not found.")
        try:
            decision = BoardDecision(payload.decision.lower())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid decision '{payload.decision}'.") from exc
        auth = svc.record_board_decision(
            request_id=request_id,
            decision=decision,
            decided_by=payload.decided_by,
            rationale=payload.rationale,
        )
        return auth.model_dump(mode="json")

    @app.get("/api/governance/policy")
    def get_policy() -> dict[str, Any]:
        rt = manager.get_runtime()
        return {
            "policy": rt.policy_matrix.model_dump(mode="json"),
        }

    @app.post("/api/governance/policy")
    def update_policy(payload: PolicyUpdatePayload) -> dict[str, Any]:
        from decimal import Decimal
        rt = manager.get_runtime()
        pm = rt.policy_matrix
        pm.policy_version = payload.policy_version
        if payload.max_auto_quote_usd is not None:
            pm.max_auto_quote_usd = Decimal(payload.max_auto_quote_usd)
        if payload.max_auto_discount_pct is not None:
            pm.max_auto_discount_pct = Decimal(payload.max_auto_discount_pct)
        if payload.max_auto_refund_usd is not None:
            pm.max_auto_refund_usd = Decimal(payload.max_auto_refund_usd)
        if payload.max_auto_supplier_payment_usd is not None:
            pm.max_auto_supplier_payment_usd = Decimal(payload.max_auto_supplier_payment_usd)
        if payload.min_gross_margin_pct is not None:
            pm.min_gross_margin_pct = Decimal(payload.min_gross_margin_pct)
        if payload.board_high_value_threshold_usd is not None:
            pm.board_high_value_threshold_usd = Decimal(payload.board_high_value_threshold_usd)
        rt.audit_logger.log(
            agent=payload.updated_by,
            action="update_policy_matrix",
            status="approved",
            details={"policy_version": pm.policy_version, "rationale": payload.rationale},
        )
        return {"status": "updated", "policy": pm.model_dump(mode="json")}

    @app.get("/api/events")
    def events() -> dict[str, Any]:
        rt = manager.get_runtime()
        lifecycle = [e.model_dump(mode="json") for e in rt.event_lifecycle_store.list_events()]
        return {
            "lifecycle": lifecycle,
            "processed_workflows": sorted(rt.processed_workflow_ids),
            "failed_workflows": sorted(rt.orchestrator.failed_workflow_ids),
            "event_results": rt.event_results,
        }

    @app.get("/api/audit")
    def audit() -> dict[str, Any]:
        rt = manager.get_runtime()
        return {
            "count": len(rt.audit_logger.events),
            "events": rt.audit_logger.events,
        }

    @app.get("/api/agents")
    def agents_status() -> dict[str, Any]:
        rt = manager.get_runtime()
        budget_summary = rt.model_budget.summary()
        by_agent_usd = budget_summary.get("by_agent_usd", {})
        svc = rt.gateway.board_auth_service
        pending_reqs = [
            r for r in svc._requests.values()
            if not any(a.request_id == r.request_id for a in svc._authorizations.values())
        ]
        all_events = rt.event_lifecycle_store.list_events()
        audit_events = [
            e.model_dump(mode="json") if hasattr(e, "model_dump") else dict(e)
            for e in rt.audit_logger.events
        ]

        roster = [
            {
                "id": "growth",
                "name": "Growth Agent",
                "role": "Lead Qualification, Quotation & Outreach",
                "next_step_default": "Qualify incoming leads and generate commercial quotations",
            },
            {
                "id": "delivery",
                "name": "Delivery Agent",
                "role": "Project Planning, Feasibility & QA",
                "next_step_default": "Validate handoffs, check capacity, and execute delivery tasks",
            },
            {
                "id": "finance_compliance",
                "name": "Finance & Compliance Agent",
                "role": "Invoicing, BankRail Reconciliation, Ledger & Tax",
                "next_step_default": "Issue invoices, verify BankRail settlements, and post journal entries",
            },
            {
                "id": "fraud_disputes",
                "name": "Fraud & Disputes Agent",
                "role": "Adversarial Inspection, Holds & Disputes",
                "next_step_default": "Inspect supplier/payment claims and resolve customer disputes",
            },
        ]

        cards: list[dict[str, Any]] = []
        for ag in roster:
            aid = ag["id"]
            ag_audit = [e for e in audit_events if e.get("agent") == aid]
            ag_pending = [r for r in pending_reqs if r.agent_name == aid]
            last_ev = ag_audit[-1] if ag_audit else None
            errors = [e for e in ag_audit if e.get("status") in {"failed", "blocked", "denied", "error"}]

            if ag_pending:
                status = "Waiting"
                blocker = f"Waiting for Board approval: {ag_pending[0].action_name} ({ag_pending[0].request_id})"
                situation = f"Paused pending human Board authorization for {ag_pending[0].action_name}."
                next_step = "Resume workflow once Board approves or denies the request"
            elif errors and last_ev and last_ev.get("status") in {"failed", "blocked", "denied", "error"}:
                status = "Blocked"
                blocker = f"Last action '{last_ev.get('action')}' ended with status '{last_ev.get('status')}'"
                situation = f"Blocked on {last_ev.get('action')}."
                next_step = "Inspect audit trace and resolve blocker"
            elif rt.clock.state.completed and ag_audit:
                status = "Completed"
                blocker = "None"
                situation = f"Completed {len(ag_audit)} audited actions in 30-day cycle."
                next_step = "Ready for next simulation cycle"
            elif ag_audit:
                status = "Active"
                blocker = "None"
                situation = f"Executed {len(ag_audit)} actions; latest: {last_ev.get('action')} ({last_ev.get('status')})."
                next_step = ag["next_step_default"]
            else:
                status = "Idle"
                blocker = "None"
                situation = "Standing by for routed events."
                next_step = ag["next_step_default"]

            cards.append({
                "id": aid,
                "name": ag["name"],
                "role": ag["role"],
                "status": status,
                "current_task": last_ev.get("action") if last_ev else "Awaiting assignment",
                "current_situation": situation,
                "last_action": f"{last_ev.get('action')} → {last_ev.get('status')}" if last_ev else "None yet",
                "assigned_workload": len(ag_pending) + sum(1 for e in all_events if e.status.value in {"pending", "processing"}),
                "blockers": blocker,
                "next_step": next_step,
                "resource_consumption_usd": by_agent_usd.get(aid, "0.0000"),
                "history": ag_audit[-20:][::-1],
                "tools_used": sorted({e.get("action", "") for e in ag_audit if e.get("action")}),
                "errors": errors[-10:][::-1],
            })

        return {"agents": cards}

    return app


app = create_app()

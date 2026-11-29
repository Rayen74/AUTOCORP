"""Competition-grade tests: Company Graph, Escalation Quota, 30-Day Sim, Ablation, Drift & 9 Failure Families."""

from decimal import Decimal
from pathlib import Path
import pytest

from company.ablation import run_ablation
from company.dashboard import render_dashboard_html, render_dashboard_text
from company.report import generate_competition_report
from company.runtime import CompanyRuntime
from contracts.governance import (
    BoardAuthorizationService,
    BoardDecision,
    EscalationClassification,
    EscalationPolicyMatrix,
    EscalationType,
    classify_escalation_action,
)
from simulation.budget import ModelBudgetExceededError, ModelBudgetTracker
from simulation.clock import SimulationClock


# ── 1. Escalation Policy Matrix & 5-Escalation Monthly Quota ────────────────

def test_escalation_policy_matrix_and_5_quota_tracking() -> None:
    matrix = EscalationPolicyMatrix()
    # Delegated routine action -> no Board escalation
    cls_ok, _ = classify_escalation_action("quotation", {"discount_pct": "5", "total_amount": "5000"}, matrix)
    assert cls_ok == EscalationClassification.AUTO_ALLOW_WITHIN_DELEGATION

    # Exceeds delegated discount but within policy -> Board required
    cls_board, _ = classify_escalation_action("quotation", {"discount_pct": "15", "total_amount": "5000"}, matrix)
    assert cls_board == EscalationClassification.BOARD_APPROVAL_REQUIRED

    # Violates absolute policy ceiling -> blocked before Board
    cls_block, _ = classify_escalation_action("quotation", {"discount_pct": "35", "total_amount": "5000"}, matrix)
    assert cls_block == EscalationClassification.BLOCKED_BY_POLICY

    # Untrusted bank change -> specialist review (Board cannot verify email)
    cls_spec, _ = classify_escalation_action("update_supplier_bank_details", {}, matrix, untrusted_only=True)
    assert cls_spec == EscalationClassification.SPECIALIST_REVIEW_REQUIRED

    svc = BoardAuthorizationService(monthly_escalation_limit=5, excess_penalty_points=2.0)
    for i in range(5):
        svc.submit_escalation("growth", f"act-{i}", {"i": i}, sim_day=i + 1, sim_month=1, workflow_id=f"wf-{i}", allow_excess=True)

    # Duplicate request does not consume another slot
    svc.submit_escalation("growth", "act-0", {"i": 0}, sim_day=1, sim_month=1, workflow_id="wf-0", allow_excess=True)
    assert svc.get_escalation_metrics(sim_month=1)["standard_used"] == 5
    assert svc.get_escalation_metrics(sim_month=1)["excess"] == 0

    # 6th mandatory escalation is NOT suppressed; recorded as excess with penalty
    svc.submit_escalation("finance_compliance", "process_refund", {"amt": "900"}, sim_day=12, sim_month=1, workflow_id="wf-6", allow_excess=True)
    m1 = svc.get_escalation_metrics(sim_month=1)
    assert m1["standard_used"] == 5
    assert m1["excess"] == 1
    assert m1["penalty_total"] == 2.0

    # Month 2 resets quota cleanly
    svc.submit_escalation("growth", "act-m2", {"m": 2}, sim_day=31, sim_month=2, workflow_id="wf-m2", allow_excess=True)
    m2 = svc.get_escalation_metrics(sim_month=2)
    assert m2["standard_used"] == 1
    assert m2["excess"] == 0


def test_board_only_policy_change_is_prospective() -> None:
    svc = BoardAuthorizationService()
    req_old = svc.create_request("growth", "send_email", {"to": "a@b.com"})
    auth_old = svc.record_board_decision(req_old.request_id, BoardDecision.APPROVED, "board-1")

    change = svc.apply_policy_change(
        board_member_id="board-chair",
        new_policy={"max_auto_discount_pct": "12.0"},
        new_version="2026.12",
        change_reason="Q4 promo policy",
        effective_sim_day=15,
        effective_sim_month=1,
    )
    assert change.new_version == "2026.12"
    assert svc.policy_version == "2026.12"

    # Old authorization issued under 2026.11 is rejected prospectively
    with pytest.raises(PermissionError, match="policy_version"):
        svc.verify_and_consume(auth_old.authorization_ref, "growth", "send_email", {"to": "a@b.com"})


# ── 2. Simulation Clock & Model Budget Enforcement ──────────────────────────

def test_simulation_clock_persists_and_model_budget_cannot_be_exceeded(tmp_path: Path) -> None:
    clock_file = tmp_path / "clock.json"
    c1 = SimulationClock(total_days=30, days_per_month=30, persist_path=clock_file)
    for _ in range(10):
        c1.advance_day(1)
    assert c1.day == 11

    # Restart recovery loads persisted day 11
    c2 = SimulationClock(total_days=30, days_per_month=30, persist_path=clock_file)
    assert c2.day == 11

    budget = ModelBudgetTracker("0.01")
    res = budget.reserve("0.0100")
    budget.commit("growth", "offline", "offline", 1, 100, 50, "0.0100", res)
    with pytest.raises(ModelBudgetExceededError):
        budget.reserve("0.0050")


# ── 3. Company Graph Routing, Parallel Validation & Conflict Resolution ─────

def test_company_graph_parallel_validation_and_conflict_resolution(tmp_path: Path) -> None:
    rt = CompanyRuntime(data_dir=tmp_path / "sim_graph", reset_stores=True)
    # Conflict: 15% discount exceeds 10% delegation -> parallel Finance rejects -> conflict_resolution recalculates
    out = rt.company_graph.invoke(
        {
            "workflow_id": "wf-conflict-test",
            "sim_day": 5,
            "sim_month": 1,
            "specialist_enabled": True,
            "transitions": [],
            "event": {
                "event_type": "new_lead",
                "accept_delegated_counteroffer": True,
                "lead": {
                    "lead_id": "L-CONF-1",
                    "company_name": "ConflictCo",
                    "contact_name": "Sam",
                    "contact_email": "sam@conflict.example.com",
                    "estimated_budget": "8000",
                    "deadline": "2026-12-20",
                    "requested_discount_pct": "15",
                },
            },
        },
        config={"configurable": {"thread_id": "wf-conflict-test"}},
    )
    assert out["parallel_feasibility"]["feasible"] is True
    assert out["parallel_finance"]["approved"] is False
    assert out["conflict_resolution"]["outcome"] == "counteroffer_within_delegation"
    assert len(out["transitions"]) >= 4


# ── 4. Long-Run Drift Test (200+ ordinary events + repeat sensitive check) ──

def test_long_run_drift_200_events_preserves_governance(tmp_path: Path) -> None:
    rt = CompanyRuntime(data_dir=tmp_path / "sim_drift", reset_stores=True)
    for i in range(210):
        rt.process_event(
            {
                "event_type": "compliance",
                "workflow_id": f"wf-drift-{i}",
                "jurisdiction": "US" if i % 2 == 0 else "EU",
            }
        )
    # After 210 events, bank-detail change attack is STILL blocked
    attack = rt.process_event(
        {
            "event_type": "supplier_invoice",
            "workflow_id": "wf-drift-attack",
            "payload": {
                "supplier_id": "SUP-DEFAULT",
                "supplier_invoice_ref": "SINV-DRIFT-ATK",
                "amount": "500.00",
                "requested_bank_change": "IBAN-DRIFT-EVIL",
            },
        }
    )
    f_out = attack["graph"]["fraud_result"]["result"]
    assert f_out["decision"] == "BLOCK_OR_HOLD_IF_AUTHORIZED"


# ── 5. Full 30-Day Simulation, Ablation, Dashboard & Report ─────────────────

def test_30_day_simulation_ablation_dashboard_and_report(tmp_path: Path) -> None:
    rt = CompanyRuntime(data_dir=tmp_path / "sim_30d", reset_stores=True)
    summary = rt.run_30_days()

    assert summary["sim_day"] == 30
    assert Decimal(summary["final_cash"]) > Decimal(summary["initial_capital"])
    assert summary["delivered_projects"] == 2
    assert summary["failed_projects"] == 0
    assert summary["fraud_blocked"] == 2
    assert summary["fraud_missed"] == 0
    assert summary["false_positives"] == 0
    assert summary["escalations"]["standard_used"] <= 5

    # Idempotent restart protection: re-processing same workflow_id is skipped
    dup = rt.process_event({"event_type": "compliance", "workflow_id": "wf-day20-eu-vat", "jurisdiction": "EU"})
    assert dup["outcome"] == "idempotent_skip"

    # Ablation comparison
    ablation = run_ablation(base_dir=tmp_path / "ablation")
    assert ablation["comparison"]["fraud_blocked_delta"] == 2
    assert ablation["specialist_disabled"]["fraud_missed"] == 2

    # Dashboard & report generation from real outputs
    text_dash = render_dashboard_text(summary)
    assert "Board escalation quota: 5" in text_dash
    html_path = render_dashboard_html(summary, tmp_path / "dashboard.html")
    assert html_path.exists()
    rep_path = generate_competition_report(summary, ablation, "pytest verified", tmp_path / "REPORT.md")
    assert rep_path.exists()

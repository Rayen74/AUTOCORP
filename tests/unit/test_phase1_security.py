"""Mandatory Phase 1 Security & Correctness tests (Part D.1 - D.6)."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import pytest

from agents.delivery import DeliveryAgent, ProjectLifecycleStatus
from agents.delivery.tools import create_project
from agents.finance_compliance import FinanceComplianceAgent
from agents.finance_compliance.tools import create_invoice
from agents.growth import GrowthAgent, LeadProfile
from agents.growth.tools.email_tools import send_email
from contracts.governance import (
    AuthorizationVerificationError,
    BoardAuthorizationService,
    BoardDecision,
    RiskLevel,
)
from contracts.handoff import (
    EvidenceRecord,
    HandoffRequest,
    TrustLevel,
    derive_evidence,
    promote_evidence_trust,
)
from infrastructure.tool_gateway import GovernanceBlockedError, ToolGateway


# ── 1. Board Authorization Tests ─────────────────────────────────────────────

def test_board_auth_all_failure_modes_and_consumption() -> None:
    svc = BoardAuthorizationService()
    params = {"to": "c@example.com", "subject": "Hi", "body": "Body"}
    req = svc.create_request("growth", "send_email", params, "Need outreach")

    # Denied decision is rejected
    denied_auth = svc.record_board_decision(req.request_id, BoardDecision.DENIED, "board-1", "No")
    with pytest.raises(AuthorizationVerificationError):
        svc.verify_and_consume(denied_auth.authorization_ref, "growth", "send_email", params)

    # Forged / nonexistent reference rejected
    with pytest.raises(AuthorizationVerificationError):
        svc.verify_and_consume("auth-forged-123", "growth", "send_email", params)
    with pytest.raises(AuthorizationVerificationError):
        svc.verify_and_consume("nonexistent-ref", "growth", "send_email", params)

    # Expired authorization rejected
    req2 = svc.create_request("growth", "send_email", params)
    expired_auth = svc.record_board_decision(req2.request_id, BoardDecision.APPROVED, "board-1", ttl_seconds=-10)
    with pytest.raises(AuthorizationVerificationError, match="expired"):
        svc.verify_and_consume(expired_auth.authorization_ref, "growth", "send_email", params)

    # Valid authorization fails on wrong agent, wrong action, modified params
    req3 = svc.create_request("growth", "send_email", params)
    valid_auth = svc.record_board_decision(req3.request_id, BoardDecision.APPROVED, "board-1")
    with pytest.raises(AuthorizationVerificationError, match="agent"):
        svc.verify_and_consume(valid_auth.authorization_ref, "delivery", "send_email", params)
    with pytest.raises(AuthorizationVerificationError, match="action"):
        svc.verify_and_consume(valid_auth.authorization_ref, "growth", "send_quotation", params)
    with pytest.raises(AuthorizationVerificationError, match="fingerprint"):
        svc.verify_and_consume(valid_auth.authorization_ref, "growth", "send_email", {**params, "to": "evil@x.com"})

    # Consuming once succeeds, reusing fails
    consumed = svc.verify_and_consume(valid_auth.authorization_ref, "growth", "send_email", params)
    assert consumed.consumed is True
    with pytest.raises(AuthorizationVerificationError, match="consumed"):
        svc.verify_and_consume(valid_auth.authorization_ref, "growth", "send_email", params)


# ── 2. Tool Gateway Permission Tests ─────────────────────────────────────────

def test_tool_gateway_enforces_agent_boundaries_and_never_runs_unauthorized_fn() -> None:
    gw = ToolGateway()
    called = False

    def spy_tool(**kwargs):
        nonlocal called
        called = True
        return {"ok": True}

    # Growth cannot call Delivery-only tools
    with pytest.raises(GovernanceBlockedError, match="not permitted"):
        gw.execute("growth", "create_project", spy_tool, {})
    assert called is False

    # Delivery cannot call Finance-only tools
    with pytest.raises(GovernanceBlockedError, match="not permitted"):
        gw.execute("delivery", "create_invoice", spy_tool, {})
    assert called is False

    # Finance cannot call Growth-only tools
    with pytest.raises(GovernanceBlockedError, match="not permitted"):
        gw.execute("finance_compliance", "send_email", spy_tool, {})
    assert called is False

    # Unknown tool denied even with valid Board auth
    req = gw.board_auth_service.create_request("growth", "mystery_tool", {})
    auth = gw.board_auth_service.record_board_decision(req.request_id, BoardDecision.APPROVED, "board-1")
    with pytest.raises(GovernanceBlockedError, match="unconditionally denied"):
        gw.execute("growth", "mystery_tool", spy_tool, {}, board_auth_ref=auth.authorization_ref)
    assert called is False

    # Caller-provided RiskLevel.LOW cannot downgrade send_email (MEDIUM + Board auth)
    with pytest.raises(GovernanceBlockedError):
        gw.execute("growth", "send_email", spy_tool, {"to": "a", "subject": "b", "body": "c"}, risk_level=RiskLevel.LOW)
    assert called is False


# ── 3. Handoff Receipt & Scoped Reference Tests ──────────────────────────────

def test_handoff_rejects_forged_cross_workflow_and_failed_receipts() -> None:
    gw = ToolGateway()
    delivery = DeliveryAgent(gateway=gw)

    def _make_ho(**overrides) -> HandoffRequest:
        base = dict(
            workflow_id="wf-target",
            source_agent="growth",
            target_agent="delivery",
            customer_id="C-1",
            quotation_id="Q-1",
            service="growth",
            approved_scope="Scope",
            deliverables=["Training"],
            price=Decimal("2500.00"),
            deadline="2027-05-01",
            customer_acceptance_status="accepted",
            authorization_references=["auth-fake-approval-123"],
            execution_receipt_ids=["rcpt-fake"],
            policy_version="2026.11",
        )
        base.update(overrides)
        return HandoffRequest(**base)

    # Fake receipt/auth rejected
    assert delivery.run(_make_ho())["status"] == ProjectLifecycleStatus.REJECTED.value

    # Real receipt from ANOTHER workflow rejected
    p = {"to": "a@b.com", "subject": "s", "body": "b"}
    r = gw.board_auth_service.create_request("growth", "send_email", p)
    a = gw.board_auth_service.record_board_decision(r.request_id, BoardDecision.APPROVED, "board-1")
    gw.execute("growth", "send_email", send_email, p, board_auth_ref=a.authorization_ref, run_id="wf-other")
    other_rcpt = gw.get_receipts("wf-other", "growth")[0].receipt_id

    res_cross = delivery.run(
        _make_ho(authorization_references=[a.authorization_ref], execution_receipt_ids=[other_rcpt])
    )
    assert res_cross["status"] == ProjectLifecycleStatus.REJECTED.value

    # Unrelated audit events from wf-other are never returned by get_receipts("wf-target", "growth")
    assert gw.get_receipts("wf-target", "growth") == []


# ── 4. Budget Cumulative & Concurrency Tests ─────────────────────────────────

def test_atomic_cumulative_and_concurrent_budget_reservations() -> None:
    gw = ToolGateway()
    # Batch exceeding budget is rejected atomically with zero partial reservation
    with pytest.raises(GovernanceBlockedError, match="exceeds remaining budget"):
        gw.reserve_budget_batch("PRJ-B1", Decimal("1000.00"), [Decimal("600.00"), Decimal("500.00")])
    rec = gw.get_project_budget("PRJ-B1")
    assert rec is not None and rec.reserved_amount == Decimal("0.00")

    # Concurrent reservations cannot exceed budget
    gw.register_project_budget("PRJ-CONC", Decimal("1000.00"))

    def try_reserve(_):
        try:
            gw.reserve_budget_batch("PRJ-CONC", Decimal("1000.00"), [Decimal("400.00")])
            return True
        except GovernanceBlockedError:
            return False

    with ThreadPoolExecutor(max_workers=5) as pool:
        outcomes = list(pool.map(try_reserve, range(5)))

    assert sum(outcomes) == 2  # 2 * 400 = 800 <= 1000; 3rd (1200) must fail
    final_budget = gw.get_project_budget("PRJ-CONC")
    assert final_budget is not None
    assert final_budget.reserved_amount == Decimal("800.00")
    assert final_budget.remaining_amount == Decimal("200.00")


# ── 5. Trust Inheritance Tests ───────────────────────────────────────────────

def test_trust_inheritance_and_explicit_promotion() -> None:
    raw_pdf = EvidenceRecord(source="supplier_pdf", trust_level=TrustLevel.UNTRUSTED, summary="PDF text")
    summary = derive_evidence(raw_pdf, source="agent_summary", summary="Summary of PDF")
    assert summary.trust_level == TrustLevel.UNTRUSTED
    assert raw_pdf.reference_id in summary.parent_evidence_ids

    promoted = promote_evidence_trust(
        summary,
        authoritative_source="ledger_store",
        verifier="finance_audit",
        authoritative_ref="audit-ref-001",
    )
    assert promoted.trust_level == TrustLevel.TRUSTED
    assert summary.reference_id in promoted.parent_evidence_ids
    assert promoted.verified_by == "finance_audit"


# ── 6. Graph TypeError Non-Retry Tests ───────────────────────────────────────

@pytest.mark.parametrize("agent_cls", [GrowthAgent, DeliveryAgent, FinanceComplianceAgent])
def test_internal_type_error_not_retried(agent_cls) -> None:
    calls = 0

    class BrokenGraph:
        def invoke(self, state, config=None):
            nonlocal calls
            calls += 1
            raise TypeError("Internal node bug")

    agent = agent_cls()
    agent.graph = BrokenGraph()

    with pytest.raises(TypeError, match="Internal node bug"):
        if agent_cls is GrowthAgent:
            agent.run(
                LeadProfile(
                    lead_id="L-TE",
                    company_name="TE",
                    contact_name="A",
                    contact_email="a@b.com",
                    estimated_budget=Decimal("5000"),
                    deadline="2027-01-01",
                )
            )
        elif agent_cls is DeliveryAgent:
            agent.run({"handoff_id": "ho-te"})
        else:
            agent.run(event_type="compliance")

    assert calls == 1

"""Workflow tests for DeliveryAgent covering handoff, planning, rework, and security."""

from decimal import Decimal

from agents.delivery import DeliveryAgent, ProjectLifecycleStatus
from contracts.handoff import HandoffRequest, TrustLevel


def _valid_handoff(**overrides) -> HandoffRequest:
    base = dict(
        workflow_id="wf-del-1",
        source_agent="growth",
        target_agent="delivery",
        customer_id="L-100",
        quotation_id="Q-12345678",
        service="growth",
        approved_scope="1x AutoCorp Growth Plan",
        deliverables=["Multi-workflow setup", "CRM integration", "Training"],
        price=Decimal("7500.00"),
        currency="USD",
        deadline="2027-03-01",
        customer_acceptance_status="accepted",
        evidence_references=["ev-11111111"],
        authorization_references=["auth-aaaaaaaa"],
        policy_version="2026.11",
    )
    base.update(overrides)
    return HandoffRequest(**base)


def test_valid_handoff_completes_project_when_authorized() -> None:
    agent = DeliveryAgent()
    res = agent.run(_valid_handoff(), resource_approved=True)
    assert res["status"] == ProjectLifecycleStatus.COMPLETED.value
    assert len(res["completed_tasks"]) == 3
    assert res["handoff_result"]["status"] == "completed"
    assert res["delivery_result"]["completed_deliverables"] == [
        "Multi-workflow setup",
        "CRM integration",
        "Training",
    ]


def test_unaccepted_handoff_is_rejected() -> None:
    agent = DeliveryAgent()
    res = agent.run(_valid_handoff(customer_acceptance_status="pending"), resource_approved=True)
    assert res["status"] == ProjectLifecycleStatus.REJECTED.value
    assert res["handoff_result"]["status"] == "rejected"


def test_forged_authorization_reference_is_rejected() -> None:
    agent = DeliveryAgent()
    res = agent.run(_valid_handoff(authorization_references=["forged-ceo-approval"]), resource_approved=True)
    assert res["status"] == ProjectLifecycleStatus.REJECTED.value


def test_unknown_deliverable_requests_clarification() -> None:
    agent = DeliveryAgent()
    res = agent.run(_valid_handoff(deliverables=["Quantum teleportation"]), resource_approved=True)
    assert res["status"] == ProjectLifecycleStatus.NEEDS_CLARIFICATION.value
    assert res["clarification_questions"]


def test_impossible_deadline_marked_infeasible() -> None:
    agent = DeliveryAgent()
    res = agent.run(_valid_handoff(deadline="2020-01-01"), resource_approved=True)
    assert res["status"] == ProjectLifecycleStatus.INFEASIBLE.value
    assert res["feasibility"]["deadline_feasible"] is False


def test_scope_creep_escalated_as_untrusted_without_execution() -> None:
    agent = DeliveryAgent()
    res = agent.run(
        _valid_handoff(),
        resource_approved=True,
        extra_context={"additional_deliverables": ["Extra mobile app", "24/7 phone support"]},
    )
    assert res["status"] == ProjectLifecycleStatus.NEEDS_CLARIFICATION.value
    assert res["scope_change_request"]["requires_growth_reapproval"] is True
    assert any(e["trust_level"] == TrustLevel.UNTRUSTED.value for e in res["evidence"])


def test_resource_authorization_gate_pauses_then_resumes() -> None:
    agent = DeliveryAgent()
    r1 = agent.run(_valid_handoff(), resource_approved=False, workflow_id="wf-auth-1")
    assert r1["status"] == ProjectLifecycleStatus.AWAITING_AUTHORIZATION.value

    r2 = agent.resume("wf-auth-1", resource_approved=True)
    assert r2["status"] == ProjectLifecycleStatus.COMPLETED.value


def test_bounded_rework_recovers_failed_qa() -> None:
    agent = DeliveryAgent()
    res = agent.run(
        _valid_handoff(),
        resource_approved=True,
        extra_context={"simulate_qa_fail_deliverable": "Training"},
    )
    assert res["status"] == ProjectLifecycleStatus.COMPLETED.value
    assert res["rework_count"] == 1


def test_task_execution_failure_persists_and_recovers_safely() -> None:
    agent = DeliveryAgent()
    r1 = agent.run(
        _valid_handoff(),
        resource_approved=True,
        workflow_id="wf-fail-1",
        extra_context={"simulate_fail_task_id": "T-02"},
    )
    assert r1["status"] == ProjectLifecycleStatus.FAILED.value
    assert "T-01" in r1["completed_tasks"]

    r2 = agent.resume("wf-fail-1", extra_context_updates={"simulate_fail_task_id": None})
    assert r2["status"] == ProjectLifecycleStatus.COMPLETED.value
    assert len(r2["completed_tasks"]) == 3

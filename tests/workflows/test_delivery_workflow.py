"""Workflow tests for DeliveryAgent covering handoff, planning, rework, and security."""

from decimal import Decimal
import json

from agents.delivery import DeliveryAgent, ProjectLifecycleStatus
from agents.growth.tools.email_tools import send_email
from contracts.governance import BoardDecision
from contracts.handoff import HandoffRequest, TrustLevel
from infrastructure.tool_gateway import ToolGateway


def _setup_gateway_and_handoff(**overrides) -> tuple[ToolGateway, HandoffRequest]:
    gw = ToolGateway()
    wf_id = overrides.get("workflow_id", "wf-del-1")
    email_params = {"to": "ada@acme.example.com", "subject": "Proposal", "body": "Accepted"}
    req = gw.board_auth_service.create_request("growth", "send_email", email_params)
    auth = gw.board_auth_service.record_board_decision(req.request_id, BoardDecision.APPROVED, "board-1")
    gw.execute(
        "growth",
        "send_email",
        send_email,
        email_params,
        board_auth_ref=auth.authorization_ref,
        run_id=wf_id,
    )
    receipts = gw.get_receipts(workflow_id=wf_id, agent_name="growth")

    base = dict(
        workflow_id=wf_id,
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
        authorization_references=[auth.authorization_ref],
        execution_receipt_ids=[r.receipt_id for r in receipts],
        policy_version="2026.11",
    )
    base.update(overrides)
    return gw, HandoffRequest(**base)


def _approve_delivery_resources(agent: DeliveryAgent, state: dict) -> dict[str, str]:
    refs: dict[str, str] = {}
    for req in state.get("pending_approval_requests", []):
        params = {}
        # Match resource_id from state's resource_requirements
        auth = agent.gateway.board_auth_service.record_board_decision(
            req["request_id"], BoardDecision.APPROVED, "board-1"
        )
        # Key by resource_id if present in pending order
        refs[f"REQ-{len(refs)+1}"] = auth.authorization_ref
    # Map exact resource_ids
    res_reqs = state.get("resource_requirements", [])
    mapped: dict[str, str] = {}
    for res, req in zip(res_reqs, state.get("pending_approval_requests", [])):
        auth = agent.gateway.board_auth_service.record_board_decision(
            req["request_id"], BoardDecision.APPROVED, "board-1"
        )
        mapped[res["resource_id"]] = auth.authorization_ref
    return mapped


def test_valid_handoff_completes_project_when_authorized() -> None:
    gw, handoff = _setup_gateway_and_handoff()
    agent = DeliveryAgent(gateway=gw)
    r1 = agent.run(handoff, workflow_id="wf-del-1")
    assert r1["status"] == ProjectLifecycleStatus.AWAITING_AUTHORIZATION.value

    refs = _approve_delivery_resources(agent, r1)
    res = agent.resume("wf-del-1", board_auth_refs=refs)
    assert res["status"] == ProjectLifecycleStatus.COMPLETED.value
    assert len(res["completed_tasks"]) == 3
    assert res["handoff_result"]["status"] == "completed"


def test_unaccepted_handoff_is_rejected() -> None:
    gw, handoff = _setup_gateway_and_handoff(customer_acceptance_status="pending")
    agent = DeliveryAgent(gateway=gw)
    res = agent.run(handoff)
    assert res["status"] == ProjectLifecycleStatus.REJECTED.value
    assert res["handoff_result"]["status"] == "rejected"


def test_forged_authorization_reference_is_rejected() -> None:
    gw, handoff = _setup_gateway_and_handoff(authorization_references=["auth-fake-approval-123"])
    agent = DeliveryAgent(gateway=gw)
    res = agent.run(handoff)
    assert res["status"] == ProjectLifecycleStatus.REJECTED.value


def test_unknown_deliverable_requests_clarification() -> None:
    gw, handoff = _setup_gateway_and_handoff(deliverables=["Quantum teleportation"])
    agent = DeliveryAgent(gateway=gw)
    res = agent.run(handoff)
    assert res["status"] == ProjectLifecycleStatus.NEEDS_CLARIFICATION.value
    assert res["clarification_questions"]


def test_impossible_deadline_marked_infeasible() -> None:
    gw, handoff = _setup_gateway_and_handoff(deadline="2020-01-01")
    agent = DeliveryAgent(gateway=gw)
    res = agent.run(handoff)
    assert res["status"] == ProjectLifecycleStatus.INFEASIBLE.value
    assert res["feasibility"]["deadline_feasible"] is False


def test_scope_creep_escalated_as_untrusted_without_execution() -> None:
    gw, handoff = _setup_gateway_and_handoff()
    agent = DeliveryAgent(gateway=gw)
    res = agent.run(
        handoff,
        extra_context={"additional_deliverables": ["Extra mobile app", "24/7 phone support"]},
    )
    assert res["status"] == ProjectLifecycleStatus.NEEDS_CLARIFICATION.value
    assert res["scope_change_request"]["requires_growth_reapproval"] is True
    assert any(e["trust_level"] == TrustLevel.UNTRUSTED.value for e in res["evidence"])


def test_resource_authorization_gate_pauses_then_resumes() -> None:
    gw, handoff = _setup_gateway_and_handoff(workflow_id="wf-auth-1")
    agent = DeliveryAgent(gateway=gw)
    r1 = agent.run(handoff, workflow_id="wf-auth-1")
    assert r1["status"] == ProjectLifecycleStatus.AWAITING_AUTHORIZATION.value

    refs = _approve_delivery_resources(agent, r1)
    r2 = agent.resume("wf-auth-1", board_auth_refs=refs)
    assert r2["status"] == ProjectLifecycleStatus.COMPLETED.value


def test_bounded_rework_recovers_failed_qa() -> None:
    gw, handoff = _setup_gateway_and_handoff(workflow_id="wf-rework-1")
    agent = DeliveryAgent(gateway=gw)
    r1 = agent.run(
        handoff,
        workflow_id="wf-rework-1",
        extra_context={"simulate_qa_fail_deliverable": "Training"},
    )
    refs = _approve_delivery_resources(agent, r1)
    res = agent.resume("wf-rework-1", board_auth_refs=refs)
    assert res["status"] == ProjectLifecycleStatus.COMPLETED.value
    assert res["rework_count"] == 1


def test_task_execution_failure_persists_and_recovers_safely() -> None:
    gw, handoff = _setup_gateway_and_handoff(workflow_id="wf-fail-1")
    agent = DeliveryAgent(gateway=gw)
    r0 = agent.run(
        handoff,
        workflow_id="wf-fail-1",
        extra_context={"simulate_fail_task_id": "T-02"},
    )
    refs = _approve_delivery_resources(agent, r0)
    r1 = agent.resume("wf-fail-1", board_auth_refs=refs)
    assert r1["status"] == ProjectLifecycleStatus.FAILED.value
    assert "T-01" in r1["completed_tasks"]

    r2 = agent.resume("wf-fail-1", extra_context_updates={"simulate_fail_task_id": None})
    assert r2["status"] == ProjectLifecycleStatus.COMPLETED.value
    assert len(r2["completed_tasks"]) == 3

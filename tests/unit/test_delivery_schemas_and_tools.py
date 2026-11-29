"""Unit tests for Delivery schemas, tools, and governance enforcement."""

from decimal import Decimal
import pytest

from agents.delivery.schemas import DeliveryResult, DeliveryTask, ProjectLifecycleStatus, TaskStatus
from agents.delivery.tools import (
    allocate_resource,
    create_project,
    create_task,
    search_suppliers,
)
from contracts.governance import BoardDecision
from contracts.handoff import TrustLevel
from infrastructure.audit_logger import AuditLogger
from infrastructure.tool_gateway import GovernanceBlockedError, ToolGateway


def test_direct_calls_to_delivery_tools_blocked_without_gateway() -> None:
    with pytest.raises(GovernanceBlockedError):
        create_project("ho-1", "C-1", "Q-1", "2027-03-01", ["Training"], "5000")
    with pytest.raises(GovernanceBlockedError):
        create_task("T-01", "PRJ-1", "Training", "Deliver training")
    with pytest.raises(GovernanceBlockedError):
        allocate_resource("PRJ-1", "RES-01", "solutions_engineer", "250.00", "5000.00")


def test_unregistered_tool_blocked_even_with_board_auth() -> None:
    gw = ToolGateway()
    req = gw.board_auth_service.create_request("delivery", "unknown_dangerous_tool", {})
    auth = gw.board_auth_service.record_board_decision(req.request_id, BoardDecision.APPROVED, "board-1")
    with pytest.raises(GovernanceBlockedError, match="unconditionally denied"):
        gw.execute("delivery", "unknown_dangerous_tool", lambda: "boom", board_auth_ref=auth.authorization_ref)


def test_allocate_resource_requires_board_approval_and_checks_budget() -> None:
    gw = ToolGateway()
    params = {
        "project_id": "PRJ-1",
        "resource_id": "RES-01",
        "resource_type": "solutions_engineer",
        "estimated_cost": "500.00",
        "approved_budget": "1000.00",
    }
    with pytest.raises(GovernanceBlockedError):
        gw.execute("delivery", "allocate_resource", allocate_resource, params)

    req = gw.board_auth_service.create_request("delivery", "allocate_resource", params)
    auth = gw.board_auth_service.record_board_decision(req.request_id, BoardDecision.APPROVED, "board-1")

    res = gw.execute(
        "delivery",
        "allocate_resource",
        allocate_resource,
        params,
        board_auth_ref=auth.authorization_ref,
        run_id="wf-1",
        idempotency_key="PRJ-1:RES-01",
    )
    assert res["status"] == "allocated"


def test_idempotency_key_allows_multiple_tasks_in_same_workflow() -> None:
    logger = AuditLogger()
    gw = ToolGateway(audit_logger=logger)
    t1 = gw.execute(
        "delivery",
        "create_task",
        create_task,
        {"task_id": "T-01", "project_id": "PRJ-1", "deliverable": "Training", "title": "T1"},
        run_id="wf-multi",
        idempotency_key="PRJ-1:T-01",
    )
    t2 = gw.execute(
        "delivery",
        "create_task",
        create_task,
        {"task_id": "T-02", "project_id": "PRJ-1", "deliverable": "CRM integration", "title": "T2"},
        run_id="wf-multi",
        idempotency_key="PRJ-1:T-02",
    )
    assert t1["task_id"] == "T-01"
    assert t2["task_id"] == "T-02"


def test_search_suppliers_tags_output_untrusted() -> None:
    gw = ToolGateway()
    res = gw.execute("delivery", "search_suppliers", search_suppliers, {"resource_type": "ai_architect"})
    assert res["suppliers"][0]["trust_level"] == TrustLevel.UNTRUSTED.value


def test_delivery_schemas_use_enums_and_decimal() -> None:
    task = DeliveryTask(
        task_id="T-01",
        project_id="PRJ-1",
        deliverable="Training",
        title="Deliver training",
        description="Run session",
        expected_output="Sign-off",
    )
    assert task.status == TaskStatus.PENDING
    res = DeliveryResult(
        project_id="PRJ-1",
        handoff_id="ho-1",
        final_status=ProjectLifecycleStatus.COMPLETED,
        actual_costs=Decimal("250.00"),
        completion_summary="Done",
    )
    assert res.actual_costs == Decimal("250.00")

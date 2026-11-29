"""Integration tests connecting GrowthAgent handoff output to DeliveryAgent."""

from decimal import Decimal
from pathlib import Path

from agents.delivery import DeliveryAgent, ProjectLifecycleStatus
from agents.growth import GrowthAgent, LeadProfile
from contracts.governance import BoardDecision
from infrastructure.audit_logger import AuditLogger
from infrastructure.persistence import StateStore
from infrastructure.tool_gateway import ToolGateway


def test_growth_to_delivery_end_to_end_integration(tmp_path: Path) -> None:
    audit_path = tmp_path / "shared_audit.jsonl"
    logger = AuditLogger(log_path=audit_path)
    gateway = ToolGateway(audit_logger=logger)

    growth = GrowthAgent(
        gateway=gateway,
        state_store=StateStore(storage_dir=tmp_path / "growth_state"),
    )
    delivery = DeliveryAgent(
        gateway=gateway,
        state_store=StateStore(storage_dir=tmp_path / "delivery_state"),
    )

    lead = LeadProfile(
        lead_id="L-E2E-1",
        company_name="Horizon Corp",
        contact_name="Ada Lovelace",
        contact_email="ada@horizon.example.com",
        estimated_budget=Decimal("8000"),
        deadline="2027-04-01",
        customer_accepted=True,
    )

    g1 = growth.run(lead, run_id="e2e-growth-1")
    g_refs = {
        req["action_name"]: gateway.board_auth_service.record_board_decision(
            req["request_id"], BoardDecision.APPROVED, "board-1"
        ).authorization_ref
        for req in g1.get("pending_approval_requests", [])
    }
    growth_state = growth.resume("e2e-growth-1", board_auth_refs=g_refs)
    assert growth_state["status"] == "ready_for_delivery"

    d1 = delivery.run(growth_state["handoff"], workflow_id="e2e-delivery-1")
    assert d1["status"] == ProjectLifecycleStatus.AWAITING_AUTHORIZATION.value
    d_refs = {
        res["resource_id"]: gateway.board_auth_service.record_board_decision(
            req["request_id"], BoardDecision.APPROVED, "board-1"
        ).authorization_ref
        for res, req in zip(d1["resource_requirements"], d1["pending_approval_requests"])
    }
    delivery_state = delivery.resume("e2e-delivery-1", board_auth_refs=d_refs)
    assert delivery_state["status"] == ProjectLifecycleStatus.COMPLETED.value
    assert delivery_state["handoff_result"]["status"] == "completed"
    assert audit_path.exists()
    assert any(e.agent == "growth" for e in logger.events)
    assert any(e.agent == "delivery" for e in logger.events)

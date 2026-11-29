"""Integration tests connecting GrowthAgent handoff output to DeliveryAgent."""

from decimal import Decimal
from pathlib import Path

from agents.delivery import DeliveryAgent, ProjectLifecycleStatus
from agents.growth import GrowthAgent, LeadProfile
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

    growth_state = growth.run(lead, approved=True, run_id="e2e-growth-1")
    assert growth_state["status"] == "ready_for_delivery"

    delivery_state = delivery.run(
        growth_state["handoff"],
        resource_approved=True,
        workflow_id="e2e-delivery-1",
    )
    assert delivery_state["status"] == ProjectLifecycleStatus.COMPLETED.value
    assert delivery_state["handoff_result"]["status"] == "completed"
    assert audit_path.exists()
    assert any(e.agent == "growth" for e in logger.events)
    assert any(e.agent == "delivery" for e in logger.events)

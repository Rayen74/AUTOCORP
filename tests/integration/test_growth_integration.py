"""Integration tests for GrowthAgent persistence, resume safety, and audit logging."""

from decimal import Decimal
from pathlib import Path

from agents.growth import GrowthAgent, LeadProfile
from contracts.governance import BoardDecision
from infrastructure.audit_logger import AuditLogger
from infrastructure.persistence import StateStore
from infrastructure.tool_gateway import ToolGateway


def _approve_pending(agent: GrowthAgent, state: dict) -> dict[str, str]:
    refs: dict[str, str] = {}
    for req in state.get("pending_approval_requests", []):
        auth = agent.gateway.board_auth_service.record_board_decision(
            req["request_id"], BoardDecision.APPROVED, "board-1"
        )
        refs[req["action_name"]] = auth.authorization_ref
    return refs


def test_growth_agent_persists_state_and_audit_log(tmp_path: Path) -> None:
    audit_path = tmp_path / "audit.jsonl"
    state_dir = tmp_path / "state"

    logger = AuditLogger(log_path=audit_path)
    gateway = ToolGateway(audit_logger=logger)
    store = StateStore(storage_dir=state_dir)
    agent = GrowthAgent(gateway=gateway, state_store=store)

    lead = LeadProfile(
        lead_id="L-200",
        company_name="GlobalTech",
        contact_name="Grace Hopper",
        contact_email="grace@globaltech.example.com",
        estimated_budget=Decimal("20000"),
        deadline="2027-01-10",
        customer_accepted=True,
    )

    r1 = agent.run(lead, run_id="run-int-1")
    refs = _approve_pending(agent, r1)
    result = agent.resume("run-int-1", board_auth_refs=refs)
    assert result["status"] == "ready_for_delivery"
    assert audit_path.exists()

    loaded = store.load("run-int-1")
    assert loaded is not None
    assert loaded["crm_record"]["lead_id"] == "L-200"
    assert len(logger.events) >= 4


def test_growth_agent_resume_after_clarification_is_idempotent(tmp_path: Path) -> None:
    logger = AuditLogger(log_path=tmp_path / "audit.jsonl")
    gateway = ToolGateway(audit_logger=logger)
    store = StateStore(storage_dir=tmp_path / "state")
    agent = GrowthAgent(gateway=gateway, state_store=store)

    lead = LeadProfile(
        lead_id="L-201",
        company_name="ResumeCo",
        contact_name="Alan Turing",
        contact_email="alan@resume.example.com",
        estimated_budget=Decimal("7500"),
        deadline=None,
    )

    r1 = agent.run(lead, run_id="run-res-1")
    assert r1["status"] == "needs_clarification"

    r2 = agent.resume("run-res-1", lead_updates={"deadline": "2027-02-01"}, customer_accepted=True)
    assert r2["status"] == "awaiting_approval"
    refs = _approve_pending(agent, r2)

    r3 = agent.resume("run-res-1", board_auth_refs=refs, customer_accepted=True)
    assert r3["status"] == "ready_for_delivery"

    # Re-running/resuming again must not re-send non-idempotent email
    r4 = agent.resume("run-res-1", customer_accepted=True)
    assert r4["status"] == "ready_for_delivery"
    sent_count = sum(1 for e in logger.events if e.action == "send_email" and e.status == "executed")
    assert sent_count == 1

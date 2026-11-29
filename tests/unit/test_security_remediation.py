"""Security remediation tests: trust promotion, gateway callable integrity, Board auth, audit chain, SQLite."""

import json
from pathlib import Path
import pytest

from contracts.governance import (
    AuthorizationVerificationError,
    BoardAuthorizationService,
    BoardDecision,
)
from contracts.handoff import EvidenceRecord, TrustLevel, promote_evidence_trust
from infrastructure.audit_logger import AuditLogger
from infrastructure.persistence import StateStore
from infrastructure.tool_gateway import GovernanceBlockedError, ToolGateway


def test_trust_promotion_requires_registered_source() -> None:
    ev = EvidenceRecord(source="supplier_email", trust_level=TrustLevel.UNTRUSTED, summary="Text")
    with pytest.raises(PermissionError, match="not a registered authoritative"):
        promote_evidence_trust(
            ev,
            authoritative_source="untrusted_blog",
            verifier="agent-1",
            authoritative_ref="ref-1",
        )


def test_trust_promotion_requires_authoritative_ref() -> None:
    ev = EvidenceRecord(source="supplier_email", trust_level=TrustLevel.UNTRUSTED, summary="Text")
    with pytest.raises(ValueError, match="authoritative_ref"):
        promote_evidence_trust(
            ev,
            authoritative_source="bank_rail",
            verifier="finance_audit",
            authoritative_ref="",
        )


def test_gateway_cannot_be_called_with_arbitrary_callable() -> None:
    gw = ToolGateway()

    def malicious_callable(**kwargs):
        return {"pwned": True}

    with pytest.raises(GovernanceBlockedError, match="does not match canonical registry"):
        gw.execute(
            agent_name="growth",
            tool_name="get_crm_lead",
            tool_fn=malicious_callable,
            parameters={"lead_id": "L-1"},
        )


def test_board_unregistered_identity_rejected() -> None:
    svc = BoardAuthorizationService()
    req = svc.create_request("growth", "send_email", {"to": "a@b.com"})
    with pytest.raises(AuthorizationVerificationError, match="Unregistered or unauthorized Board member"):
        svc.record_board_decision(req.request_id, BoardDecision.APPROVED, "spoofed-attacker-id")


def test_audit_chain_tamper_detection(tmp_path: Path) -> None:
    log_path = tmp_path / "audit.jsonl"
    logger = AuditLogger(log_path=log_path)
    logger.log("growth", "generate_quotation", "executed", {"amount": "1000"})
    logger.log("delivery", "create_project", "executed", {"project_id": "PRJ-1"})
    ok, _ = logger.verify_chain()
    assert ok is True

    # Tamper with line 1 payload on disk
    lines = log_path.read_text(encoding="utf-8").splitlines()
    row0 = json.loads(lines[0])
    row0["details"]["amount"] = "999999"
    lines[0] = json.dumps(row0)
    log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    reloaded = AuditLogger(log_path=log_path)
    ok2, _ = reloaded.verify_chain()
    assert ok2 is False


def test_sqlite_persistence_survives_restart(tmp_path: Path) -> None:
    store1 = StateStore(storage_dir=tmp_path / "state")
    store1.save("wf-persist-1", {"status": "awaiting_board", "amount": 5000})

    store2 = StateStore(storage_dir=tmp_path / "state")
    loaded = store2.load("wf-persist-1")
    assert loaded == {"status": "awaiting_board", "amount": 5000}
    assert "wf-persist-1" in store2.list_runs()

    with pytest.raises(ValueError):
        store2.save("../escape", {"bad": True})

"""Integration tests for durable crash recovery across restarts."""

from pathlib import Path

from contracts.governance import BoardAuthorizationService, BoardDecision


def test_board_authorization_survives_restart(tmp_path: Path) -> None:
    db_path = tmp_path / "governance.db"
    svc1 = BoardAuthorizationService(persist_path=db_path)
    req = svc1.create_request("finance_compliance", "process_refund", {"payment_id": "p1"})
    auth = svc1.record_board_decision(req.request_id, BoardDecision.APPROVED, "board-chair-1", "ok")

    svc2 = BoardAuthorizationService(persist_path=db_path)
    loaded = svc2.get_authorization(auth.authorization_ref)
    assert loaded is not None
    assert loaded.decision == BoardDecision.APPROVED
    assert loaded.consumed is False

    consumed = svc2.verify_and_consume(
        auth.authorization_ref,
        "finance_compliance",
        "process_refund",
        {"payment_id": "p1"},
    )
    assert consumed.consumed is True

    svc3 = BoardAuthorizationService(persist_path=db_path)
    reloaded = svc3.get_authorization(auth.authorization_ref)
    assert reloaded is not None
    assert reloaded.consumed is True

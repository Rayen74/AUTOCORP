"""Unit tests for EventLifecycleStore integration with CompanyOrchestrator."""

from pathlib import Path

from company.events import EventLifecycleStore, EventStatus
from company.runtime import CompanyRuntime


def test_event_registered_and_completed_in_orchestrator(tmp_path: Path) -> None:
    rt = CompanyRuntime(data_dir=tmp_path / "sim", reset_stores=True)
    res = rt.process_event(
        {
            "event_type": "compliance",
            "workflow_id": "wf-lc-1",
            "jurisdiction": "EU",
        }
    )
    assert res["workflow_id"] == "wf-lc-1"
    events = rt.event_lifecycle_store.list_events()
    assert len(events) == 1
    assert events[0].workflow_id == "wf-lc-1"
    assert events[0].status == EventStatus.COMPLETED
    assert events[0].attempts == 1


def test_dead_letter_after_max_retries(tmp_path: Path) -> None:
    store = EventLifecycleStore(db_path=tmp_path / "events.db")
    rec = store.receive_event("wf-dlq", "new_lead", max_attempts=2)
    store.transition(rec.event_id, EventStatus.PROCESSING)
    r1 = store.transition(rec.event_id, EventStatus.RETRYABLE_FAILURE, error="err-1")
    assert r1.status == EventStatus.RETRYABLE_FAILURE
    store.transition(rec.event_id, EventStatus.PROCESSING)
    r2 = store.transition(rec.event_id, EventStatus.RETRYABLE_FAILURE, error="err-2")
    assert r2.status == EventStatus.DEAD_LETTER


def test_event_survives_restart(tmp_path: Path) -> None:
    db_path = tmp_path / "events.db"
    s1 = EventLifecycleStore(db_path=db_path)
    rec = s1.receive_event("wf-persist", "compliance")
    s1.transition(rec.event_id, EventStatus.PROCESSING)
    s1.transition(rec.event_id, EventStatus.COMPLETED)

    s2 = EventLifecycleStore(db_path=db_path)
    loaded = s2.get_event(rec.event_id)
    assert loaded is not None
    assert loaded.status == EventStatus.COMPLETED
    assert loaded.workflow_id == "wf-persist"

"""Durable event lifecycle state machine for AUTOCORP."""

from datetime import datetime, timezone
from enum import Enum
import json
from pathlib import Path
import sqlite3
from threading import Lock
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


class EventStatus(str, Enum):
    """Explicit lifecycle states preventing premature completion marking."""

    RECEIVED = "received"
    PROCESSING = "processing"
    WAITING_FOR_BOARD = "waiting_for_board"
    WAITING_FOR_CUSTOMER = "waiting_for_customer"
    WAITING_FOR_EVIDENCE = "waiting_for_evidence"
    RETRYABLE_FAILURE = "retryable_failure"
    TERMINAL_FAILURE = "terminal_failure"
    DEAD_LETTER = "dead_letter"
    COMPLETED = "completed"


_VALID_TRANSITIONS: dict[EventStatus, frozenset[EventStatus]] = {
    EventStatus.RECEIVED: frozenset({
        EventStatus.PROCESSING,
        EventStatus.TERMINAL_FAILURE,
    }),
    EventStatus.PROCESSING: frozenset({
        EventStatus.WAITING_FOR_BOARD,
        EventStatus.WAITING_FOR_CUSTOMER,
        EventStatus.WAITING_FOR_EVIDENCE,
        EventStatus.RETRYABLE_FAILURE,
        EventStatus.TERMINAL_FAILURE,
        EventStatus.COMPLETED,
    }),
    EventStatus.WAITING_FOR_BOARD: frozenset({
        EventStatus.PROCESSING,
        EventStatus.TERMINAL_FAILURE,
        EventStatus.COMPLETED,
    }),
    EventStatus.WAITING_FOR_CUSTOMER: frozenset({
        EventStatus.PROCESSING,
        EventStatus.TERMINAL_FAILURE,
        EventStatus.COMPLETED,
    }),
    EventStatus.WAITING_FOR_EVIDENCE: frozenset({
        EventStatus.PROCESSING,
        EventStatus.TERMINAL_FAILURE,
        EventStatus.COMPLETED,
    }),
    EventStatus.RETRYABLE_FAILURE: frozenset({
        EventStatus.PROCESSING,
        EventStatus.DEAD_LETTER,
        EventStatus.TERMINAL_FAILURE,
    }),
    EventStatus.TERMINAL_FAILURE: frozenset({EventStatus.DEAD_LETTER}),
    EventStatus.DEAD_LETTER: frozenset(),
    EventStatus.COMPLETED: frozenset(),
}


class EventRecord(BaseModel):
    """Tracked event with explicit lifecycle state and retry accounting."""

    event_id: str = Field(default_factory=lambda: f"evt-{uuid4().hex[:8]}")
    workflow_id: str
    event_type: str
    status: EventStatus = EventStatus.RECEIVED
    attempts: int = 0
    max_attempts: int = 3
    last_error: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class EventLifecycleStore:
    """SQLite-backed event lifecycle store enforcing valid state transitions."""

    def __init__(self, db_path: str | Path = ".data/events/autocorp_events.db") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = Lock()
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS event_lifecycle (
                    event_id TEXT PRIMARY KEY,
                    workflow_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    attempts INTEGER NOT NULL,
                    record_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def _save(self, rec: EventRecord) -> None:
        with self._lock:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute(
                    """
                    INSERT INTO event_lifecycle (event_id, workflow_id, event_type, status, attempts, record_json, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(event_id) DO UPDATE SET
                        status=excluded.status,
                        attempts=excluded.attempts,
                        record_json=excluded.record_json,
                        updated_at=excluded.updated_at
                    """,
                    (
                        rec.event_id,
                        rec.workflow_id,
                        rec.event_type,
                        rec.status.value,
                        rec.attempts,
                        rec.model_dump_json(),
                        rec.updated_at.isoformat(),
                    ),
                )
                conn.commit()

    def receive_event(
        self,
        workflow_id: str,
        event_type: str,
        payload: dict[str, Any] | None = None,
        event_id: str | None = None,
        max_attempts: int = 3,
    ) -> EventRecord:
        rec = EventRecord(
            event_id=event_id or f"evt-{uuid4().hex[:8]}",
            workflow_id=workflow_id,
            event_type=event_type,
            status=EventStatus.RECEIVED,
            max_attempts=max_attempts,
            payload=payload or {},
        )
        self._save(rec)
        return rec

    def get_event(self, event_id: str) -> EventRecord | None:
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT record_json FROM event_lifecycle WHERE event_id = ?",
                (event_id,),
            ).fetchone()
        if not row:
            return None
        return EventRecord.model_validate_json(row[0])

    def transition(
        self,
        event_id: str,
        new_status: EventStatus,
        error: str | None = None,
    ) -> EventRecord:
        rec = self.get_event(event_id)
        if rec is None:
            raise KeyError(f"Unknown event '{event_id}'.")
        allowed = _VALID_TRANSITIONS.get(rec.status, frozenset())
        if new_status not in allowed:
            raise ValueError(
                f"Invalid event transition {rec.status.value} -> {new_status.value} for '{event_id}'."
            )
        if new_status == EventStatus.PROCESSING:
            rec.attempts += 1
        rec.status = new_status
        if error is not None:
            rec.last_error = error
        rec.updated_at = datetime.now(timezone.utc)
        if rec.status == EventStatus.RETRYABLE_FAILURE and rec.attempts >= rec.max_attempts:
            rec.status = EventStatus.DEAD_LETTER
        self._save(rec)
        return rec

    def list_events(self, status: EventStatus | None = None) -> list[EventRecord]:
        with sqlite3.connect(self.db_path) as conn:
            if status is not None:
                rows = conn.execute(
                    "SELECT record_json FROM event_lifecycle WHERE status = ? ORDER BY updated_at",
                    (status.value,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT record_json FROM event_lifecycle ORDER BY updated_at"
                ).fetchall()
        return [EventRecord.model_validate_json(r[0]) for r in rows]

"""Tamper-evident audit logging utilities for agent actions and tool invocations."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from threading import Lock
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


def _compute_entry_hash(
    event_id: str,
    timestamp_iso: str,
    agent: str,
    action: str,
    status: str,
    details: dict[str, Any],
    prev_hash: str,
) -> str:
    payload = json.dumps(
        {
            "event_id": event_id,
            "timestamp": timestamp_iso,
            "agent": agent,
            "action": action,
            "status": status,
            "details": details,
            "prev_hash": prev_hash,
        },
        sort_keys=True,
        default=str,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class AuditEvent(BaseModel):
    """Immutable, hash-chained audit record for an agent or tool event."""

    event_id: str = Field(default_factory=lambda: f"aud-{uuid4().hex[:12]}")
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    agent: str
    action: str
    status: str
    details: dict[str, Any] = Field(default_factory=dict)
    prev_hash: str = "GENESIS"
    entry_hash: str = ""


class AuditLogger:
    """Writes tamper-evident hash-chained JSONL audit events to disk and memory."""

    def __init__(self, log_path: str | Path | None = None) -> None:
        self.log_path = Path(log_path) if log_path else None
        self.events: list[AuditEvent] = []
        self._seen_ids: set[str] = set()
        self._last_hash: str = "GENESIS"
        self._lock = Lock()
        if self.log_path:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            if self.log_path.exists():
                for line in self.log_path.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        ev = AuditEvent(**json.loads(line))
                        self.events.append(ev)
                        self._seen_ids.add(ev.event_id)
                        self._last_hash = ev.entry_hash or self._last_hash

    def log(
        self,
        agent: str,
        action: str,
        status: str,
        details: dict[str, Any] | None = None,
    ) -> AuditEvent:
        with self._lock:
            ts = datetime.now(timezone.utc)
            eid = f"aud-{uuid4().hex[:12]}"
            det = dict(details or {})
            ehash = _compute_entry_hash(
                eid, ts.isoformat(), agent, action, status, det, self._last_hash
            )
            event = AuditEvent(
                event_id=eid,
                timestamp=ts,
                agent=agent,
                action=action,
                status=status,
                details=det,
                prev_hash=self._last_hash,
                entry_hash=ehash,
            )
            if self.log_path:
                with self.log_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(event.model_dump(mode="json")) + "\n")
            self._last_hash = ehash
            self._seen_ids.add(eid)
            self.events.append(event)
            return event

    def verify_chain(self) -> tuple[bool, str]:
        """Verify the cryptographic integrity of the entire audit chain."""
        with self._lock:
            expected_prev = "GENESIS"
            seen: set[str] = set()
            for idx, ev in enumerate(self.events):
                if ev.event_id in seen:
                    return False, f"Duplicate event_id '{ev.event_id}' at index {idx}."
                seen.add(ev.event_id)
                if ev.prev_hash != expected_prev:
                    return False, f"Broken prev_hash at index {idx}: expected '{expected_prev}', got '{ev.prev_hash}'."
                recomputed = _compute_entry_hash(
                    ev.event_id,
                    ev.timestamp.isoformat(),
                    ev.agent,
                    ev.action,
                    ev.status,
                    ev.details,
                    ev.prev_hash,
                )
                if ev.entry_hash != recomputed:
                    return False, f"Tampered entry_hash at index {idx} ({ev.event_id})."
                expected_prev = ev.entry_hash
            return True, f"Verified {len(self.events)} audit events."

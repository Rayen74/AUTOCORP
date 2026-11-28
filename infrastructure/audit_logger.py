"""Audit logging utilities for agent actions and tool invocations."""

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class AuditEvent(BaseModel):
    """Immutable audit record for an agent or tool event."""

    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    agent: str
    action: str
    status: str
    details: dict[str, Any] = Field(default_factory=dict)


class AuditLogger:
    """Writes structured JSONL audit events to disk or memory."""

    def __init__(self, log_path: str | Path | None = None) -> None:
        self.log_path = Path(log_path) if log_path else None
        self.events: list[AuditEvent] = []
        if self.log_path:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)

    def log(
        self,
        agent: str,
        action: str,
        status: str,
        details: dict[str, Any] | None = None,
    ) -> AuditEvent:
        event = AuditEvent(
            agent=agent,
            action=action,
            status=status,
            details=details or {},
        )
        self.events.append(event)
        if self.log_path:
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(event.model_dump(mode="json")) + "\n")
        return event

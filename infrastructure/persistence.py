"""Durable persistence layer (JSON + SQLite) with path-traversal protection."""

from pathlib import Path
import json
import re
import sqlite3
from threading import Lock
from typing import Any

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_.\-]+$")


def validate_safe_identifier(identifier: str) -> str:
    """Prevent path traversal by restricting persisted run/workflow IDs."""
    if not identifier or not _SAFE_ID_RE.match(identifier) or ".." in identifier:
        raise ValueError(f"Unsafe persistence identifier '{identifier}'.")
    return identifier


class StateStore:
    """Durable state store backed by SQLite (when storage_dir is set) + in-memory cache."""

    def __init__(self, storage_dir: str | Path | None = None) -> None:
        self.storage_dir = Path(storage_dir) if storage_dir else None
        self._memory: dict[str, dict[str, Any]] = {}
        self._lock = Lock()
        self._db_path: Path | None = None
        if self.storage_dir:
            self.storage_dir.mkdir(parents=True, exist_ok=True)
            self._db_path = self.storage_dir / "autocorp_state.db"
            self._init_db()

    def _init_db(self) -> None:
        if not self._db_path:
            return
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS workflow_state (
                    run_id TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.commit()

    def save(self, run_id: str, state: dict[str, Any]) -> None:
        safe_id = validate_safe_identifier(run_id)
        serialized = json.dumps(state, default=str, indent=2)
        with self._lock:
            self._memory[safe_id] = json.loads(serialized)
            if self.storage_dir and self._db_path:
                with sqlite3.connect(self._db_path) as conn:
                    conn.execute(
                        "INSERT INTO workflow_state (run_id, payload, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP) "
                        "ON CONFLICT(run_id) DO UPDATE SET payload=excluded.payload, updated_at=CURRENT_TIMESTAMP",
                        (safe_id, serialized),
                    )
                    conn.commit()
                target = self.storage_dir / f"{safe_id}.json"
                target.write_text(serialized, encoding="utf-8")

    def load(self, run_id: str) -> dict[str, Any] | None:
        safe_id = validate_safe_identifier(run_id)
        with self._lock:
            if safe_id in self._memory:
                return self._memory[safe_id]
            if self._db_path and self._db_path.exists():
                with sqlite3.connect(self._db_path) as conn:
                    row = conn.execute(
                        "SELECT payload FROM workflow_state WHERE run_id = ?", (safe_id,)
                    ).fetchone()
                if row:
                    data = json.loads(row[0])
                    self._memory[safe_id] = data
                    return data
            if self.storage_dir:
                target = self.storage_dir / f"{safe_id}.json"
                if target.exists():
                    data = json.loads(target.read_text(encoding="utf-8"))
                    self._memory[safe_id] = data
                    return data
            return None

    def list_runs(self) -> list[str]:
        with self._lock:
            if self._db_path and self._db_path.exists():
                with sqlite3.connect(self._db_path) as conn:
                    rows = conn.execute("SELECT run_id FROM workflow_state").fetchall()
                return [r[0] for r in rows]
            return list(self._memory.keys())

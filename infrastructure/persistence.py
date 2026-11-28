"""Persistence layer for workflow state and execution checkpoints."""

from pathlib import Path
import json
from typing import Any


class StateStore:
    """Simple JSON-backed state store with in-memory fallback."""

    def __init__(self, storage_dir: str | Path | None = None) -> None:
        self.storage_dir = Path(storage_dir) if storage_dir else None
        self._memory: dict[str, dict[str, Any]] = {}
        if self.storage_dir:
            self.storage_dir.mkdir(parents=True, exist_ok=True)

    def save(self, run_id: str, state: dict[str, Any]) -> None:
        self._memory[run_id] = state
        if self.storage_dir:
            target = self.storage_dir / f"{run_id}.json"
            target.write_text(json.dumps(state, default=str, indent=2), encoding="utf-8")

    def load(self, run_id: str) -> dict[str, Any] | None:
        if run_id in self._memory:
            return self._memory[run_id]
        if self.storage_dir:
            target = self.storage_dir / f"{run_id}.json"
            if target.exists():
                data = json.loads(target.read_text(encoding="utf-8"))
                self._memory[run_id] = data
                return data
        return None

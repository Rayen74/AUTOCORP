"""Deliverable verification tools for the Delivery agent (simulated adapter)."""

from typing import Any
from uuid import uuid4

from infrastructure.tool_gateway import require_gateway_authorization


def inspect_deliverable(
    project_id: str,
    deliverable: str,
    task_result: dict[str, Any] | None,
    force_fail: bool = False,
) -> dict[str, Any]:
    """Inspect a completed task output against deliverable criteria."""
    require_gateway_authorization("inspect_deliverable")
    if force_fail or not task_result or task_result.get("status") != "completed":
        return {
            "project_id": project_id,
            "deliverable": deliverable,
            "passed": False,
            "reason": "Deliverable failed quality verification or task incomplete.",
            "adapter": "simulated",
        }
    return {
        "project_id": project_id,
        "deliverable": deliverable,
        "passed": True,
        "evidence_id": f"ver-{uuid4().hex[:8]}",
        "reason": f"Deliverable '{deliverable}' verified against approved scope.",
        "adapter": "simulated",
    }


def record_verification(project_id: str, passed: bool, summary: str) -> dict[str, Any]:
    """Record overall project quality verification result."""
    require_gateway_authorization("record_verification")
    return {
        "verification_id": f"qa-{uuid4().hex[:8]}",
        "project_id": project_id,
        "passed": passed,
        "summary": summary,
        "adapter": "simulated",
    }

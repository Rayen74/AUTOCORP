"""Task management and execution tools for the Delivery agent (simulated adapter)."""

from typing import Any

from infrastructure.tool_gateway import require_gateway_authorization

_TASK_STORE: dict[str, dict[str, Any]] = {}


def create_task(
    task_id: str,
    project_id: str,
    deliverable: str,
    title: str,
    dependencies: list[str] | None = None,
) -> dict[str, Any]:
    """Register a delivery task (requires ToolGateway authorization)."""
    require_gateway_authorization("create_task")
    key = f"{project_id}:{task_id}"
    record = {
        "task_id": task_id,
        "project_id": project_id,
        "deliverable": deliverable,
        "title": title,
        "dependencies": list(dependencies or []),
        "status": "pending",
        "adapter": "simulated",
    }
    _TASK_STORE[key] = record
    return record


def execute_task(
    task_id: str,
    project_id: str,
    deliverable: str,
    simulate_failure: bool = False,
) -> dict[str, Any]:
    """Execute a delivery task (requires ToolGateway authorization)."""
    require_gateway_authorization("execute_task")
    if simulate_failure:
        raise RuntimeError(f"Simulated execution failure for task '{task_id}'")
    key = f"{project_id}:{task_id}"
    if key in _TASK_STORE:
        _TASK_STORE[key]["status"] = "completed"
    return {
        "task_id": task_id,
        "project_id": project_id,
        "deliverable": deliverable,
        "status": "completed",
        "output": f"Delivered '{deliverable}' successfully.",
        "adapter": "simulated",
    }


def update_task_status(project_id: str, task_id: str, status: str) -> dict[str, Any]:
    """Update a task's status (requires ToolGateway authorization)."""
    require_gateway_authorization("update_task_status")
    key = f"{project_id}:{task_id}"
    if key not in _TASK_STORE:
        raise KeyError(f"Task '{key}' not found")
    _TASK_STORE[key]["status"] = status
    return _TASK_STORE[key]

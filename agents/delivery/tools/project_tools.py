"""Project lifecycle tools for the Delivery agent (simulated adapter)."""

from typing import Any
from uuid import uuid4

from infrastructure.tool_gateway import require_gateway_authorization

_PROJECT_STORE: dict[str, dict[str, Any]] = {}


def create_project(
    handoff_id: str,
    customer_id: str,
    quotation_id: str,
    deadline: str,
    deliverables: list[str],
    approved_budget: str,
    currency: str = "USD",
) -> dict[str, Any]:
    """Create a delivery project record (requires ToolGateway authorization)."""
    require_gateway_authorization("create_project")
    project_id = f"PRJ-{uuid4().hex[:8].upper()}"
    record = {
        "project_id": project_id,
        "handoff_id": handoff_id,
        "customer_id": customer_id,
        "quotation_id": quotation_id,
        "deadline": deadline,
        "deliverables": list(deliverables),
        "approved_budget": approved_budget,
        "currency": currency,
        "status": "READY",
        "adapter": "simulated",
    }
    _PROJECT_STORE[project_id] = record
    return record


def get_project(project_id: str) -> dict[str, Any] | None:
    """Retrieve a project record (requires ToolGateway authorization)."""
    require_gateway_authorization("get_project")
    return _PROJECT_STORE.get(project_id)


def update_project_status(project_id: str, status: str) -> dict[str, Any]:
    """Update project status (requires ToolGateway authorization)."""
    require_gateway_authorization("update_project_status")
    if project_id not in _PROJECT_STORE:
        raise KeyError(f"Project '{project_id}' not found")
    _PROJECT_STORE[project_id]["status"] = status
    return _PROJECT_STORE[project_id]

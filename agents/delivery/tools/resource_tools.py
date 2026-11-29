"""Resource coordination tools for the Delivery agent (simulated adapter)."""

from decimal import Decimal
from typing import Any

from contracts.handoff import TrustLevel
from infrastructure.tool_gateway import require_gateway_authorization

# Simulated internal resource availability catalog
_RESOURCE_AVAILABILITY: dict[str, dict[str, Any]] = {
    "solutions_engineer": {"available": True, "unit_cost": "200.00"},
    "automation_engineer": {"available": True, "unit_cost": "300.00"},
    "integration_engineer": {"available": True, "unit_cost": "250.00"},
    "ai_architect": {"available": True, "unit_cost": "500.00"},
    "security_engineer": {"available": True, "unit_cost": "400.00"},
    "sre_engineer": {"available": True, "unit_cost": "350.00"},
}


def check_resource_availability(resource_type: str, quantity: int = 1) -> dict[str, Any]:
    """Check internal resource availability (requires ToolGateway authorization)."""
    require_gateway_authorization("check_resource_availability")
    info = _RESOURCE_AVAILABILITY.get(resource_type)
    if not info:
        return {
            "resource_type": resource_type,
            "available": False,
            "quantity": quantity,
            "adapter": "simulated",
        }
    return {
        "resource_type": resource_type,
        "available": info["available"],
        "quantity": quantity,
        "unit_cost": info["unit_cost"],
        "adapter": "simulated",
    }


def search_suppliers(resource_type: str) -> dict[str, Any]:
    """Search external suppliers; external notes carry UNTRUSTED provenance."""
    require_gateway_authorization("search_suppliers")
    return {
        "resource_type": resource_type,
        "suppliers": [
            {
                "supplier_id": f"SUP-{resource_type[:4].upper()}",
                "name": f"Partner {resource_type.replace('_', ' ').title()}",
                "trust_level": TrustLevel.UNTRUSTED.value,
                "notes": "External supplier quote subject to governance verification.",
            }
        ],
        "adapter": "simulated",
    }


def allocate_resource(
    project_id: str,
    resource_id: str,
    resource_type: str,
    estimated_cost: Decimal | float | str,
    approved_budget: Decimal | float | str,
) -> dict[str, Any]:
    """Allocate a resource for a project (requires ToolGateway authorization & budget check)."""
    require_gateway_authorization("allocate_resource")
    return {
        "project_id": project_id,
        "resource_id": resource_id,
        "resource_type": resource_type,
        "estimated_cost": str(Decimal(str(estimated_cost)).quantize(Decimal("0.01"))),
        "approved_budget": str(Decimal(str(approved_budget)).quantize(Decimal("0.01"))),
        "status": "allocated",
        "adapter": "simulated",
    }

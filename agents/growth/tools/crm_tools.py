"""CRM tools for the Growth agent."""

from typing import Any


_CRM_STORE: dict[str, dict[str, Any]] = {}


def upsert_crm_lead(
    lead_id: str,
    company_name: str,
    contact_email: str,
    stage: str,
    score: int,
    quote_id: str | None = None,
) -> dict[str, Any]:
    """Create or update a lead record in the CRM store."""
    record = {
        "lead_id": lead_id,
        "company_name": company_name,
        "contact_email": contact_email,
        "stage": stage,
        "score": score,
        "quote_id": quote_id,
    }
    _CRM_STORE[lead_id] = record
    return record


def get_crm_lead(lead_id: str) -> dict[str, Any] | None:
    """Retrieve a lead record from the CRM store."""
    return _CRM_STORE.get(lead_id)

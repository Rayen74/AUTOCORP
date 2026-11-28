"""Email tools for the Growth agent."""

from decimal import Decimal
from typing import Any

from agents.growth.prompts import OUTREACH_EMAIL_TEMPLATE
from infrastructure.tool_gateway import require_gateway_authorization


def draft_outreach_email(
    company_name: str,
    contact_name: str,
    contact_email: str,
    quote_id: str,
    recommended_tier: str,
    total_amount: Decimal | float | str,
    summary: str,
    currency: str = "USD",
) -> dict[str, Any]:
    """Compose an outreach email draft for a lead."""
    amount_val = Decimal(str(total_amount))
    body = OUTREACH_EMAIL_TEMPLATE.format(
        company_name=company_name,
        contact_name=contact_name,
        quote_id=quote_id,
        recommended_tier=recommended_tier,
        total_amount=amount_val,
        summary=summary,
        currency=currency,
    )
    return {
        "to": contact_email,
        "subject": f"Proposal for {company_name} ({quote_id})",
        "body": body,
        "status": "drafted",
    }


def send_email(to: str, subject: str, body: str) -> dict[str, Any]:
    """Send an email (requires ToolGateway authorization)."""
    require_gateway_authorization("send_email")
    return {
        "to": to,
        "subject": subject,
        "body_preview": body[:120],
        "status": "sent",
    }

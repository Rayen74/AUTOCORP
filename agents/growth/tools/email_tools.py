"""Email tools for the Growth agent (supports simulated mode and live Resend API)."""

from decimal import Decimal
import os
from typing import Any

import requests

from agents.growth.prompts import OUTREACH_EMAIL_TEMPLATE
from infrastructure.tool_gateway import require_gateway_authorization

RESEND_API_URL = "https://api.resend.com/emails"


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


def _send_via_resend(to: str, subject: str, body: str) -> dict[str, Any]:
    """Send an email using the Resend REST API."""
    if os.environ.get("COMPETITION_MODE", "").strip().lower() in {"1", "true", "yes"}:
        from infrastructure.offline_policy import OfflineNetworkBlockedError
        raise OfflineNetworkBlockedError(
            "Resend external email API is disabled in COMPETITION_MODE=1 (offline execution)."
        )
    api_key = os.environ.get("RESEND_API_KEY", "")
    if not api_key:
        raise EnvironmentError("RESEND_API_KEY is not set.")

    sender = os.environ.get("EMAIL_FROM", "onboarding@resend.dev")
    reply_to = os.environ.get("EMAIL_REPLY_TO")
    payload: dict[str, Any] = {
        "from": sender,
        "to": [to],
        "subject": subject,
        "text": body,
    }
    if reply_to:
        payload["reply_to"] = reply_to

    resp = requests.post(
        RESEND_API_URL,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    return {
        "provider": "resend",
        "email_id": data.get("id"),
        "to": to,
        "subject": subject,
        "body_preview": body[:120],
        "status": "sent",
    }


def send_email(to: str, subject: str, body: str) -> dict[str, Any]:
    """Send an email via Resend when RESEND_LIVE=true (and not COMPETITION_MODE), otherwise simulate.

    Always requires ToolGateway authorization.
    """
    require_gateway_authorization("send_email")
    competition_mode = os.environ.get("COMPETITION_MODE", "").strip().lower() in {"1", "true", "yes"}
    if not competition_mode and os.environ.get("RESEND_LIVE", "").lower() == "true":
        return _send_via_resend(to=to, subject=subject, body=body)
    return {
        "provider": "simulated",
        "to": to,
        "subject": subject,
        "body_preview": body[:120],
        "status": "sent",
    }

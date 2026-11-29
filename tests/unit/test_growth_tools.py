"""Unit tests for governance contracts, ToolGateway, and Growth tools."""

from decimal import Decimal
import pytest

from agents.growth.tools import generate_quotation, send_email, send_quotation
from contracts.governance import (
    ApprovalDecision,
    PolicyCheckRequest,
    RiskLevel,
    evaluate_policy,
)
from infrastructure.audit_logger import AuditLogger
from infrastructure.tool_gateway import GovernanceBlockedError, ToolGateway


def test_evaluate_policy_requires_human_for_send_email() -> None:
    result = evaluate_policy(
        PolicyCheckRequest(
            agent_name="growth",
            action_name="send_email",
            risk_level=RiskLevel.MEDIUM,
        )
    )
    assert result.decision == ApprovalDecision.REQUIRES_HUMAN


def test_evaluate_policy_blocks_critical_risk() -> None:
    """CRITICAL risk actions always require Board authorization (never auto-approved or silently denied)."""
    result = evaluate_policy(
        PolicyCheckRequest(
            agent_name="growth",
            action_name="read_crm",
            risk_level=RiskLevel.CRITICAL,
        )
    )
    # CRITICAL → REQUIRES_HUMAN: agents must obtain Board approval; they are not silently denied.
    assert result.decision == ApprovalDecision.REQUIRES_HUMAN
    assert "board" in result.reason.lower() or "critical" in result.reason.lower()


def test_evaluate_policy_enforces_discount_authority() -> None:
    result = evaluate_policy(
        PolicyCheckRequest(
            agent_name="growth",
            action_name="apply_discount",
            risk_level=RiskLevel.MEDIUM,
            parameters={"discount_pct": Decimal("25")},
        )
    )
    assert result.decision == ApprovalDecision.REQUIRES_HUMAN


def test_generate_quotation_calculates_decimal_total_and_discount() -> None:
    quote = generate_quotation(
        lead_id="L-1",
        recommended_tier="growth",
        seats=2,
        discount_pct="10",
        deadline="2026-12-31",
    )
    assert quote["lead_id"] == "L-1"
    assert Decimal(quote["subtotal"]) == Decimal("15000.00")
    assert Decimal(quote["total_amount"]) == Decimal("13500.00")
    assert quote["quote_id"].startswith("Q-")


def test_generate_quotation_rejects_invalid_seats() -> None:
    with pytest.raises(ValueError):
        generate_quotation(lead_id="L-1", recommended_tier="starter", seats=0)


def test_direct_call_to_restricted_tools_blocked() -> None:
    with pytest.raises(GovernanceBlockedError):
        send_email(to="x@y.com", subject="Bypass", body="No gateway")
    with pytest.raises(GovernanceBlockedError):
        send_quotation(quote_id="Q-1", recipient_email="x@y.com", total_amount="100")


def test_tool_gateway_logs_tool_failure() -> None:
    logger = AuditLogger()
    gateway = ToolGateway(audit_logger=logger)

    def failing_tool(**kwargs):
        raise TimeoutError("CRM timeout")

    gateway.register_tool("upsert_crm_lead", failing_tool, allow_override=True)
    with pytest.raises(TimeoutError):
        gateway.execute("growth", "upsert_crm_lead", failing_tool, {"lead_id": "L-1"})

    assert any(e.status == "failed" and e.action == "upsert_crm_lead" for e in logger.events)

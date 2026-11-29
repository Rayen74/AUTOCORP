"""Tax and compliance assessment tools for Finance & Compliance."""

from decimal import Decimal
from typing import Any

from agents.finance_compliance.schemas import ComplianceAssessment, ComplianceStatus
from infrastructure.tool_gateway import require_gateway_authorization


def assess_compliance(
    jurisdiction: str,
    tax_rates: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Evaluate tax/compliance rules from configuration; never invent missing tax rates."""
    require_gateway_authorization("assess_compliance")
    rates = tax_rates or {}
    key = jurisdiction.upper()

    if key not in rates:
        assessment = ComplianceAssessment(
            jurisdiction=jurisdiction,
            status=ComplianceStatus.NEEDS_REVIEW,
            applicable_tax_rate=None,
            notes=f"No configured tax rule for jurisdiction '{jurisdiction}'.",
            warnings=["Missing tax rule; manual compliance review required."],
        )
        return assessment.model_dump(mode="json")

    rate = Decimal(str(rates[key]))
    assessment = ComplianceAssessment(
        jurisdiction=jurisdiction,
        status=ComplianceStatus.COMPLIANT,
        applicable_tax_rate=rate,
        notes=f"Applied configured tax rate {rate} for {key}.",
    )
    return assessment.model_dump(mode="json")

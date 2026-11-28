"""Pydantic schemas for the Growth agent domain."""

from decimal import Decimal
from pydantic import BaseModel, Field


class LeadProfile(BaseModel):
    """Structured representation of a sales lead."""

    lead_id: str
    company_name: str
    contact_name: str
    contact_email: str
    industry: str = "general"
    requested_service: str | None = None
    estimated_budget: Decimal = Decimal("0")
    deadline: str | None = None
    requested_discount_pct: Decimal = Decimal("0")
    claimed_exception: bool = False
    customer_accepted: bool = False
    notes: str = ""


class LeadQualification(BaseModel):
    """Qualification assessment produced for a lead."""

    qualified: bool
    score: int = Field(ge=0, le=100)
    recommended_tier: str
    rationale: str
    missing_fields: list[str] = Field(default_factory=list)


class QuotationLineItem(BaseModel):
    """Single item in a commercial quotation."""

    sku: str
    description: str
    quantity: int = Field(ge=1)
    unit_price: Decimal = Field(ge=Decimal("0"))


class QuotationDraft(BaseModel):
    """Draft quotation prepared for a qualified lead."""

    quote_id: str
    lead_id: str
    items: list[QuotationLineItem]
    subtotal: Decimal
    discount_pct: Decimal = Decimal("0")
    total_amount: Decimal
    currency: str = "USD"
    deadline: str
    deliverables: list[str] = Field(default_factory=list)
    status: str = "draft"
    summary: str

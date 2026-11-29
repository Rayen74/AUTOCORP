"""Pydantic schemas and enums for the Finance & Compliance agent."""

from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from uuid import uuid4

from pydantic import BaseModel, Field, model_validator


class InvoiceStatus(str, Enum):
    DRAFT = "draft"
    ISSUED = "issued"
    PAID = "paid"
    DISPUTED = "disputed"


class PaymentStatus(str, Enum):
    PENDING = "pending"
    SETTLED = "settled"
    FAILED = "failed"
    HELD = "held"
    REFUNDED = "refunded"


class ExpenseStatus(str, Enum):
    RECORDED = "recorded"
    AWAITING_AUTHORIZATION = "awaiting_authorization"
    PAID = "paid"
    REJECTED = "rejected"


class ComplianceStatus(str, Enum):
    COMPLIANT = "compliant"
    NEEDS_REVIEW = "needs_review"
    NON_COMPLIANT = "non_compliant"


class RiskSeverity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class InvoiceLineItem(BaseModel):
    description: str
    quantity: int = Field(ge=1, default=1)
    unit_price: Decimal = Field(ge=Decimal("0"))


class Invoice(BaseModel):
    invoice_id: str = Field(default_factory=lambda: f"INV-{uuid4().hex[:8].upper()}")
    project_id: str
    customer_id: str
    quotation_id: str
    billing_event_id: str
    currency: str = "USD"
    line_items: list[InvoiceLineItem] = Field(default_factory=list)
    subtotal: Decimal
    tax_rate: Decimal = Decimal("0.00")
    tax_amount: Decimal = Decimal("0.00")
    total_amount: Decimal
    status: InvoiceStatus = InvoiceStatus.ISSUED
    evidence_references: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class PaymentRecord(BaseModel):
    payment_id: str = Field(default_factory=lambda: f"PAY-{uuid4().hex[:8].upper()}")
    transaction_ref: str
    invoice_id: str
    customer_id: str
    amount: Decimal
    currency: str = "USD"
    status: PaymentStatus
    refunded_amount: Decimal = Decimal("0.00")
    discrepancy_reason: str | None = None
    evidence_references: list[str] = Field(default_factory=list)
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ExpenseRecord(BaseModel):
    expense_id: str = Field(default_factory=lambda: f"EXP-{uuid4().hex[:8].upper()}")
    supplier_id: str
    supplier_invoice_ref: str
    project_id: str
    amount: Decimal
    currency: str = "USD"
    status: ExpenseStatus = ExpenseStatus.RECORDED
    evidence_references: list[str] = Field(default_factory=list)
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class JournalLine(BaseModel):
    account: str
    debit: Decimal = Decimal("0.00")
    credit: Decimal = Decimal("0.00")


class JournalEntry(BaseModel):
    entry_id: str = Field(default_factory=lambda: f"JRN-{uuid4().hex[:8].upper()}")
    reference_id: str
    description: str
    lines: list[JournalLine]
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @model_validator(mode="after")
    def _check_balanced(self) -> "JournalEntry":
        total_debit = sum((l.debit for l in self.lines), Decimal("0.00"))
        total_credit = sum((l.credit for l in self.lines), Decimal("0.00"))
        if total_debit != total_credit:
            raise ValueError(f"Unbalanced journal entry: debit={total_debit} != credit={total_credit}")
        return self


class FinancialRisk(BaseModel):
    risk_id: str = Field(default_factory=lambda: f"RSK-{uuid4().hex[:8].upper()}")
    category: str
    severity: RiskSeverity
    description: str
    evidence_references: list[str] = Field(default_factory=list)


class ComplianceAssessment(BaseModel):
    jurisdiction: str
    status: ComplianceStatus
    applicable_tax_rate: Decimal | None = None
    notes: str
    warnings: list[str] = Field(default_factory=list)


class FinanceResult(BaseModel):
    workflow_id: str
    event_type: str
    status: str
    invoice: Invoice | None = None
    payment: PaymentRecord | None = None
    expense: ExpenseRecord | None = None
    journal_entries: list[JournalEntry] = Field(default_factory=list)
    compliance: ComplianceAssessment | None = None
    risks: list[FinancialRisk] = Field(default_factory=list)
    balances: dict[str, str] = Field(default_factory=dict)
    authorization_references: list[str] = Field(default_factory=list)
    evidence_references: list[str] = Field(default_factory=list)
    summary: str

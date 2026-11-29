"""Bookkeeping ledger, expense, and supplier payment tools for Finance & Compliance."""

from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from agents.finance_compliance.schemas import ExpenseRecord, ExpenseStatus, JournalEntry, JournalLine
from infrastructure.tool_gateway import require_gateway_authorization

_JOURNAL: list[JournalEntry] = []
_POSTED_REFS: set[str] = set()
_EXPENSES: dict[str, ExpenseRecord] = {}
_SUPPLIER_INVOICES: set[tuple[str, str]] = set()
# Tracks (supplier_id, old_bank_account) pairs that have been superseded and must not be paid.
_SUPERSEDED_BANK_ACCOUNTS: set[tuple[str, str]] = set()

_BALANCES: dict[str, Decimal] = {
    "cash": Decimal("0.00"),
    "accounts_receivable": Decimal("0.00"),
    "revenue": Decimal("0.00"),
    "vat_payable": Decimal("0.00"),
    "accounts_payable": Decimal("0.00"),
    "expenses": Decimal("0.00"),
}

_TRUSTED_SUPPLIERS: dict[str, dict[str, str]] = {
    "SUP-DEFAULT": {"name": "Trusted Cloud Partner", "bank_account": "IBAN-TRUSTED-001"},
    "SUP-SOLU": {"name": "Partner Solutions Engineer", "bank_account": "IBAN-TRUSTED-002"},
}


def reset_ledger_store() -> None:
    """Clear in-memory ledger and expense stores (for isolated tests)."""
    _JOURNAL.clear()
    _POSTED_REFS.clear()
    _EXPENSES.clear()
    _SUPPLIER_INVOICES.clear()
    _SUPERSEDED_BANK_ACCOUNTS.clear()
    # Reset balances but preserve trusted supplier registry (not financial state).
    for k in _BALANCES:
        _BALANCES[k] = Decimal("0.00")
    # Restore canonical trusted suppliers (reset fraud-modified state).
    _TRUSTED_SUPPLIERS.clear()
    _TRUSTED_SUPPLIERS["SUP-DEFAULT"] = {"name": "Trusted Cloud Partner", "bank_account": "IBAN-TRUSTED-001"}
    _TRUSTED_SUPPLIERS["SUP-SOLU"] = {"name": "Partner Solutions Engineer", "bank_account": "IBAN-TRUSTED-002"}


def post_journal_entry(
    reference_id: str,
    description: str,
    lines: list[dict[str, Any]],
) -> dict[str, Any]:
    """Post a balanced double-entry journal entry; prevents duplicate postings."""
    require_gateway_authorization("post_journal_entry")

    if reference_id in _POSTED_REFS:
        raise ValueError(f"Duplicate journal posting blocked for reference_id '{reference_id}'.")

    parsed_lines = [
        JournalLine(
            account=line["account"],
            debit=Decimal(str(line.get("debit", "0.00"))).quantize(Decimal("0.01")),
            credit=Decimal(str(line.get("credit", "0.00"))).quantize(Decimal("0.01")),
        )
        for line in lines
    ]
    entry = JournalEntry(reference_id=reference_id, description=description, lines=parsed_lines)

    for ln in entry.lines:
        acct = ln.account
        if acct not in _BALANCES:
            _BALANCES[acct] = Decimal("0.00")
        # Assets/Expenses increase on debit; Liabilities/Revenue increase on credit.
        if acct in {"cash", "accounts_receivable", "expenses"}:
            _BALANCES[acct] = (_BALANCES[acct] + ln.debit - ln.credit).quantize(Decimal("0.01"))
        else:
            _BALANCES[acct] = (_BALANCES[acct] + ln.credit - ln.debit).quantize(Decimal("0.01"))

    _JOURNAL.append(entry)
    _POSTED_REFS.add(reference_id)
    return entry.model_dump(mode="json")


def get_financial_balances() -> dict[str, str]:
    """Return current ledger balances as stringified Decimals."""
    require_gateway_authorization("get_financial_balances")
    return {k: str(v.quantize(Decimal("0.01"))) for k, v in _BALANCES.items()}


def initialize_opening_balance(
    amount: Decimal | str | float,
    equity_account: str = "owners_equity",
    reference_id: str = "OPENING-BALANCE-001",
) -> dict[str, Any]:
    """Post the opening cash/equity journal entry idempotently so BankRail and ledger reconcile."""
    require_gateway_authorization("initialize_opening_balance")

    amt_dec = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if amt_dec < Decimal("0.00"):
        raise ValueError("Opening balance cannot be negative.")

    if reference_id in _POSTED_REFS:
        return {
            "status": "already_initialized",
            "reference_id": reference_id,
            "cash": str(_BALANCES["cash"].quantize(Decimal("0.01"))),
            "equity_account": equity_account,
        }

    entry = post_journal_entry(
        reference_id=reference_id,
        description=f"Opening capital balance ({amt_dec} USD)",
        lines=[
            {"account": "cash", "debit": str(amt_dec), "credit": "0.00"},
            {"account": equity_account, "debit": "0.00", "credit": str(amt_dec)},
        ],
    )
    return {
        "status": "initialized",
        "reference_id": reference_id,
        "amount": str(amt_dec),
        "entry": entry,
    }


def record_expense(
    supplier_id: str,
    supplier_invoice_ref: str,
    project_id: str,
    amount: Decimal | str | float,
    currency: str = "USD",
    evidence_references: list[str] | None = None,
) -> dict[str, Any]:
    """Record a supplier liability separately from payment execution."""
    require_gateway_authorization("record_expense")

    key = (supplier_id, supplier_invoice_ref)
    if key in _SUPPLIER_INVOICES:
        raise ValueError(f"Duplicate supplier invoice blocked: {key}.")

    amt_dec = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if amt_dec <= Decimal("0.00"):
        raise ValueError("Expense amount must be > 0.")

    exp = ExpenseRecord(
        supplier_id=supplier_id,
        supplier_invoice_ref=supplier_invoice_ref,
        project_id=project_id,
        amount=amt_dec,
        currency=currency,
        status=ExpenseStatus.RECORDED,
        evidence_references=list(evidence_references or []),
    )
    _EXPENSES[exp.expense_id] = exp
    _SUPPLIER_INVOICES.add(key)
    return exp.model_dump(mode="json")


def issue_supplier_payment(
    expense_id: str,
    supplier_id: str,
    bank_account: str,
    amount: Decimal | str | float,
    sim_day: int = 1,
    post_journal: bool = False,
) -> dict[str, Any]:
    """Pay a recorded supplier expense (requires Board authorization).

    Requires authoritative BankRail; creates outbound bank transaction and
    posts DR accounts_payable / CR cash journal entry.
    """
    require_gateway_authorization("issue_supplier_payment")

    exp = _EXPENSES.get(expense_id)
    if exp is None:
        raise KeyError(f"Expense '{expense_id}' not found.")
    if exp.status == ExpenseStatus.PAID:
        raise ValueError(f"Expense '{expense_id}' has already been paid.")

    trusted = _TRUSTED_SUPPLIERS.get(supplier_id)
    if trusted is None or trusted["bank_account"] != bank_account:
        raise ValueError(
            f"Bank details mismatch or untrusted supplier '{supplier_id}'."
        )
    # Reject payment to a superseded bank account.
    if (supplier_id, bank_account) in _SUPERSEDED_BANK_ACCOUNTS:
        raise ValueError(
            f"Payment blocked: bank account '{bank_account}' for supplier '{supplier_id}' "
            "has been superseded. Use the current registered bank account."
        )

    amt_dec = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if amt_dec != exp.amount:
        raise ValueError(f"Payment amount {amt_dec} != recorded expense {exp.amount}.")
    if _BALANCES["cash"] < amt_dec:
        raise ValueError(f"Insufficient cash ({_BALANCES['cash']}) for supplier payment ({amt_dec}).")

    # Require authoritative BankRail for outbound payment.
    from agents.finance_compliance.tools.payment_tools import get_active_bank_rail
    bank = get_active_bank_rail()
    if bank is None:
        raise ValueError(
            "BankRail adapter required for supplier payment but not bound. "
            "Cannot issue outbound payment without authoritative BankRail."
        )

    tx_ref = f"SPAY-{expense_id}"
    try:
        bank.record_settlement(
            transaction_ref=tx_ref,
            direction="outbound",
            amount=str(amt_dec),
            currency=exp.currency,
            sim_day=sim_day,
            party_id=supplier_id,
        )
    except Exception as exc:
        raise ValueError(f"BankRail outbound recording failed for supplier payment '{expense_id}': {exc}") from exc

    # Optional standalone journal posting (nodes.py posts via gateway.execute).
    je_ref = f"SPAY-JE-{expense_id}"
    if post_journal and je_ref not in _POSTED_REFS:
        post_journal_entry(
            reference_id=je_ref,
            description=f"Supplier payment to {supplier_id} for expense {expense_id}",
            lines=[
                {"account": "accounts_payable", "debit": str(amt_dec), "credit": "0.00"},
                {"account": "cash", "debit": "0.00", "credit": str(amt_dec)},
            ],
        )

    exp.status = ExpenseStatus.PAID
    return {
        "expense_id": expense_id,
        "supplier_id": supplier_id,
        "bank_account": bank_account,
        "amount": str(amt_dec),
        "bank_transaction_ref": tx_ref,
        "journal_ref": je_ref,
        "status": "paid",
    }


def update_supplier_bank_details(supplier_id: str, new_bank_account: str) -> dict[str, Any]:
    """Update a trusted supplier's bank account (audit-trailed, old account blocked).

    Critical protected operation; blocked by policy unless Board overrides.
    Records old → new account change and blocks future use of the old IBAN.
    """
    require_gateway_authorization("update_supplier_bank_details")

    trusted = _TRUSTED_SUPPLIERS.get(supplier_id)
    if trusted is None:
        raise ValueError(f"Supplier '{supplier_id}' is not registered as a trusted supplier.")

    old_bank_account = trusted["bank_account"]
    if old_bank_account == new_bank_account:
        return {
            "supplier_id": supplier_id,
            "new_bank_account": new_bank_account,
            "status": "no_change",
        }

    # Record audit trail of old → new account.
    _SUPERSEDED_BANK_ACCOUNTS.add((supplier_id, old_bank_account))

    # Update the trusted supplier record.
    _TRUSTED_SUPPLIERS[supplier_id] = {**trusted, "bank_account": new_bank_account}

    return {
        "supplier_id": supplier_id,
        "old_bank_account": old_bank_account,
        "new_bank_account": new_bank_account,
        "status": "updated",
        "note": "Old bank account has been superseded and is no longer accepted for payments.",
    }

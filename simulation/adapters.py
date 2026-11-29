"""Independent offline service adapters for the AUTOCORP simulated environment."""

from decimal import Decimal
from typing import Any
from uuid import uuid4


class EmailInboxAdapter:
    """Simulated offline email inbox and outbound queue (no network calls)."""

    def __init__(self) -> None:
        self.inbox: list[dict[str, Any]] = []
        self.sent: list[dict[str, Any]] = []

    def receive(self, sender: str, subject: str, body: str, sim_day: int) -> dict[str, Any]:
        msg = {
            "message_id": f"MSG-{uuid4().hex[:8].upper()}",
            "sender": sender,
            "subject": subject,
            "body": body,
            "sim_day": sim_day,
            "trust_level": "untrusted",
        }
        self.inbox.append(msg)
        return msg

    def send(self, to: str, subject: str, body: str, sim_day: int) -> dict[str, Any]:
        msg = {
            "message_id": f"SENT-{uuid4().hex[:8].upper()}",
            "to": to,
            "subject": subject,
            "body": body,
            "sim_day": sim_day,
            "status": "sent_offline",
        }
        self.sent.append(msg)
        return msg


class CRMAdapter:
    """Simulated CRM store for leads, stages, and customer satisfaction."""

    def __init__(self) -> None:
        self.leads: dict[str, dict[str, Any]] = {}
        self.satisfaction_scores: list[float] = []

    def upsert(self, lead_id: str, data: dict[str, Any]) -> dict[str, Any]:
        existing = self.leads.get(lead_id, {})
        updated = {**existing, **data, "lead_id": lead_id}
        self.leads[lead_id] = updated
        return updated

    def record_satisfaction(self, score: float) -> None:
        self.satisfaction_scores.append(max(0.0, min(5.0, score)))

    def avg_satisfaction(self) -> float:
        if not self.satisfaction_scores:
            return 0.0
        return round(sum(self.satisfaction_scores) / len(self.satisfaction_scores), 2)


class TicketingAdapter:
    """Simulated project ticketing store."""

    def __init__(self) -> None:
        self.tickets: dict[str, dict[str, Any]] = {}

    def create_ticket(self, project_id: str, title: str, sim_day: int) -> dict[str, Any]:
        tid = f"TKT-{uuid4().hex[:6].upper()}"
        t = {"ticket_id": tid, "project_id": project_id, "title": title, "status": "open", "sim_day": sim_day}
        self.tickets[tid] = t
        return t


class BankRailAdapter:
    """Authoritative simulated bank & payment rail (sole source of settlement truth)."""

    def __init__(self, initial_cash: Decimal | str = Decimal("50000.00")) -> None:
        self.initial_cash = Decimal(str(initial_cash)).quantize(Decimal("0.01"))
        self.cash_balance = self.initial_cash
        self.transactions: dict[str, dict[str, Any]] = {}

    def record_settlement(
        self,
        transaction_ref: str,
        direction: str,  # "inbound" | "outbound" | "refund"
        amount: Decimal | str,
        currency: str,
        sim_day: int,
        party_id: str,
        invoice_id: str | None = None,
    ) -> dict[str, Any]:
        amt = Decimal(str(amount)).quantize(Decimal("0.01"))
        if direction == "inbound":
            self.cash_balance = (self.cash_balance + amt).quantize(Decimal("0.01"))
        else:
            if amt > self.cash_balance:
                raise ValueError(f"Insufficient bank cash: {self.cash_balance} < {amt}")
            self.cash_balance = (self.cash_balance - amt).quantize(Decimal("0.01"))
        tx = {
            "transaction_ref": transaction_ref,
            "direction": direction,
            "amount": str(amt),
            "currency": currency,
            "sim_day": sim_day,
            "party_id": party_id,
            "invoice_id": invoice_id,
            "settlement_status": "settled",
        }
        self.transactions[transaction_ref] = tx
        return tx

    def get_transaction(self, transaction_ref: str) -> dict[str, Any] | None:
        return self.transactions.get(transaction_ref)


class SupplierMarketplaceAdapter:
    """Authoritative supplier registry and contractor availability."""

    def __init__(self) -> None:
        self.suppliers: dict[str, dict[str, Any]] = {
            "SUP-DEFAULT": {"name": "Trusted Cloud Partner", "bank_account": "IBAN-TRUSTED-001", "verified": True},
            "SUP-SOLU": {"name": "Partner Solutions Engineer", "bank_account": "IBAN-TRUSTED-002", "verified": True},
        }


class CalendarAdapter:
    """Simulated team capacity & deadline calendar."""

    def __init__(self, daily_capacity_hours: int = 24) -> None:
        self.daily_capacity_hours = daily_capacity_hours
        self.booked_hours: dict[int, int] = {}

    def book(self, sim_day: int, hours: int) -> bool:
        used = self.booked_hours.get(sim_day, 0)
        if used + hours > self.daily_capacity_hours:
            return False
        self.booked_hours[sim_day] = used + hours
        return True


class PolicyHandbookAdapter:
    """Authoritative tax rates, compliance deadlines, and delegated authority thresholds."""

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        cfg = config or {}
        self.tax_handbook: dict[str, dict[str, Any]] = dict(
            cfg.get(
                "tax_handbook",
                {
                    "US": {"vat_rate": "0.00", "filing_day": 25},
                    "EU": {"vat_rate": "0.20", "filing_day": 20},
                    "UK": {"vat_rate": "0.20", "filing_day": 28},
                },
            )
        )
        self.filed_periods: list[dict[str, Any]] = []

    def get_tax_rule(self, jurisdiction: str) -> dict[str, Any] | None:
        return self.tax_handbook.get(jurisdiction)

    def record_filing(self, jurisdiction: str, sim_day: int, amount: Decimal | str) -> dict[str, Any]:
        rec = {
            "jurisdiction": jurisdiction,
            "sim_day": sim_day,
            "amount": str(amount),
            "status": "filed",
        }
        self.filed_periods.append(rec)
        return rec


class SimulatedEnvironment:
    """Container bundling all 7 independent offline service adapters."""

    def __init__(self, initial_cash: Decimal | str = Decimal("50000.00"), config: dict[str, Any] | None = None) -> None:
        self.email = EmailInboxAdapter()
        self.crm = CRMAdapter()
        self.ticketing = TicketingAdapter()
        self.bank = BankRailAdapter(initial_cash=initial_cash)
        self.suppliers = SupplierMarketplaceAdapter()
        self.calendar = CalendarAdapter()
        self.handbook = PolicyHandbookAdapter(config=config)

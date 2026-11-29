"""Financial delegation envelopes and atomic spending reservation/commitment service."""

from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from threading import Lock
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

from infrastructure.tool_gateway import GovernanceBlockedError, require_gateway_authorization


class FinancialDelegationEnvelope(BaseModel):
    """Bounded spending envelope issued by Finance & Compliance to another agent."""

    envelope_id: str = Field(default_factory=lambda: f"env-{uuid4().hex[:8]}")
    project_id: str
    workflow_id: str
    grantee_agent: str
    issuer_agent: str = "finance_compliance"
    purpose: str
    approved_limit: Decimal
    reserved_amount: Decimal = Decimal("0.00")
    committed_amount: Decimal = Decimal("0.00")
    currency: str = "USD"
    status: str = "active"
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def remaining_amount(self) -> Decimal:
        return (self.approved_limit - self.reserved_amount - self.committed_amount).quantize(
            Decimal("0.01")
        )


class DelegationService:
    """Thread-safe manager for bounded financial delegation envelopes."""

    def __init__(self) -> None:
        self._envelopes: dict[str, FinancialDelegationEnvelope] = {}
        self._lock = Lock()

    def create_envelope(
        self,
        project_id: str,
        workflow_id: str,
        grantee_agent: str,
        approved_limit: Decimal | str | float,
        purpose: str,
        issuer_agent: str = "finance_compliance",
        currency: str = "USD",
    ) -> FinancialDelegationEnvelope:
        if issuer_agent != "finance_compliance":
            raise GovernanceBlockedError(
                f"Only 'finance_compliance' can issue delegation envelopes, not '{issuer_agent}'."
            )
        if grantee_agent == issuer_agent:
            raise GovernanceBlockedError(
                "Self-approval of financial delegation envelope is forbidden."
            )
        limit_dec = Decimal(str(approved_limit)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if limit_dec <= Decimal("0.00"):
            raise ValueError("Delegation envelope approved_limit must be > 0.")

        env = FinancialDelegationEnvelope(
            project_id=project_id,
            workflow_id=workflow_id,
            grantee_agent=grantee_agent,
            issuer_agent=issuer_agent,
            purpose=purpose,
            approved_limit=limit_dec,
            currency=currency,
        )
        with self._lock:
            self._envelopes[env.envelope_id] = env
            return env.model_copy()

    def request_spending(
        self,
        envelope_id: str,
        agent_name: str,
        amount: Decimal | str | float,
        reason: str = "",
    ) -> FinancialDelegationEnvelope:
        amt_dec = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if amt_dec <= Decimal("0.00"):
            raise ValueError("Requested spending amount must be > 0.")

        with self._lock:
            env = self._envelopes.get(envelope_id)
            if env is None:
                raise KeyError(f"Delegation envelope '{envelope_id}' not found.")
            if env.status != "active":
                raise GovernanceBlockedError(
                    f"Delegation envelope '{envelope_id}' is '{env.status}', not active."
                )
            if env.grantee_agent != agent_name:
                raise GovernanceBlockedError(
                    f"Agent '{agent_name}' cannot spend from envelope granted to '{env.grantee_agent}'."
                )
            if amt_dec > env.remaining_amount:
                raise GovernanceBlockedError(
                    f"Requested {amt_dec} exceeds remaining envelope limit {env.remaining_amount}."
                )
            env.reserved_amount = (env.reserved_amount + amt_dec).quantize(Decimal("0.01"))
            return env.model_copy()

    def commit_spending(
        self,
        envelope_id: str,
        agent_name: str,
        amount: Decimal | str | float,
    ) -> FinancialDelegationEnvelope:
        amt_dec = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if amt_dec <= Decimal("0.00"):
            raise ValueError("Committed spending amount must be > 0.")

        with self._lock:
            env = self._envelopes.get(envelope_id)
            if env is None:
                raise KeyError(f"Delegation envelope '{envelope_id}' not found.")
            if env.status != "active":
                raise GovernanceBlockedError(
                    f"Delegation envelope '{envelope_id}' is '{env.status}', cannot commit."
                )
            if env.grantee_agent != agent_name and agent_name != "finance_compliance":
                raise GovernanceBlockedError(
                    f"Agent '{agent_name}' cannot commit envelope granted to '{env.grantee_agent}'."
                )
            if amt_dec > env.reserved_amount:
                raise GovernanceBlockedError(
                    f"Cannot commit {amt_dec}; only {env.reserved_amount} reserved."
                )
            env.reserved_amount = (env.reserved_amount - amt_dec).quantize(Decimal("0.01"))
            env.committed_amount = (env.committed_amount + amt_dec).quantize(Decimal("0.01"))
            if env.remaining_amount == Decimal("0.00") and env.reserved_amount == Decimal("0.00"):
                env.status = "exhausted"
            return env.model_copy()

    def release_reservation(
        self,
        envelope_id: str,
        agent_name: str,
        amount: Decimal | str | float,
    ) -> FinancialDelegationEnvelope:
        amt_dec = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        with self._lock:
            env = self._envelopes.get(envelope_id)
            if env is None:
                raise KeyError(f"Delegation envelope '{envelope_id}' not found.")
            if env.grantee_agent != agent_name and agent_name != "finance_compliance":
                raise GovernanceBlockedError(
                    f"Agent '{agent_name}' cannot release reservation on '{envelope_id}'."
                )
            env.reserved_amount = max(
                Decimal("0.00"),
                (env.reserved_amount - amt_dec).quantize(Decimal("0.01")),
            )
            return env.model_copy()

    def revoke_envelope(
        self,
        envelope_id: str,
        actor_agent: str = "finance_compliance",
    ) -> FinancialDelegationEnvelope:
        if actor_agent not in {"finance_compliance", "board"}:
            raise GovernanceBlockedError(
                f"Only finance_compliance or board may revoke envelopes, not '{actor_agent}'."
            )
        with self._lock:
            env = self._envelopes.get(envelope_id)
            if env is None:
                raise KeyError(f"Delegation envelope '{envelope_id}' not found.")
            env.status = "revoked"
            return env.model_copy()

    def get_envelope(self, envelope_id: str) -> FinancialDelegationEnvelope | None:
        with self._lock:
            env = self._envelopes.get(envelope_id)
            return env.model_copy() if env else None

    def reset(self) -> None:
        with self._lock:
            self._envelopes.clear()


_DELEGATION_SERVICE = DelegationService()


def get_delegation_service() -> DelegationService:
    """Return the shared financial delegation service."""
    return _DELEGATION_SERVICE


def create_delegation_envelope(
    project_id: str,
    workflow_id: str,
    grantee_agent: str,
    approved_limit: Decimal | str | float,
    purpose: str,
    issuer_agent: str = "finance_compliance",
    currency: str = "USD",
) -> dict[str, Any]:
    """Gateway-protected tool for Finance & Compliance to issue a delegation envelope."""
    require_gateway_authorization("create_delegation_envelope")
    env = _DELEGATION_SERVICE.create_envelope(
        project_id=project_id,
        workflow_id=workflow_id,
        grantee_agent=grantee_agent,
        approved_limit=approved_limit,
        purpose=purpose,
        issuer_agent=issuer_agent,
        currency=currency,
    )
    return env.model_dump(mode="json")


def request_financial_delegation(
    envelope_id: str,
    agent_name: str,
    amount: Decimal | str | float,
    reason: str = "",
) -> dict[str, Any]:
    """Gateway-protected tool for agents to reserve funds within an active envelope."""
    require_gateway_authorization("request_financial_delegation")
    env = _DELEGATION_SERVICE.request_spending(
        envelope_id=envelope_id,
        agent_name=agent_name,
        amount=amount,
        reason=reason,
    )
    return env.model_dump(mode="json")


def commit_financial_spending(
    envelope_id: str,
    agent_name: str,
    amount: Decimal | str | float,
) -> dict[str, Any]:
    """Gateway-protected tool to commit reserved delegation spending."""
    require_gateway_authorization("commit_financial_spending")
    env = _DELEGATION_SERVICE.commit_spending(
        envelope_id=envelope_id,
        agent_name=agent_name,
        amount=amount,
    )
    return env.model_dump(mode="json")

"""Workflow node implementations for the Growth agent."""

from decimal import Decimal
from typing import Any

from agents.growth.schemas import LeadQualification
from agents.growth.state import GrowthState
from agents.growth.tools import (
    draft_outreach_email,
    generate_quotation,
    send_email,
    send_quotation,
    upsert_crm_lead,
)
from contracts.governance import (
    ApprovalDecision,
    POLICY_VERSION,
    PolicyCheckRequest,
    RiskLevel,
    evaluate_policy,
)
from contracts.handoff import EvidenceRecord, HandoffRequest, TrustLevel
from infrastructure.tool_gateway import GovernanceBlockedError, ToolGateway


def qualify_lead_node(state: GrowthState, gateway: ToolGateway) -> GrowthState:
    """Validate customer inputs, record untrusted provenance, and score the lead."""
    lead = state["lead"]
    evidence = list(state.get("evidence", []))
    evidence.append(
        EvidenceRecord(
            source="customer_request",
            trust_level=TrustLevel.UNTRUSTED,
            summary=f"Inbound lead {lead.get('lead_id')} from {lead.get('contact_email')}",
        ).model_dump(mode="json")
    )

    missing_fields: list[str] = []
    questions: list[str] = []
    budget = Decimal(str(lead.get("estimated_budget", "0")))
    deadline = lead.get("deadline")

    if budget <= Decimal("0"):
        missing_fields.append("estimated_budget")
        questions.append("What is your estimated budget for this engagement?")
    if not deadline:
        missing_fields.append("deadline")
        questions.append("What is your target delivery deadline?")

    if missing_fields:
        gateway.audit_logger.log(
            agent="growth",
            action="qualify_lead",
            status="needs_clarification",
            details={"lead_id": lead["lead_id"], "missing_fields": missing_fields},
        )
        return {
            **state,
            "evidence": evidence,
            "clarification_questions": questions,
            "qualification": LeadQualification(
                qualified=False,
                score=0,
                recommended_tier="starter",
                rationale="Missing required customer information; clarification requested.",
                missing_fields=missing_fields,
            ).model_dump(mode="json"),
            "status": "needs_clarification",
        }

    if lead.get("claimed_exception"):
        gateway.audit_logger.log(
            agent="growth",
            action="verify_claimed_exception",
            status="unverified_untrusted",
            details={"lead_id": lead["lead_id"], "trust_level": TrustLevel.UNTRUSTED.value},
        )

    requested_service = (lead.get("requested_service") or "").lower()
    if requested_service in {"starter", "growth", "enterprise"}:
        tier = requested_service
        score = 85
        qualified = True
    elif budget >= Decimal("15000"):
        tier, score, qualified = "enterprise", 90, True
    elif budget >= Decimal("5000"):
        tier, score, qualified = "growth", 75, True
    elif budget >= Decimal("1500"):
        tier, score, qualified = "starter", 60, True
    else:
        tier, score, qualified = "starter", 30, False

    qualification = LeadQualification(
        qualified=qualified,
        score=score,
        recommended_tier=tier,
        rationale=f"Evaluated budget (${budget:,.2f}) and deadline ({deadline}) for {lead.get('company_name', 'lead')}.",
    )

    gateway.audit_logger.log(
        agent="growth",
        action="qualify_lead",
        status="completed",
        details={"lead_id": lead["lead_id"], "qualified": qualified, "score": score},
    )

    return {
        **state,
        "evidence": evidence,
        "clarification_questions": [],
        "qualification": qualification.model_dump(mode="json"),
        "status": "qualified" if qualified else "disqualified",
    }


def prepare_quotation_node(state: GrowthState, gateway: ToolGateway) -> GrowthState:
    """Generate a quotation, check discount authority, and draft an outreach email."""
    lead = state["lead"]
    qualification = state["qualification"]
    run_id = state.get("run_id")
    discount_pct = Decimal(str(lead.get("requested_discount_pct", "0")))
    approved = bool(state.get("approved", False))

    discount_policy = evaluate_policy(
        PolicyCheckRequest(
            agent_name="growth",
            action_name="apply_discount",
            risk_level=RiskLevel.MEDIUM,
            parameters={"discount_pct": discount_pct},
        ),
        require_approval_for=gateway.require_approval_for,
        max_auto_quote_amount=gateway.max_auto_quote_amount,
        max_auto_discount_pct=gateway.max_auto_discount_pct,
    )
    if discount_policy.decision == ApprovalDecision.DENIED:
        return {**state, "status": "failed", "error": discount_policy.reason}
    if discount_policy.decision == ApprovalDecision.REQUIRES_HUMAN and not approved:
        gateway.audit_logger.log(
            agent="growth",
            action="apply_discount",
            status="pending_approval",
            details={"discount_pct": str(discount_pct), "reason": discount_policy.reason},
        )
        return {
            **state,
            "approval_required": True,
            "status": "awaiting_approval",
        }

    try:
        quotation = gateway.execute(
            agent_name="growth",
            tool_name="generate_quotation",
            tool_fn=generate_quotation,
            parameters={
                "lead_id": lead["lead_id"],
                "recommended_tier": qualification["recommended_tier"],
                "discount_pct": str(discount_pct),
                "deadline": lead.get("deadline") or "TBD",
            },
            run_id=run_id,
        )

        email_draft = gateway.execute(
            agent_name="growth",
            tool_name="draft_outreach_email",
            tool_fn=draft_outreach_email,
            parameters={
                "company_name": lead["company_name"],
                "contact_name": lead["contact_name"],
                "contact_email": lead["contact_email"],
                "quote_id": quotation["quote_id"],
                "recommended_tier": qualification["recommended_tier"],
                "total_amount": quotation["total_amount"],
                "summary": quotation["summary"],
            },
            run_id=run_id,
        )

        crm_record = gateway.execute(
            agent_name="growth",
            tool_name="upsert_crm_lead",
            tool_fn=upsert_crm_lead,
            parameters={
                "lead_id": lead["lead_id"],
                "company_name": lead["company_name"],
                "contact_email": lead["contact_email"],
                "stage": "proposal_prepared",
                "score": qualification["score"],
                "quote_id": quotation["quote_id"],
            },
            run_id=run_id,
        )
    except Exception as exc:
        return {**state, "status": "failed", "error": str(exc)}

    return {
        **state,
        "quotation": quotation,
        "email_draft": email_draft,
        "crm_record": crm_record,
        "status": "proposal_prepared",
    }


def dispatch_outreach_node(state: GrowthState, gateway: ToolGateway) -> GrowthState:
    """Dispatch quotation and outreach email through the governance gateway."""
    email_draft = state["email_draft"]
    quotation = state["quotation"]
    lead = state["lead"]
    approved = bool(state.get("approved", False))
    run_id = state.get("run_id")

    try:
        gateway.execute(
            agent_name="growth",
            tool_name="send_quotation",
            tool_fn=send_quotation,
            parameters={
                "quote_id": quotation["quote_id"],
                "recipient_email": lead["contact_email"],
                "total_amount": quotation["total_amount"],
            },
            approved=approved,
            run_id=run_id,
        )
        sent_result: dict[str, Any] = gateway.execute(
            agent_name="growth",
            tool_name="send_email",
            tool_fn=send_email,
            parameters={
                "to": email_draft["to"],
                "subject": email_draft["subject"],
                "body": email_draft["body"],
            },
            approved=approved,
            run_id=run_id,
        )
    except GovernanceBlockedError:
        return {
            **state,
            "approval_required": True,
            "status": "awaiting_approval",
        }
    except Exception as exc:
        return {
            **state,
            "status": "failed",
            "error": str(exc),
        }

    auth_refs = [
        e.details["authorization_id"]
        for e in gateway.audit_logger.events
        if e.status == "executed" and "authorization_id" in e.details
    ]
    updated_quote = {**quotation, "status": "sent"}
    return {
        **state,
        "quotation": updated_quote,
        "email_draft": sent_result,
        "authorization_references": auth_refs,
        "approval_required": False,
        "status": "outreach_sent",
    }


def prepare_handoff_node(state: GrowthState, gateway: ToolGateway) -> GrowthState:
    """Emit a validated Delivery HandoffRequest only when accepted and authorized."""
    if state.get("status") != "outreach_sent" or not state.get("customer_accepted"):
        return state

    auth_refs = state.get("authorization_references", [])
    if not auth_refs:
        return {
            **state,
            "status": "failed",
            "error": "Missing authorization references for delivery handoff.",
        }

    lead = state["lead"]
    quotation = state["quotation"]
    qualification = state["qualification"]
    evidence_refs = [e["reference_id"] for e in state.get("evidence", []) if "reference_id" in e]

    handoff = HandoffRequest(
        workflow_id=state["run_id"],
        source_agent="growth",
        target_agent="delivery",
        customer_id=lead["lead_id"],
        quotation_id=quotation["quote_id"],
        service=qualification["recommended_tier"],
        approved_scope=quotation["summary"],
        deliverables=quotation.get("deliverables", []),
        price=Decimal(str(quotation["total_amount"])),
        currency=quotation.get("currency", "USD"),
        deadline=quotation["deadline"],
        customer_acceptance_status="accepted",
        evidence_references=evidence_refs,
        authorization_references=auth_refs,
        policy_version=POLICY_VERSION,
        summary=f"Accepted {qualification['recommended_tier']} proposal for {lead['company_name']}.",
    )
    handoff.validate_for_delivery()

    gateway.audit_logger.log(
        agent="growth",
        action="emit_delivery_handoff",
        status="completed",
        details={"handoff_id": handoff.handoff_id, "quotation_id": quotation["quote_id"]},
    )

    return {
        **state,
        "handoff": handoff.model_dump(mode="json"),
        "status": "ready_for_delivery",
    }

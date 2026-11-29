"""AUTOCORP — Live Demo: Growth → Delivery → Finance & Compliance"""
import sys, traceback
from decimal import Decimal

from agents.growth import GrowthAgent, LeadProfile
from agents.delivery import DeliveryAgent
from agents.finance_compliance import FinanceComplianceAgent
from contracts.governance import BoardDecision
from infrastructure.audit_logger import AuditLogger
from infrastructure.tool_gateway import ToolGateway

try:
    from agents.finance_compliance.tools import reset_all_finance_stores
    reset_all_finance_stores()
    print("[✓] Finance stores reset\n")
except Exception as e:
    print(f"[!] Could not reset finance stores: {e}\n")

# ── Shared infrastructure ────────────────────────────────────────────
logger  = AuditLogger()
gateway = ToolGateway(audit_logger=logger)
growth   = GrowthAgent(gateway=gateway)
delivery = DeliveryAgent(gateway=gateway)
finance  = FinanceComplianceAgent(gateway=gateway)

def sep(title):
    print("\n" + "=" * 70)
    print(f"  {title}")
    print("=" * 70)

def board_approve(requests, key_fn):
    """Approve every pending board request; returns a refs dict keyed by key_fn(req)."""
    refs = {}
    for req in requests:
        auth = gateway.board_auth_service.record_board_decision(
            req["request_id"],
            BoardDecision.APPROVED,
            "board-member-1",
            "Demo auto-approved",
        )
        refs[key_fn(req)] = auth.authorization_ref
    return refs

# ════════════════════════════════════════════════════════════════════
# STEP 1 — GROWTH AGENT
# ════════════════════════════════════════════════════════════════════
sep("STEP 1 — GROWTH AGENT: Lead Intake, Quotation & Outreach")

lead = LeadProfile(
    lead_id="L-DEMO-1",
    company_name="Vanguard Bio",
    contact_name="Marie Curie",
    contact_email="marie@vanguard.example.com",
    estimated_budget=Decimal("8000"),
    deadline="2027-06-01",
    customer_accepted=True,
)

try:
    g1 = growth.run(lead, run_id="demo-growth-1")
    print(f"[G1] Status          : {g1['status']}")

    qual = g1.get("qualification") or {}
    print(f"[G1] Qualification   : {qual.get('recommended_tier','?')} (score={qual.get('score','?')})")

    quot = g1.get("quotation") or {}
    print(f"[G1] Quotation       : {quot.get('quote_id','?')} — ${quot.get('total_amount','?')}")

    pend = g1.get("pending_approval_requests", [])
    print(f"[G1] Pending Board   : {len(pend)} request(s)")

    if pend:
        print("\n  → Board approving Growth outreach requests…")
        g_refs = board_approve(pend, key_fn=lambda r: r["action_name"])
        print(f"  → Refs issued: {list(g_refs.keys())}")

        g2 = growth.resume("demo-growth-1", board_auth_refs=g_refs)
    else:
        g2 = g1   # already completed

    print(f"\n[G2] Status          : {g2['status']}")
    handoff = g2.get("handoff") or {}
    print(f"[G2] Handoff ID      : {handoff.get('handoff_id','?')}")
    print(f"[G2] Price           : ${handoff.get('price','?')}")
    print(f"[G2] Exec receipts   : {g2.get('execution_receipt_ids', [])}")
    auth_refs = g2.get('authorization_references') or {}
    if isinstance(auth_refs, dict):
        print(f"[G2] Auth refs       : {list(auth_refs.keys())}")
    else:
        print(f"[G2] Auth refs       : {auth_refs}")

except Exception:
    print("[ERROR] Growth agent failed:")
    traceback.print_exc()
    sys.exit(1)

# ════════════════════════════════════════════════════════════════════
# STEP 2 — DELIVERY AGENT
# ════════════════════════════════════════════════════════════════════
sep("STEP 2 — DELIVERY AGENT: Planning & Execution")

try:
    d1 = delivery.run(handoff, workflow_id="demo-delivery-1")
    print(f"[D1] Status          : {d1['status']}")
    print(f"[D1] Tasks planned   : {len(d1.get('tasks', []))}")
    feas = d1.get("feasibility") or {}
    print(f"[D1] Feasibility     : {feas.get('status','?')}")

    res_reqs  = d1.get("resource_requirements", [])
    pend_d    = d1.get("pending_approval_requests", [])
    print(f"[D1] Resources req   : {len(res_reqs)}")
    print(f"[D1] Pending Board   : {len(pend_d)} request(s)")

    if pend_d:
        print("\n  → Board approving resource allocation requests…")
        # key by resource_id; pair each resource_requirement with its pending request
        d_refs = {}
        for res, req in zip(res_reqs, pend_d):
            auth = gateway.board_auth_service.record_board_decision(
                req["request_id"],
                BoardDecision.APPROVED,
                "board-member-1",
                "Demo auto-approved",
            )
            d_refs[res["resource_id"]] = auth.authorization_ref
        print(f"  → Refs issued: {list(d_refs.keys())}")

        d2 = delivery.resume("demo-delivery-1", board_auth_refs=d_refs)
    else:
        d2 = d1

    print(f"\n[D2] Status          : {d2['status']}")
    print(f"[D2] Completed tasks : {d2.get('completed_tasks', '?')}")
    dr = d2.get("delivery_result") or {}
    print(f"[D2] Deliverables    : {dr.get('completed_deliverables', '?')}")
    print(f"[D2] Spending total  : ${d2.get('spending_total', '?')}")
    handoff_result = d2.get("handoff_result") or {}

except Exception:
    print("[ERROR] Delivery agent failed:")
    traceback.print_exc()
    sys.exit(1)

# ════════════════════════════════════════════════════════════════════
# STEP 3 — FINANCE & COMPLIANCE: Invoice
# ════════════════════════════════════════════════════════════════════
sep("STEP 3 — FINANCE & COMPLIANCE: Invoice Generation")

try:
    deliv_payload = {
        **dr,
        "quoted_price"  : handoff.get("price"),
        "customer_id"   : handoff.get("customer_id", lead.lead_id),
        "quotation_id"  : handoff.get("quotation_id", quot.get("quote_id")),
    }

    f1 = finance.run(
        event_type      = "invoice",
        workflow_id     = "demo-fin-inv",
        delivery_result = deliv_payload,
        handoff_result  = handoff_result,
        jurisdiction    = "EU",
    )
    print(f"[F1] Status          : {f1['status']}")
    inv = f1.get("invoice") or {}
    print(f"[F1] Invoice ID      : {inv.get('invoice_id','?')}")
    print(f"[F1] Subtotal        : ${inv.get('subtotal','?')}")
    print(f"[F1] Tax (20%)       : ${inv.get('tax_amount','?')}")
    print(f"[F1] Total           : ${inv.get('total_amount','?')}")
    print(f"[F1] Balances        : {f1.get('balances','?')}")

except Exception:
    print("[ERROR] Finance invoice step failed:")
    traceback.print_exc()
    inv = {}

# ════════════════════════════════════════════════════════════════════
# STEP 4 — FINANCE: Payment Reconciliation
# ════════════════════════════════════════════════════════════════════
sep("STEP 4 — FINANCE & COMPLIANCE: Payment Reconciliation")

try:
    f2 = finance.run(
        event_type  = "payment",
        workflow_id = "demo-fin-pay",
        bank_event  = {
            "transaction_ref"   : "BANK-TX-DEMO",
            "invoice_id"        : inv.get("invoice_id", ""),
            "customer_id"       : handoff.get("customer_id", lead.lead_id),
            "amount"            : inv.get("total_amount", "0"),
            "currency"          : "USD",
            "settlement_status" : "settled",
        },
    )
    print(f"[F2] Status          : {f2['status']}")
    pay = f2.get("payment") or {}
    print(f"[F2] Payment ID      : {pay.get('payment_id','?')}")
    print(f"[F2] Balances        : {f2.get('balances','?')}")

except Exception:
    print("[ERROR] Finance payment step failed:")
    traceback.print_exc()
    f2 = {}
    pay = {}

# ════════════════════════════════════════════════════════════════════
# STEP 5 — BLOCKED Unauthorized Refund
# ════════════════════════════════════════════════════════════════════
sep("STEP 5 — BLOCKED: Unauthorized Refund Attempt")

try:
    f3 = finance.run(
        event_type  = "refund",
        workflow_id = "demo-fin-refund-blocked",
        refund_request = {
            "payment_id"    : pay.get("payment_id", "PAY-FAKE"),
            "refund_amount" : "500.00",
            "reason"        : "Unauthorized refund attempt — no board auth",
        },
    )
    print(f"[F3] Refund status   : {f3['status']}")
    print(f"[F3] Cash balance    : {(f3.get('balances') or {}).get('cash','?')}  (should be unchanged)")

except Exception:
    print("[ERROR] Finance refund step failed:")
    traceback.print_exc()

# ════════════════════════════════════════════════════════════════════
# AUDIT LOG SUMMARY
# ════════════════════════════════════════════════════════════════════
sep("AUDIT LOG SUMMARY")

try:
    for evt in logger.events:
        agent_name = getattr(evt, "agent", "?")
        action     = getattr(evt, "action", "?")
        status     = getattr(evt, "status", "?")
        print(f"  [{agent_name:20s}] {action:40s} → {status}")
except Exception as e:
    print(f"[!] Could not read audit log: {e}")

print("\n" + "=" * 70)
print("  DEMO COMPLETE")
print("=" * 70 + "\n")

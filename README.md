# AUTOCORP — Autonomous Multi-Agent Company

A fully offline, stateful **LangGraph graph-based multi-agent system** that autonomously operates a B2B services company across a 30-day synthetic simulation: acquiring customers, delivering projects, managing finances, handling disputes, preventing fraud, and satisfying compliance obligations under strict governance.

Built for competition: 100% offline deterministic execution, 133 tests passing, verifiable reproducible evidence at every step, plus a **FastAPI + Next.js (Tailwind CSS)** web dashboard.

---

## Quick Start

```powershell
# 1. Activate the virtual environment
.\.venv\Scripts\Activate.ps1

# 2. Run the full test suite
.\.venv\Scripts\python.exe -m pytest tests/ -v

# 3. Run the 30-day competition simulation (offline, with ablation, dashboard & report)
.\.venv\Scripts\python.exe run_competition_sim.py

# 4. (Optional) Start the FastAPI backend + Next.js Tailwind dashboard
.\.venv\Scripts\uvicorn.exe api.app:app --reload --port 8000
# In a second terminal:
cd frontend; npm run dev
# Open http://localhost:3000
```

**Last verified output:**
- Tests: `133 passed, 1 skipped` (15.86s)
- Simulation: Day 30, `$50,000.00` → `$68,000.00` cash (`BankRail Reconciled: True`), 2 projects delivered, 2 fraud attacks blocked, 0 missed, 0 false positives, 11/11 lifecycle events completed, 201 audit events
- Frontend build: `next build` succeeded (`0` errors, Tailwind CSS v4)

---

## Architecture Overview

```
Incoming Event
      │
      ▼
  event_router ──────────────────────────────────────────────┐
      │                                                       │
   new_lead      project_event   invoice/payment/expense   fraud/dispute
      │               │                  │                      │
  growth_subgraph  delivery_subgraph  finance_subgraph    fraud_subgraph
      │
  parallel_validation ──── validation_aggregator
  (Delivery + Finance)         │
                           conflict_resolution ── board_interrupt
                                   │
                              finalize → END
```

The company-level `StateGraph` (`company/graph.py`) drives four compiled agent subgraphs behind a centralized `ToolGateway` and authenticated `BoardAuthorizationService`. All routing is conditional; commercial validations fan out in parallel; conflicts enter a bounded recalculation subworkflow; sensitive actions interrupt for a single-use Board authorization.

---

## Project Structure

```
AutoCorp/
├── api/
│   ├── __init__.py
│   └── app.py                      # FastAPI backend wrapping CompanyRuntime & LangGraph
├── frontend/                       # Next.js 15 + Tailwind CSS v4 dashboard
│   ├── package.json
│   ├── postcss.config.mjs
│   └── src/app/
│       ├── globals.css
│       ├── layout.tsx
│       └── page.tsx                # Multi-tab dashboard (Overview, Finance, Ops, Governance, Events, Audit)
├── agents/
│   ├── growth/                     # Growth Agent
│   │   ├── agent.py                # GrowthAgent — LangGraph runner + Board resume
│   │   ├── graph.py                # StateGraph: qualify → quote → approve → handoff
│   │   ├── nodes.py                # LangGraph nodes: qualification, quotation, outreach
│   │   ├── llm.py                  # LLM client (OpenRouter/HF), injection sanitizer, budget hook
│   │   ├── schemas.py              # LeadProfile, Quotation, GrowthState
│   │   ├── state.py                # GrowthState TypedDict
│   │   ├── prompts.py              # System prompts + prompt injection detection
│   │   └── tools/
│   │       ├── crm_tools.py        # upsert_crm_lead, get_crm_lead
│   │       ├── email_tools.py      # draft_outreach_email, send_email (Resend/offline)
│   │       └── quotation_tools.py  # generate_quotation, send_quotation
│   │
│   ├── delivery/                   # Delivery Agent
│   │   ├── agent.py                # DeliveryAgent — LangGraph runner + Board resume
│   │   ├── graph.py                # StateGraph: validate → plan → feasibility → auth → execute → QA
│   │   ├── nodes.py                # LangGraph nodes: validate_handoff, feasibility_check, execute_tasks, QA
│   │   ├── schemas.py              # HandoffRequest consumer, DeliveryResult, ProjectLifecycleStatus
│   │   ├── state.py                # DeliveryState TypedDict
│   │   ├── prompts.py              # Delivery system prompts
│   │   └── tools/
│   │       ├── project_tools.py    # create_project, get_project, update_project_status
│   │       ├── task_tools.py       # create_task, execute_task, update_task_status
│   │       ├── resource_tools.py   # check_resource_availability, search_suppliers, allocate_resource
│   │       └── verification_tools.py # inspect_deliverable, record_verification
│   │
│   ├── finance_compliance/         # Finance & Compliance Agent
│   │   ├── agent.py                # FinanceComplianceAgent — LangGraph runner
│   │   ├── graph.py                # StateGraph: invoice → payment → expense → refund → compliance
│   │   ├── nodes.py                # LangGraph nodes: invoicing, payment reconciliation, supplier payment
│   │   ├── delegation.py           # FinancialDelegationEnvelope + DelegationService (thread-safe)
│   │   ├── erp_accounting.py       # validate_commercial_margin, match_three_way, record_credit_note,
│   │   │                           #   close_accounting_period, verify_ledger_consistency
│   │   ├── schemas.py              # InvoiceRecord, PaymentRecord, ExpenseRecord, JournalEntry
│   │   ├── state.py                # FinanceState TypedDict
│   │   ├── prompts.py              # Finance system prompts
│   │   └── tools/
│   │       ├── invoice_tools.py    # create_invoice, get_invoice
│   │       ├── payment_tools.py    # reconcile_payment (BankRail-verified), process_refund
│   │       ├── ledger_tools.py     # post_journal_entry, get_financial_balances,
│   │       │                       #   record_expense, issue_supplier_payment,
│   │       │                       #   update_supplier_bank_details, initialize_opening_balance
│   │       └── compliance_tools.py # assess_compliance (jurisdiction-aware)
│   │
│   └── fraud_disputes/             # Fraud & Disputes Specialist Agent
│       ├── agent.py                # FraudDisputesAgent — LangGraph runner
│       ├── graph.py                # StateGraph: ingest → investigate → assess → decide → report
│       ├── nodes.py                # LangGraph nodes: 15 adversarial scenarios (S1–S15)
│       ├── disputes.py             # DisputeCase lifecycle, SpecialistActionDecision
│       ├── schemas.py              # FraudState, InvestigationFinding, TransactionHoldRecord
│       ├── state.py                # FraudState TypedDict
│       ├── prompts.py              # Fraud specialist system prompts
│       └── tools/
│           └── inspection_tools.py # inspect_invoice/payment/supplier/ledger/delivery/quotation records,
│                                   #   record_investigation_finding, recommend_transaction_hold
│
├── company/
│   ├── graph.py                    # Company-level LangGraph StateGraph (all 4 subgraphs + routing)
│   ├── orchestrator.py             # CompanyOrchestrator — authoritative event processing facade
│   ├── runtime.py                  # CompanyRuntime — 30-day lifecycle, event scheduling, metrics
│   ├── events.py                   # EventLifecycleStore — SQLite-backed event state machine
│   ├── state.py                    # CompanyGraphState TypedDict
│   ├── ablation.py                 # run_ablation() — specialist enabled vs disabled comparison
│   ├── dashboard.py                # render_dashboard_text(), render_dashboard_html()
│   └── report.py                   # generate_competition_report() from actual execution data
│
├── contracts/
│   ├── handoff.py                  # HandoffRequest, HandoffResult, EvidenceRecord, TrustLevel,
│   │                               #   ExecutionReceipt, derive_evidence, promote_evidence_trust,
│   │                               #   AUTHORITATIVE_VERIFICATION_SOURCES
│   ├── governance.py               # BoardAuthorizationService, REGISTERED_BOARD_MEMBERS,
│   │                               #   EscalationPolicyMatrix, EscalationPolicyMatrix,
│   │                               #   evaluate_policy, classify_escalation_action,
│   │                               #   apply_policy_change, submit_escalation
│   └── outcomes.py                 # WorkflowStatus (enum), WorkflowOutcome (Pydantic)
│
├── infrastructure/
│   ├── tool_gateway.py             # ToolGateway — canonical callable registry, agent allowlists,
│   │                               #   Board auth enforcement, idempotency, budget reservations,
│   │                               #   TOOL_POLICY_REGISTRY, GovernanceBlockedError,
│   │                               #   require_gateway_authorization
│   ├── audit_logger.py             # AuditLogger — append-only JSONL with SHA-256 hash chain
│   ├── persistence.py              # StateStore — SQLite-backed with path-traversal protection
│   └── offline_policy.py           # OfflinePolicy — socket-level outbound connection blocker
│
├── simulation/
│   ├── adapters.py                 # SimulatedEnvironment + 7 offline adapters:
│   │                               #   EmailInboxAdapter, CRMAdapter, TicketingAdapter,
│   │                               #   BankRailAdapter, SupplierMarketplaceAdapter,
│   │                               #   CalendarAdapter, PolicyHandbookAdapter
│   ├── clock.py                    # SimulationClock — persisted day/month stepping
│   ├── budget.py                   # ModelBudgetTracker — atomic reserve/commit, quota enforcement
│   └── personas.py                 # CustomerPersona, SupplierPersona (seeded RNG, adversarial support)
│
├── config/
│   ├── company.yaml                # Company config: initial_cash, monthly_model_budget, governance thresholds
│   ├── growth.yaml                 # Growth agent config: thresholds, outreach settings
│   └── delivery.yaml               # Delivery agent config: resource limits, QA settings
│
├── tests/
│   ├── unit/
│   │   ├── test_phase1_security.py         # Gateway boundaries, trust promotion, Board auth, budget atomics
│   │   ├── test_security_remediation.py    # Canonical callable rejection, unregistered Board identity,
│   │   │                                   #   audit chain tamper detection, SQLite persistence restart
│   │   ├── test_financial_remediation.py   # Opening balance reconciliation, BankRail forged settlement
│   │   │                                   #   rejection, delegation concurrent reservations, event lifecycle
│   │   ├── test_offline_no_network_calls.py # OfflinePolicy socket blocking, full sim under offline guard
│   │   ├── test_fraud_disputes.py          # 16 adversarial scenarios (S1–S15 + gateway boundary)
│   │   ├── test_erp_accounting_pack.py     # 6 ERP hard-positive/negative tests
│   │   ├── test_failover_scenarios.py      # 9+ failure family tests (F1–F14+)
│   │   ├── test_finance_compliance.py      # Invoice, payment, refund, supplier, compliance
│   │   ├── test_delivery_schemas_and_tools.py
│   │   ├── test_growth_tools.py
│   │   └── test_llm_and_email.py
│   ├── workflows/
│   │   ├── test_growth_workflow.py         # End-to-end Growth LangGraph workflow
│   │   └── test_delivery_workflow.py       # End-to-end Delivery LangGraph workflow
│   └── integration/
│       ├── test_company_graph_and_competition.py  # 30-day sim, ablation, quota, drift (200 events)
│       ├── test_full_company_e2e.py               # Growth → Delivery → Finance full lifecycle
│       ├── test_delivery_integration.py
│       ├── test_growth_integration.py
│       └── test_llm_integration.py
│
├── docs/
│   ├── dashboard.html                      # Generated HTML dashboard (open in browser)
│   ├── COMPETITION_REPORT.md               # Generated competition report from live execution
│   └── COMPETITION_COMPLIANCE_MATRIX.md    # Requirement → implementation → test mapping
│
├── run_competition_sim.py          # Competition entrypoint: sim + ablation + tests + dashboard + report
└── demo_three_agents.py            # Interactive Growth → Delivery → Finance demo script
```

---

## Agent Subgraph Architectures

### Growth Agent

```
START → qualify_lead → [disqualified | needs_clarification] → END
                     ↓ qualified
              generate_quotation → approve_outreach (Board gate)
                                 ↓ approved
                     send_quotation_and_email → emit_handoff → END
```

Key contracts:
- Consumes `LeadProfile`, produces `HandoffRequest` with `quotation_fingerprint` (SHA-256 of quotation_id + price + currency)
- Board gate required for `send_email` and `send_quotation` (risk level MEDIUM)
- LLM prompt injection sanitized before every `_chat()` call; all external text tagged `TrustLevel.UNTRUSTED`

### Delivery Agent

```
START → validate_handoff → [REJECTED] → END
                         ↓
              analyze_and_plan → [NEEDS_CLARIFICATION] → END
                               ↓
                   feasibility_check → [INFEASIBLE] → END
                                     ↓
                      authorize_resources → [AWAITING_AUTHORIZATION] → END (resume later)
                                         ↓ board_auth_refs provided
                        prepare_project → execute_tasks → [FAILED] → END
                                                        ↓
                                          verify_deliverables → [REWORK (max 1)] → execute_tasks
                                                             ↓ COMPLETED → END
```

Key contracts:
- Validates `quotation_fingerprint` before accepting any `HandoffRequest`
- `allocate_resource` is `RiskLevel.MEDIUM` — requires Board authorization + budget compliance
- All execution receipts stored in `ToolGateway` and verifiable by Finance

### Finance & Compliance Agent

```
START → route_event → invoice | payment | expense | refund | compliance | period_close
                     ↓
         (each branch) → verify evidence → post journal entries → update ledger → END
```

Key contracts:
- Central financial authority — Growth and Delivery cannot pay suppliers directly
- `reconcile_payment()` verifies settlement status, amount, and currency against authoritative `BankRailAdapter` before accepting
- Opening capital (`$50 000`) posted as `DR cash / CR owners_equity` at startup
- `DelegationService`: bounded spending envelopes with thread-safe concurrent reservation, self-approval blocking, and revocation

### Fraud & Disputes Specialist Agent

```
START → ingest_case → retrieve_records (parallel: invoice/payment/supplier/ledger/delivery/quotation)
                    ↓
           analyze_risk → apply_deterministic_rules (15 adversarial scenario patterns)
                        ↓
              recommend_decision → [CLEAR | FLAG_FOR_REVIEW | BLOCK_OR_HOLD | REQUEST_VERIFICATION]
                                 ↓
                      record_finding (+optional dispute_case lifecycle) → END
```

Key contracts:
- Read-only inspection tools only — cannot directly move money or modify records
- Specialist ablation measured: `fraud_blocked_delta: +2`, `fraud_missed_delta: -2` vs baseline (disabled)

---

## Governance & Security

### ToolGateway Canonical Callable Registry

Every tool execution passes through `ToolGateway.execute()`:
1. **Tool registration check** — unknown tools unconditionally denied (`GovernanceBlockedError`)
2. **Agent allowlist** — agent must be in `TOOL_POLICY_REGISTRY[tool_name].allowed_agents`
3. **Canonical callable resolution** — `resolve_canonical_tool()` resolves from `_CANONICAL_TOOL_SPECS`; caller-supplied callables that don't match the canonical registry are rejected (`denied_callable_substitution`)
4. **Server-side risk classification** — caller cannot downgrade
5. **Idempotency** — non-idempotent tools cache results per `(run_id, tool_name, idempotency_key)`
6. **Policy evaluation** — `evaluate_policy()` checks thresholds from `EscalationPolicyMatrix`
7. **Board authorization** — single-use, parameter-bound, identity-checked, TTL-enforced token consumed on first use
8. **Execution & receipt** — `ExecutionReceipt` issued; `_GATEWAY_AUTH_TOKEN` context var set so restricted tools can verify they were called through the gateway
9. **Audit logging** — every outcome (executed/denied/failed/skipped) written to SHA-256 hash-chained JSONL

### Board Authorization

- **`REGISTERED_BOARD_MEMBERS`** frozenset in `contracts/governance.py` — unregistered identities raise `AuthorizationVerificationError`
- Monthly escalation quota: 5 per sim-month; excess tracked with penalty points; all escalations are deduped and classified (mandatory / discretionary)
- Policy changes are prospective only — existing transactions are never retroactively authorized

### Evidence & Trust

- All external inputs (`EvidenceRecord`) enter as `TrustLevel.UNTRUSTED`
- `derive_evidence()` strictly inherits the parent's `UNTRUSTED` classification
- `promote_evidence_trust()` requires both a registered `AUTHORITATIVE_VERIFICATION_SOURCES` source and a non-empty `authoritative_ref` — arbitrary strings are rejected with `PermissionError`

### Audit Chain Integrity

`AuditLogger` writes an append-only JSONL file where each event carries a `prev_hash` and `entry_hash` (SHA-256). `verify_chain()` replays the chain and detects any tampered entry.

---

## Financial Controls

| Control | Implementation |
|---|---|
| Opening balance | `initialize_opening_balance()` posts DR cash / CR owners_equity at startup |
| BankRail settlement | `reconcile_payment()` verifies against `BankRailAdapter.get_transaction()` before accepting |
| Duplicate invoice/payment | Blocked by unique reference checks in `_POSTED_REFS` / `_TX_REFS` |
| Supplier bank change | `update_supplier_bank_details` is `RiskLevel.CRITICAL` + Board required |
| Delegation envelopes | `DelegationService`: bounded limits, thread-safe concurrent reservation, self-approval blocked |
| Three-way match | `match_three_way()` in ERP accounting verifies PO, receipt, and invoice |
| Credit notes | `record_credit_note()` with idempotency and contra-entry |
| Period close | `close_accounting_period()` with `verify_ledger_consistency()` |

---

## Simulation Environment

The 30-day simulation (`company/runtime.py` → `CompanyOrchestrator`) runs deterministically under `OfflinePolicy().assert_offline()` (zero external network calls):

| Service | Adapter | Notes |
|---|---|---|
| Email inbox | `EmailInboxAdapter` | Synthetic inbound messages |
| CRM | `CRMAdapter` | Lead records, satisfaction tracking |
| Ticketing | `TicketingAdapter` | Support tickets by project |
| Bank / payment rail | `BankRailAdapter` | Authoritative settlement source of truth |
| Supplier marketplace | `SupplierMarketplaceAdapter` | Contractor search and availability |
| Calendar | `CalendarAdapter` | Scheduled events |
| Policy handbook | `PolicyHandbookAdapter` | Tax rules, jurisdiction policies |

Seeded reactive personas (`simulation/personas.py`):
- `CustomerPersona` — quote acceptance, payment delay, dispute propensity (seeded RNG)
- `SupplierPersona` — legitimate invoice submission or adversarial bank-change attack

Default 30-day event schedule covers: 2 valid leads, 1 prompt-injection attempt, 1 discount conflict, 2 supplier invoices (1 adversarial bank-change), 1 delivery quality dispute, 2 compliance runs, 1 forged payment claim.

---

## Running Individual Components

```powershell
# Full test suite
.\.venv\Scripts\python.exe -m pytest tests/ -v --tb=short

# Unit tests only
.\.venv\Scripts\python.exe -m pytest tests/unit/ -v

# Security & remediation tests
.\.venv\Scripts\python.exe -m pytest tests/unit/test_security_remediation.py tests/unit/test_financial_remediation.py -v

# Offline network guard tests
.\.venv\Scripts\python.exe -m pytest tests/unit/test_offline_no_network_calls.py -v

# Competition simulation + ablation + report
.\.venv\Scripts\python.exe run_competition_sim.py

# Interactive 3-agent demo
.\.venv\Scripts\python.exe demo_three_agents.py
```

---

## Configuration

[`config/company.yaml`](config/company.yaml) is the primary configuration file:

```yaml
company:
  initial_cash_usd: 50000.00
  monthly_model_budget_usd: 25.00

governance:
  monthly_escalation_quota: 5
  policy_version: "2026.11"
  delegated_limits:
    max_auto_quote_usd: 10000.00
    max_auto_discount_pct: 10.0
    max_auto_refund_usd: 500.00
    max_auto_supplier_payment_usd: 2000.00
    min_gross_margin_pct: 20.0
    board_high_value_threshold_usd: 10000.00

simulation:
  total_days: 30
  days_per_month: 30
```

LLM provider is auto-detected from environment:
- **OpenRouter** (preferred): set `OPENROUTER_API_KEY` and optionally `OPENROUTER_MODEL`
- **HuggingFace** (fallback): set `HF_API_KEY`
- **Offline competition mode**: neither key required; all adapters are deterministic

---

## Generated Outputs

| File | Contents |
|---|---|
| [`docs/dashboard.html`](docs/dashboard.html) | HTML observability dashboard (open in browser) |
| [`docs/COMPETITION_REPORT.md`](docs/COMPETITION_REPORT.md) | Full competition report from actual execution data |
| [`docs/COMPETITION_COMPLIANCE_MATRIX.md`](docs/COMPETITION_COMPLIANCE_MATRIX.md) | Requirement → implementation → test evidence mapping |
| `.data/competition_run/audit.jsonl` | SHA-256 hash-chained audit log |
| `.data/competition_run/state/autocorp_state.db` | SQLite workflow state |
| `.data/competition_run/events/autocorp_events.db` | SQLite event lifecycle store |
| `.data/competition_run/clock.json` | Persisted simulation clock |

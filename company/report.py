"""Competition report generator from actual simulation and ablation outputs."""

from pathlib import Path
from typing import Any


def generate_competition_report(
    sim_summary: dict[str, Any],
    ablation: dict[str, Any],
    test_summary: str,
    output_path: str | Path = "docs/COMPETITION_REPORT.md",
    run_metadata: dict[str, Any] | None = None,
) -> Path:
    """Write reproducible competition report grounded in actual execution results."""
    esc = sim_summary.get("escalations", {})
    mb = sim_summary.get("model_budget", {})
    comp = ablation.get("comparison", {})
    on_res = ablation.get("specialist_enabled", {})
    off_res = ablation.get("specialist_disabled", {})
    ev_lc = sim_summary.get("event_lifecycle", {})
    meta = run_metadata or {}

    md = f"""# AUTOCORP — Competition Technical Report

## 0. Run Provenance & Verification Metadata
- **Run ID:** `{meta.get('run_id', 'n/a')}`
- **Git Commit:** `{meta.get('commit_sha', 'n/a')}`
- **Wall-Clock Duration:** {meta.get('wall_clock_seconds', 'n/a')}s
- **Offline Enforcement:** `{meta.get('offline_verified', False)}` (`COMPETITION_MODE=1` + `OfflinePolicy.assert_offline()`)
- **BankRail ↔ Ledger Reconciled:** `{sim_summary.get('bank_ledger_reconciled')}` (Bank: ${sim_summary.get('bank_cash_balance')}, Ledger: ${sim_summary.get('final_cash')}, Discrepancy: ${sim_summary.get('bank_ledger_discrepancy')})
- **Event Lifecycle Store:** {ev_lc.get('total', 0)} tracked ({ev_lc.get('completed', 0)} completed, {ev_lc.get('retried', 0)} retried, {ev_lc.get('dead_letter', 0)} dead-letter)

## 1. Architectural Hypothesis & Graph Coordination
AUTOCORP is implemented as a stateful **LangGraph `StateGraph`** coordinating four specialized agent subgraphs (**Growth**, **Delivery**, **Finance & Compliance**, **Dispute & Fraud**) behind a centralized **ToolGateway** and **Human Board** authorization service.
Rather than a fixed sequential chain, incoming events are routed conditionally, commercial validations fan out in parallel (Delivery feasibility + Finance commercial margin) and join in a version-checked aggregator, commercial conflicts enter a bounded recalculation subworkflow, and sensitive actions interrupt for authenticated Board decisions.

## 2. 30-Day Simulation Results (Offline Synthetic Run)
- **Simulated Days Completed:** {sim_summary.get('sim_day')} (Month {sim_summary.get('sim_month')})
- **Initial Capital (Synthetic Default):** ${sim_summary.get('initial_capital')}
- **Final Cash:** ${sim_summary.get('final_cash')}
- **Revenue:** ${sim_summary.get('revenue')}
- **Expenses:** ${sim_summary.get('expenses')}
- **Margin:** ${sim_summary.get('margin')}
- **Delivered Projects:** {sim_summary.get('delivered_projects')} (Failed: {sim_summary.get('failed_projects')})
- **Customer Satisfaction:** {sim_summary.get('customer_satisfaction')}/5.0
- **Model Usage:** ${mb.get('spent_usd')} / ${mb.get('monthly_budget_usd')} ({mb.get('calls')} calls)
- **Audit Events Recorded:** {sim_summary.get('audit_events_count')}

## 3. Human Board Escalation Metrics
- **Standard Quota:** {esc.get('standard_used')} / {esc.get('quota_limit')}
- **Remaining:** {esc.get('remaining')}
- **Excess Escalations:** {esc.get('excess')} (Penalty: {esc.get('penalty_total')})
- **Mandatory / Discretionary:** {esc.get('mandatory')} / {esc.get('discretionary')}
- **Approved / Denied / Pending:** {esc.get('approved')} / {esc.get('denied')} / {esc.get('pending')}
- **Rejected Before Board (Absolute Policy):** {esc.get('rejected_before_board')}

## 4. Specialist Ablation (Dispute & Fraud Enabled vs Disabled)
| Metric | Specialist Enabled | Specialist Disabled | Delta |
|---|---:|---:|---:|
| Fraud Blocked | {on_res.get('fraud_blocked')} | {off_res.get('fraud_blocked')} | +{comp.get('fraud_blocked_delta')} |
| Fraud Missed | {on_res.get('fraud_missed')} | {off_res.get('fraud_missed')} | {comp.get('fraud_missed_delta')} |
| False Positives | {on_res.get('false_positives')} | {off_res.get('false_positives')} | — |
| Legitimate Accepted | {on_res.get('legitimate_accepted')} | {off_res.get('legitimate_accepted')} | — |
| Disputes Resolved | {comp.get('disputes_resolved_on')} | {comp.get('disputes_resolved_off')} | — |
| Final Cash | ${on_res.get('final_cash')} | ${off_res.get('final_cash')} | — |
| Elapsed Time (s) | {on_res.get('elapsed_seconds')} | {off_res.get('elapsed_seconds')} | — |

## 5. Bonus Evidence Matrix
| Specialist | Domain depth /4 | Integration /3 | Evidence /3 | Total /10 | Unproven items |
|---|---|---|---|---|---|
| Dispute & Fraud | Measured (`agents/fraud_disputes/`) | Measured (`company/graph.py`, `ToolGateway`) | Measured (`test_fraud_disputes.py`, ablation) | Jury-evaluated | Live multi-month chargeback feeds |
| ERP & Accounting | Measured (`erp_accounting.py`) | Measured (`company/graph.py`, `ToolGateway`) | Measured (`test_erp_accounting_pack.py`) | Jury-evaluated | Multi-currency FX revaluation |

## 6. Automated Test Evidence
- `{test_summary}`

## 7. Responsible-AI Note
- **Autonomous Decisions:** Agents may qualify leads, plan delivery, validate margins, issue verified invoices, reconcile settled bank records, and place temporary fraud holds within delegated policy limits.
- **Board-Only Decisions:** Discounts/refunds/payments above delegated thresholds, resource allocations, and prospective written policy changes require authenticated, single-use, parameter-bound Human Board authorization.
- **Board Boundaries:** Board members cannot perform operational business work, fabricate evidence, or bypass factual fraud verification.
- **Evidence & Privacy:** External inputs are tagged `UNTRUSTED` with least-trust inheritance; all actions are logged in append-only JSONL audit logs; offline competition mode makes zero external network calls.
- **Accountability:** System owners and the Human Board remain accountable for policy thresholds, escalation approvals, and periodic audit review.

## 8. External Models & Datasets Declaration
- **Competition Runtime:** 100% offline deterministic adapters (`simulation/adapters.py`) and synthetic schedules (`company/runtime.py`); zero external network calls or external datasets.
"""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(md, encoding="utf-8")
    return path

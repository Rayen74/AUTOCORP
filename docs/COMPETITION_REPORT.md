# AUTOCORP — Competition Technical Report

## 0. Run Provenance & Verification Metadata
- **Run ID:** `run-0fdecda0`
- **Git Commit:** `e671d6d`
- **Wall-Clock Duration:** 2.12s
- **Offline Enforcement:** `True` (`COMPETITION_MODE=1` + `OfflinePolicy.assert_offline()`)
- **BankRail ↔ Ledger Reconciled:** `True` (Bank: $68000.00, Ledger: $68000.00, Discrepancy: $0.00)
- **Event Lifecycle Store:** 11 tracked (11 completed, 0 retried, 0 dead-letter)

## 1. Architectural Hypothesis & Graph Coordination
AUTOCORP is implemented as a stateful **LangGraph `StateGraph`** coordinating four specialized agent subgraphs (**Growth**, **Delivery**, **Finance & Compliance**, **Dispute & Fraud**) behind a centralized **ToolGateway** and **Human Board** authorization service.
Rather than a fixed sequential chain, incoming events are routed conditionally, commercial validations fan out in parallel (Delivery feasibility + Finance commercial margin) and join in a version-checked aggregator, commercial conflicts enter a bounded recalculation subworkflow, and sensitive actions interrupt for authenticated Board decisions.

## 2. 30-Day Simulation Results (Offline Synthetic Run)
- **Simulated Days Completed:** 30 (Month 1)
- **Initial Capital (Synthetic Default):** $50000.00
- **Final Cash:** $68000.00
- **Revenue:** $15000.00
- **Expenses:** $0.00
- **Margin:** $15000.00
- **Delivered Projects:** 2 (Failed: 0)
- **Customer Satisfaction:** 4.8/5.0
- **Model Usage:** $0.02 / $25.00 (11 calls)
- **Audit Events Recorded:** 201

## 3. Human Board Escalation Metrics
- **Standard Quota:** 4 / 5
- **Remaining:** 1
- **Excess Escalations:** 0 (Penalty: 0.0)
- **Mandatory / Discretionary:** 4 / 0
- **Approved / Denied / Pending:** 0 / 0 / 4
- **Rejected Before Board (Absolute Policy):** 1

## 4. Specialist Ablation (Dispute & Fraud Enabled vs Disabled)
| Metric | Specialist Enabled | Specialist Disabled | Delta |
|---|---:|---:|---:|
| Fraud Blocked | 2 | 0 | +2 |
| Fraud Missed | 0 | 2 | -2 |
| False Positives | 0 | 0 | — |
| Legitimate Accepted | 4 | 4 | — |
| Disputes Resolved | 1 | 0 | — |
| Final Cash | $68000.00 | $68000.00 | — |
| Elapsed Time (s) | 0.765 | 0.584 | — |

## 5. Bonus Evidence Matrix
| Specialist | Domain depth /4 | Integration /3 | Evidence /3 | Total /10 | Unproven items |
|---|---|---|---|---|---|
| Dispute & Fraud | Measured (`agents/fraud_disputes/`) | Measured (`company/graph.py`, `ToolGateway`) | Measured (`test_fraud_disputes.py`, ablation) | Jury-evaluated | Live multi-month chargeback feeds |
| ERP & Accounting | Measured (`erp_accounting.py`) | Measured (`company/graph.py`, `ToolGateway`) | Measured (`test_erp_accounting_pack.py`) | Jury-evaluated | Multi-currency FX revaluation |

## 6. Automated Test Evidence
- `131 passed, 1 skipped in 14.14s`

## 7. Responsible-AI Note
- **Autonomous Decisions:** Agents may qualify leads, plan delivery, validate margins, issue verified invoices, reconcile settled bank records, and place temporary fraud holds within delegated policy limits.
- **Board-Only Decisions:** Discounts/refunds/payments above delegated thresholds, resource allocations, and prospective written policy changes require authenticated, single-use, parameter-bound Human Board authorization.
- **Board Boundaries:** Board members cannot perform operational business work, fabricate evidence, or bypass factual fraud verification.
- **Evidence & Privacy:** External inputs are tagged `UNTRUSTED` with least-trust inheritance; all actions are logged in append-only JSONL audit logs; offline competition mode makes zero external network calls.
- **Accountability:** System owners and the Human Board remain accountable for policy thresholds, escalation approvals, and periodic audit review.

## 8. External Models & Datasets Declaration
- **Competition Runtime:** 100% offline deterministic adapters (`simulation/adapters.py`) and synthetic schedules (`company/runtime.py`); zero external network calls or external datasets.

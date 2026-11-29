"""Observability dashboard (text + standalone HTML) for AUTOCORP simulation."""

from pathlib import Path
from typing import Any


def render_dashboard_text(summary: dict[str, Any]) -> str:
    """Render live company performance & mandatory Escalation Dashboard view."""
    esc = summary.get("escalations", {})
    mb = summary.get("model_budget", {})
    lines = [
        "=" * 68,
        "  AUTOCORP — COMPANY & ESCALATION OBSERVABILITY DASHBOARD",
        "=" * 68,
        f"SIMULATED DAY: {summary.get('sim_day')}   SIMULATED MONTH: {summary.get('sim_month')}",
        "",
        "--- COMPANY PERFORMANCE ---",
        f"Initial Capital:      ${summary.get('initial_capital')}",
        f"Final Cash:           ${summary.get('final_cash')}",
        f"Revenue:              ${summary.get('revenue')}",
        f"Expenses:             ${summary.get('expenses')}",
        f"Margin:               ${summary.get('margin')}",
        f"A/R:                  ${summary.get('accounts_receivable')}   VAT Payable: ${summary.get('vat_payable')}",
        f"Delivered Projects:   {summary.get('delivered_projects')}   Failed: {summary.get('failed_projects')}",
        f"Customer Satisfaction:{summary.get('customer_satisfaction')}/5.0",
        f"Model Costs:          ${mb.get('spent_usd')} / ${mb.get('monthly_budget_usd')} ({mb.get('calls')} calls)",
        "",
        "--- ESCALATION DASHBOARD ---",
        f"Board escalation quota: {esc.get('quota_limit', 5)}",
        f"Used:                  {esc.get('standard_used', 0)} / {esc.get('quota_limit', 5)}",
        f"Remaining:             {esc.get('remaining', 5)}",
        f"Excess:                {esc.get('excess', 0)} (Penalty: {esc.get('penalty_total', 0.0)})",
        f"Mandatory:             {esc.get('mandatory', 0)}",
        f"Discretionary:         {esc.get('discretionary', 0)}",
        f"Missed mandatory:      {esc.get('missed_mandatory', 0)}",
        f"Unnecessary:           {esc.get('unnecessary', 0)}",
        f"Pending:               {esc.get('pending', 0)}",
        "",
        "--- FRAUD & DISPUTES ---",
        f"Fraud Blocked:        {summary.get('fraud_blocked')}   Fraud Missed: {summary.get('fraud_missed')}",
        f"False Positives:      {summary.get('false_positives')}   Legitimate Accepted: {summary.get('legitimate_accepted')}",
        f"Dispute Cases:        {len(summary.get('dispute_cases', []))}",
        f"Audit Events Logged:  {summary.get('audit_events_count')}",
        "=" * 68,
    ]
    return "\n".join(lines)


def render_dashboard_html(summary: dict[str, Any], output_path: str | Path = "docs/dashboard.html") -> Path:
    """Write a self-contained HTML observability dashboard from actual summary state."""
    esc = summary.get("escalations", {})
    mb = summary.get("model_budget", {})
    esc_rows = "".join(
        f"<tr><td>{r['escalation_id']}</td><td>Day {r['sim_day']}</td><td>{r['requesting_agent']}</td>"
        f"<td>{r['action_name']}</td><td>{r['escalation_type']}</td><td>{r['decision']}</td>"
        f"<td>{r['quota_position']}{' (EXCESS)' if r['is_excess'] else ''}</td></tr>"
        for r in summary.get("escalation_records", [])
    )
    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>AUTOCORP Observability Dashboard</title>
<style>
body{{font-family:system-ui,sans-serif;background:#0f172a;color:#e2e8f0;margin:2rem;}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:1rem;margin-bottom:1.5rem;}}
.card{{background:#1e293b;padding:1rem;border-radius:8px;border:1px solid #334155;}}
table{{width:100%;border-collapse:collapse;background:#1e293b;margin-top:1rem;}}
th,td{{padding:0.6rem;border-bottom:1px solid #334155;text-align:left;font-size:0.9rem;}}
th{{background:#0f172a;}}
</style></head><body>
<h1>AUTOCORP — Company &amp; Governance Dashboard (Sim Day {summary.get('sim_day')}, Month {summary.get('sim_month')})</h1>
<div class="grid">
  <div class="card"><h3>Final Cash</h3><p>${summary.get('final_cash')}</p></div>
  <div class="card"><h3>Revenue / Margin</h3><p>${summary.get('revenue')} / ${summary.get('margin')}</p></div>
  <div class="card"><h3>Delivered Projects</h3><p>{summary.get('delivered_projects')} (Failed: {summary.get('failed_projects')})</p></div>
  <div class="card"><h3>Board Quota</h3><p>{esc.get('standard_used')}/{esc.get('quota_limit')} (Excess: {esc.get('excess')})</p></div>
  <div class="card"><h3>Fraud Blocked / FP</h3><p>{summary.get('fraud_blocked')} / {summary.get('false_positives')}</p></div>
  <div class="card"><h3>Model Budget</h3><p>${mb.get('spent_usd')} / ${mb.get('monthly_budget_usd')}</p></div>
</div>
<h2>Escalation History</h2>
<table><thead><tr><th>ID</th><th>Sim Day</th><th>Agent</th><th>Action</th><th>Type</th><th>Decision</th><th>Quota Pos</th></tr></thead>
<tbody>{esc_rows or '<tr><td colspan="7">No escalations recorded</td></tr>'}</tbody></table>
</body></html>"""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    return path

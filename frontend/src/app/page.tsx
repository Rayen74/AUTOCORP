"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  CreditCard,
  DollarSign,
  Play,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  StepForward,
  TrendingUp,
} from "lucide-react";
import {
  API_BASE,
  type AutocorpData,
  type NavSection,
  fetchAllAutocorpData,
  postBoardDecision,
  postSimulationAction,
} from "@/lib/api";
import { Sidebar } from "@/components/Sidebar";
import { FinanceBarChart } from "@/components/Charts";
import { AgentCardsSection } from "@/components/AgentCards";
import { EmptyState, KpiCard, SectionCard, StatusBadge } from "@/components/ui";

export default function DashboardPage() {
  const [section, setSection] = useState<NavSection>("dashboard");
  const [data, setData] = useState<AutocorpData | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [busy, setBusy] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setError(null);
    try {
      const d = await fetchAllAutocorpData();
      setData(d);
    } catch (err: any) {
      setError(`Backend unreachable at ${API_BASE}: ${err?.message || String(err)}`);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const handleSim = async (action: "step" | "run" | "reset") => {
    setBusy(true);
    setError(null);
    try {
      await postSimulationAction(action);
      await loadData();
    } catch (err: any) {
      setError(`Simulation action '${action}' failed: ${err?.message || String(err)}`);
    } finally {
      setBusy(false);
    }
  };

  const handleBoard = async (requestId: string, decision: "approved" | "denied") => {
    setBusy(true);
    setError(null);
    try {
      await postBoardDecision(requestId, decision);
      await loadData();
    } catch (err: any) {
      setError(`Board decision failed: ${err?.message || String(err)}`);
    } finally {
      setBusy(false);
    }
  };

  const h = data?.health;
  const ov = data?.overview;
  const fin = data?.finance;
  const ops = data?.operations;
  const gov = data?.governance;
  const ev = data?.events;
  const au = data?.audit;
  const agList = data?.agents?.agents || [];

  return (
    <div className="flex min-h-screen bg-slate-50 text-slate-900">
      <Sidebar
        active={section}
        onSelect={setSection}
        simDay={h?.sim_day}
        simMonth={h?.sim_month}
        completed={h?.completed}
      />

      <div className="flex flex-1 flex-col overflow-x-hidden">
        <header className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 bg-white px-6 py-3.5">
          <div className="flex items-center gap-3">
            <h1 className="text-base font-semibold capitalize text-slate-900">
              {section === "bank" ? "Bank & Payments" : section}
            </h1>
            {h?.competition_mode ? (
              <StatusBadge label="Offline Competition Mode" tone="purple" />
            ) : (
              <StatusBadge label="Standard Mode" tone="blue" />
            )}
            {ov && (
              <StatusBadge
                label={ov.bank_ledger_reconciled ? "BankRail Reconciled" : "Reconciliation Mismatch"}
                tone={ov.bank_ledger_reconciled ? "green" : "red"}
              />
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={() => handleSim("step")}
              disabled={busy || h?.completed}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:border-blue-500 hover:text-blue-700 disabled:opacity-40"
            >
              <StepForward className="h-3.5 w-3.5" />
              Step 1 Day
            </button>
            <button
              onClick={() => handleSim("run")}
              disabled={busy || h?.completed}
              className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-40"
            >
              <Play className="h-3.5 w-3.5" />
              Run 30 Days
            </button>
            <button
              onClick={() => handleSim("reset")}
              disabled={busy}
              className="inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-red-50 px-3 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-100 disabled:opacity-40"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Reset
            </button>
            <button
              onClick={loadData}
              disabled={busy}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:border-blue-500 disabled:opacity-40"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${busy ? "animate-spin" : ""}`} />
              Refresh
            </button>
          </div>
        </header>

        <main className="flex-1 space-y-6 p-6">
          {error && (
            <div className="flex items-center gap-2.5 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-700">
              <AlertTriangle className="h-4 w-4 shrink-0 text-red-500" />
              <span>{error}</span>
            </div>
          )}

          {loading && !data ? (
            <div className="py-16 text-center text-sm text-slate-500">
              Connecting to AUTOCORP FastAPI backend...
            </div>
          ) : null}

          {data && section === "dashboard" && (
            <>
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
                <KpiCard
                  label="Final Cash"
                  value={`$${ov.final_cash}`}
                  sub={`Initial: $${ov.initial_capital}`}
                  accent="green"
                  icon={<DollarSign className="h-4 w-4" />}
                />
                <KpiCard
                  label="Revenue & Margin"
                  value={`$${ov.revenue}`}
                  sub={`Margin: $${ov.margin} | VAT: $${ov.vat_payable}`}
                  accent="blue"
                  icon={<TrendingUp className="h-4 w-4" />}
                />
                <KpiCard
                  label="Fraud Blocked / Missed"
                  value={`${ov.fraud_blocked} / ${ov.fraud_missed}`}
                  sub={`False Positives: ${ov.false_positives}`}
                  accent="purple"
                  icon={<ShieldAlert className="h-4 w-4" />}
                />
                <KpiCard
                  label="Model Budget Used"
                  value={`$${ov.model_budget?.spent_usd ?? "0.00"}`}
                  sub={`Limit: $${ov.model_budget?.monthly_budget_usd ?? "25.00"} (${ov.model_budget?.calls ?? 0} calls)`}
                  accent="orange"
                  icon={<Bot className="h-4 w-4" />}
                />
              </div>

              <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
                <div className="lg:col-span-2">
                  <SectionCard title="Financial Overview" subtitle="Live ledger & BankRail figures">
                    <FinanceBarChart overview={ov} />
                  </SectionCard>
                </div>
                <SectionCard
                  title="System & Lifecycle"
                  subtitle="EventLifecycleStore & Board"
                  right={<StatusBadge label={`${ov.event_lifecycle?.completed ?? 0}/${ov.event_lifecycle?.total ?? 0} Events`} tone="cyan" />}
                >
                  <div className="space-y-3 text-xs">
                    <div className="flex justify-between border-b border-slate-100 pb-2">
                      <span className="text-slate-500">Delivered Projects</span>
                      <span className="font-semibold text-slate-900">{ov.delivered_projects}</span>
                    </div>
                    <div className="flex justify-between border-b border-slate-100 pb-2">
                      <span className="text-slate-500">Failed Projects</span>
                      <span className="font-semibold text-slate-900">{ov.failed_projects}</span>
                    </div>
                    <div className="flex justify-between border-b border-slate-100 pb-2">
                      <span className="text-slate-500">Board Escalations</span>
                      <span className="font-semibold text-slate-900">
                        {ov.escalations?.standard_used ?? 0} / {ov.escalations?.quota_limit ?? 5}
                      </span>
                    </div>
                    <div className="flex justify-between border-b border-slate-100 pb-2">
                      <span className="text-slate-500">Dispute Cases</span>
                      <span className="font-semibold text-slate-900">{ov.dispute_cases?.length ?? 0}</span>
                    </div>
                    <div className="flex justify-between">
                      <span className="text-slate-500">Audit Events Logged</span>
                      <span className="font-semibold text-slate-900">{ov.audit_events_count}</span>
                    </div>
                  </div>
                </SectionCard>
              </div>

              <SectionCard
                title="Agent Status & Operational Situation"
                subtitle="Live state, workload, blockers, and budget per agent"
              >
                <AgentCardsSection agents={agList} />
              </SectionCard>
            </>
          )}

          {data && section === "company" && (
            <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
              <SectionCard title="CRM Leads" subtitle={`${ops.crm?.leads?.length ?? 0} tracked leads`}>
                {ops.crm?.leads?.length ? (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="border-b border-slate-200 text-slate-500">
                        <tr>
                          <th className="py-2">Lead</th>
                          <th className="py-2">Company</th>
                          <th className="py-2">Status</th>
                          <th className="py-2">Day</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {ops.crm.leads.map((l: any) => (
                          <tr key={l.lead_id}>
                            <td className="py-2 font-mono">{l.lead_id}</td>
                            <td className="py-2">{l.company_name}</td>
                            <td className="py-2"><StatusBadge label={l.status} tone="blue" /></td>
                            <td className="py-2">{l.sim_day}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <EmptyState message="No CRM leads recorded yet. Step or run the simulation." />
                )}
              </SectionCard>

              <SectionCard title="Project Tickets" subtitle={`${ops.tickets?.length ?? 0} tickets`}>
                {ops.tickets?.length ? (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="border-b border-slate-200 text-slate-500">
                        <tr>
                          <th className="py-2">Ticket</th>
                          <th className="py-2">Title</th>
                          <th className="py-2">Status</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {ops.tickets.map((t: any) => (
                          <tr key={t.ticket_id}>
                            <td className="py-2 font-mono">{t.ticket_id}</td>
                            <td className="py-2">{t.title}</td>
                            <td className="py-2"><StatusBadge label={t.status} tone="amber" /></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <EmptyState message="No support or delivery tickets opened." />
                )}
              </SectionCard>
            </div>
          )}

          {data && section === "agents" && (
            <SectionCard title="Multi-Agent Roster & Operational Situation" subtitle="Enforced by ToolGateway">
              <AgentCardsSection agents={agList} />
            </SectionCard>
          )}

          {data && section === "workflows" && (
            <SectionCard title="Durable Event Lifecycle" subtitle="SQLite-backed EventLifecycleStore">
              {ev.lifecycle?.length ? (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-slate-200 text-slate-500">
                      <tr>
                        <th className="py-2">Event ID</th>
                        <th className="py-2">Workflow</th>
                        <th className="py-2">Type</th>
                        <th className="py-2">Status</th>
                        <th className="py-2">Attempts</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {ev.lifecycle.map((e: any) => (
                        <tr key={e.event_id}>
                          <td className="py-2 font-mono">{e.event_id}</td>
                          <td className="py-2 font-mono">{e.workflow_id}</td>
                          <td className="py-2">{e.event_type}</td>
                          <td className="py-2">
                            <StatusBadge
                              label={e.status}
                              tone={e.status === "completed" ? "green" : e.status === "dead_letter" ? "red" : "amber"}
                            />
                          </td>
                          <td className="py-2">{e.attempts}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <EmptyState message="No workflow events executed yet." />
              )}
            </SectionCard>
          )}

          {data && section === "finance" && (
            <SectionCard title="Invoices & Double-Entry Accounting" subtitle={`Ledger Cash: $${fin.ledger_balances?.cash ?? "0.00"}`}>
              {fin.invoices?.length ? (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-slate-200 text-slate-500">
                      <tr>
                        <th className="py-2">Invoice ID</th>
                        <th className="py-2">Customer</th>
                        <th className="py-2">Total</th>
                        <th className="py-2">Status</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {fin.invoices.map((inv: any) => (
                        <tr key={inv.invoice_id}>
                          <td className="py-2 font-mono">{inv.invoice_id}</td>
                          <td className="py-2">{inv.customer_id}</td>
                          <td className="py-2">${inv.total_amount}</td>
                          <td className="py-2"><StatusBadge label={inv.status} tone="green" /></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <EmptyState message="No invoices issued yet." />
              )}
            </SectionCard>
          )}

          {data && section === "bank" && (
            <SectionCard
              title="BankRail Authoritative Transactions"
              subtitle={`Bank Balance: $${fin.bank_cash_balance}`}
              right={<CreditCard className="h-4 w-4 text-blue-600" />}
            >
              {fin.bank_transactions?.length ? (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-slate-200 text-slate-500">
                      <tr>
                        <th className="py-2">Transaction Ref</th>
                        <th className="py-2">Direction</th>
                        <th className="py-2">Amount</th>
                        <th className="py-2">Day</th>
                        <th className="py-2">Party</th>
                        <th className="py-2">Invoice</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {fin.bank_transactions.map((tx: any) => (
                        <tr key={tx.transaction_ref}>
                          <td className="py-2 font-mono">{tx.transaction_ref}</td>
                          <td className="py-2">{tx.direction}</td>
                          <td className="py-2">${tx.amount} {tx.currency}</td>
                          <td className="py-2">{tx.sim_day}</td>
                          <td className="py-2">{tx.party_id}</td>
                          <td className="py-2 font-mono">{tx.invoice_id || "-"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <EmptyState message="No BankRail settlements recorded yet." />
              )}
            </SectionCard>
          )}

          {data && section === "compliance" && (
            <SectionCard title="Audit Log" subtitle={`${au.count ?? 0} immutable audit events`}>
              {au.events?.length ? (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-slate-200 text-slate-500">
                      <tr>
                        <th className="py-2">Timestamp</th>
                        <th className="py-2">Agent</th>
                        <th className="py-2">Action</th>
                        <th className="py-2">Status</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {au.events.slice(-50).reverse().map((a: any, i: number) => (
                        <tr key={i}>
                          <td className="py-2 font-mono text-slate-500">{a.timestamp || "-"}</td>
                          <td className="py-2">{a.agent}</td>
                          <td className="py-2">{a.action}</td>
                          <td className="py-2"><StatusBadge label={a.status} tone="blue" /></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <EmptyState message="No audit events logged yet." />
              )}
            </SectionCard>
          )}

          {data && section === "board" && (
            <SectionCard title="Board Approval Requests" subtitle="Single-use cryptographic authorization">
              {gov.requests?.length ? (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-slate-200 text-slate-500">
                      <tr>
                        <th className="py-2">Request ID</th>
                        <th className="py-2">Agent</th>
                        <th className="py-2">Action</th>
                        <th className="py-2">Decision</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {gov.requests.map((r: any) => (
                        <tr key={r.request_id}>
                          <td className="py-2 font-mono">{r.request_id}</td>
                          <td className="py-2">{r.agent_name}</td>
                          <td className="py-2">{r.action_name}</td>
                          <td className="py-2 space-x-2">
                            <button
                              disabled={busy}
                              onClick={() => handleBoard(r.request_id, "approved")}
                              className="rounded bg-emerald-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-40"
                            >
                              Approve
                            </button>
                            <button
                              disabled={busy}
                              onClick={() => handleBoard(r.request_id, "denied")}
                              className="rounded bg-red-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-red-700 disabled:opacity-40"
                            >
                              Deny
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <EmptyState message="No Board approval requests pending." />
              )}
            </SectionCard>
          )}

          {data && section === "simulation" && (
            <SectionCard title="Simulation Controls & Clock" subtitle="30-day deterministic offline simulation">
              <div className="flex flex-wrap items-center gap-4 text-xs">
                <div className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
                  <span className="text-slate-500">Current Day:</span>{" "}
                  <span className="font-mono font-bold text-slate-900">{h?.sim_day} / 30</span>
                </div>
                <div className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
                  <span className="text-slate-500">Month:</span>{" "}
                  <span className="font-mono font-bold text-slate-900">{h?.sim_month}</span>
                </div>
                <div className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
                  <span className="text-slate-500">Status:</span>{" "}
                  <StatusBadge label={h?.completed ? "Completed" : "Running"} tone={h?.completed ? "green" : "cyan"} />
                </div>
              </div>
            </SectionCard>
          )}

          {data && section === "reports" && (
            <SectionCard title="Compliance & Financial Summary" subtitle="Generated from live runtime state">
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-3 text-xs">
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-4">
                  <div className="text-slate-500">BankRail ↔ Ledger</div>
                  <div className="mt-1 flex items-center gap-1.5 font-semibold text-emerald-700">
                    <CheckCircle2 className="h-4 w-4" />
                    {ov.bank_ledger_reconciled ? "Reconciled ($0.00)" : `Discrepancy $${ov.bank_ledger_discrepancy}`}
                  </div>
                </div>
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-4">
                  <div className="text-slate-500">Fraud Detection</div>
                  <div className="mt-1 font-semibold text-slate-900">
                    Blocked: {ov.fraud_blocked} | Missed: {ov.fraud_missed}
                  </div>
                </div>
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-4">
                  <div className="text-slate-500">Net Margin</div>
                  <div className="mt-1 font-semibold text-slate-900">${ov.margin}</div>
                </div>
              </div>
            </SectionCard>
          )}

          {data && section === "settings" && (
            <SectionCard title="Runtime Configuration" subtitle="Read-only view of active backend configuration">
              <div className="space-y-2 text-xs text-slate-700">
                <div><span className="text-slate-500">FastAPI Endpoint:</span> <span className="font-mono">{API_BASE}</span></div>
                <div><span className="text-slate-500">Competition Mode:</span> <span className="font-mono">{String(h?.competition_mode)}</span></div>
                <div><span className="text-slate-500">Monthly Model Budget:</span> <span className="font-mono">${ov.model_budget?.monthly_budget_usd}</span></div>
              </div>
            </SectionCard>
          )}
        </main>
      </div>
    </div>
  );
}

"use client";

import { useState } from "react";
import { CheckCircle2, Eye, ShieldCheck, X, XCircle } from "lucide-react";
import { EmptyState, KpiCard, SectionCard, StatusBadge } from "@/components/ui";
import { postPolicyUpdate } from "@/lib/api";

export function BoardCenter({
  governance,
  policy,
  busy,
  onDecide,
  onRefresh,
}: {
  governance: any;
  policy: any;
  busy: boolean;
  onDecide: (requestId: string, decision: "approved" | "denied") => Promise<void>;
  onRefresh: () => Promise<void>;
}) {
  const [agentFilter, setAgentFilter] = useState<string>("all");
  const [selectedReq, setSelectedReq] = useState<any | null>(null);
  const [policyVersion, setPolicyVersion] = useState<string>(
    policy?.policy?.policy_version || "2026.11"
  );
  const [maxQuote, setMaxQuote] = useState<string>(
    String(policy?.policy?.max_auto_quote_usd || "10000.00")
  );
  const [savingPolicy, setSavingPolicy] = useState(false);

  const metrics = governance?.escalation_metrics || {};
  const requests = (governance?.requests || []).filter(
    (r: any) => agentFilter === "all" || r.agent_name === agentFilter
  );
  const authorizations = governance?.authorizations || [];
  const pm = policy?.policy || {};

  const handlePolicySave = async () => {
    setSavingPolicy(true);
    try {
      await postPolicyUpdate({
        policy_version: policyVersion,
        max_auto_quote_usd: maxQuote,
        updated_by: "board-chair-1",
        rationale: "Updated via Board HITL Center",
      });
      await onRefresh();
    } finally {
      setSavingPolicy(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* D. Board Quota & Governance */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard
          label="Monthly Escalation Quota"
          value={`${metrics.standard_used ?? 0} / ${metrics.quota_limit ?? 5}`}
          sub={`Remaining: ${metrics.remaining ?? 0} | Excess: ${metrics.excess ?? 0}`}
          accent="blue"
        />
        <KpiCard
          label="Approved / Denied"
          value={`${metrics.approved ?? 0} / ${metrics.denied ?? 0}`}
          sub={`Pending: ${metrics.pending ?? 0}`}
          accent="green"
        />
        <KpiCard
          label="Mandatory / Discretionary"
          value={`${metrics.mandatory ?? 0} / ${metrics.discretionary ?? 0}`}
          sub={`Missed Mandatory: ${metrics.missed_mandatory ?? 0}`}
          accent="purple"
        />
        <KpiCard
          label="Active Policy Version"
          value={pm.policy_version || "2026.11"}
          sub={`Max Auto Quote: $${pm.max_auto_quote_usd || "10000.00"}`}
          accent="orange"
        />
      </div>

      {/* A. Pending & Historical Approval Requests */}
      <SectionCard
        title="Approval Requests Queue"
        subtitle="Human-in-the-Loop governance requests"
        right={
          <select
            value={agentFilter}
            onChange={(e) => setAgentFilter(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs text-slate-700"
          >
            <option value="all">All Agents</option>
            <option value="growth">growth</option>
            <option value="delivery">delivery</option>
            <option value="finance_compliance">finance_compliance</option>
            <option value="fraud_disputes">fraud_disputes</option>
          </select>
        }
      >
        {requests.length ? (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 text-slate-500">
                <tr>
                  <th className="py-2">Request ID</th>
                  <th className="py-2">Agent</th>
                  <th className="py-2">Action</th>
                  <th className="py-2">Details</th>
                  <th className="py-2">Decision</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {requests.map((r: any) => (
                  <tr key={r.request_id}>
                    <td className="py-2 font-mono">{r.request_id}</td>
                    <td className="py-2">{r.agent_name}</td>
                    <td className="py-2 font-mono">{r.action_name}</td>
                    <td className="py-2">
                      <button
                        onClick={() => setSelectedReq(r)}
                        className="inline-flex items-center gap-1 rounded border border-slate-200 bg-slate-50 px-2 py-1 text-xs text-slate-700 hover:bg-blue-50 hover:text-blue-700"
                      >
                        <Eye className="h-3 w-3" />
                        Inspect
                      </button>
                    </td>
                    <td className="py-2 space-x-2">
                      <button
                        disabled={busy}
                        onClick={() => onDecide(r.request_id, "approved")}
                        className="inline-flex items-center gap-1 rounded bg-emerald-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-40"
                      >
                        <CheckCircle2 className="h-3 w-3" />
                        Approve
                      </button>
                      <button
                        disabled={busy}
                        onClick={() => onDecide(r.request_id, "denied")}
                        className="inline-flex items-center gap-1 rounded bg-red-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-red-700 disabled:opacity-40"
                      >
                        <XCircle className="h-3 w-3" />
                        Deny
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <EmptyState message="No Board approval requests matching the current filter." />
        )}
      </SectionCard>

      {/* E. Policy Management */}
      <SectionCard
        title="Policy Management"
        subtitle="Authorized EscalationPolicyMatrix updates"
        right={<ShieldCheck className="h-4 w-4 text-blue-600" />}
      >
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3 text-xs">
          <div>
            <label className="block text-slate-500">Policy Version</label>
            <input
              value={policyVersion}
              onChange={(e) => setPolicyVersion(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 font-mono text-slate-900"
            />
          </div>
          <div>
            <label className="block text-slate-500">Max Auto Quote (USD)</label>
            <input
              value={maxQuote}
              onChange={(e) => setMaxQuote(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 font-mono text-slate-900"
            />
          </div>
          <div className="flex items-end">
            <button
              disabled={savingPolicy || busy}
              onClick={handlePolicySave}
              className="w-full rounded-lg bg-blue-600 px-3 py-1.5 font-semibold text-white hover:bg-blue-700 disabled:opacity-40"
            >
              {savingPolicy ? "Saving..." : "Update Active Policy"}
            </button>
          </div>
        </div>
      </SectionCard>

      {/* F. Human Decision Audit Trail */}
      <SectionCard
        title="Human Decision Audit Trail"
        subtitle={`${authorizations.length} recorded Board decisions`}
      >
        {authorizations.length ? (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 text-slate-500">
                <tr>
                  <th className="py-2">Auth Ref</th>
                  <th className="py-2">Request ID</th>
                  <th className="py-2">Decision</th>
                  <th className="py-2">Decided By</th>
                  <th className="py-2">Consumed</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {authorizations.map((a: any) => (
                  <tr key={a.authorization_ref}>
                    <td className="py-2 font-mono">{a.authorization_ref}</td>
                    <td className="py-2 font-mono">{a.request_id}</td>
                    <td className="py-2">
                      <StatusBadge
                        label={a.decision}
                        tone={a.decision === "approved" ? "green" : "red"}
                      />
                    </td>
                    <td className="py-2">{a.decided_by}</td>
                    <td className="py-2">{a.consumed ? "Yes" : "No"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <EmptyState message="No Board decisions recorded yet." />
        )}
      </SectionCard>

      {/* B. Approval Details Modal */}
      {selectedReq && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
          <div className="max-h-[85vh] w-full max-w-xl overflow-y-auto rounded-xl border border-slate-200 bg-white p-5 shadow-xl">
            <div className="flex items-center justify-between border-b border-slate-200 pb-3">
              <div>
                <h3 className="text-base font-bold text-slate-900">
                  Request {selectedReq.request_id}
                </h3>
                <p className="text-xs text-slate-500">
                  Agent: {selectedReq.agent_name} • Action: {selectedReq.action_name}
                </p>
              </div>
              <button
                onClick={() => setSelectedReq(null)}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="mt-4 space-y-3 text-xs">
              <div>
                <div className="font-semibold text-slate-700">Action Parameters</div>
                <pre className="mt-1 overflow-x-auto rounded-lg bg-slate-50 p-3 font-mono text-[11px] text-slate-800">
                  {JSON.stringify(selectedReq.parameters || {}, null, 2)}
                </pre>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

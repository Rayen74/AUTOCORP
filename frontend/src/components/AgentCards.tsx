"use client";

import { useState } from "react";
import { Bot, Eye, X } from "lucide-react";
import { StatusBadge } from "@/components/ui";

function statusTone(status: string): "green" | "neutral" | "amber" | "red" {
  if (status === "Active" || status === "Completed") return "green";
  if (status === "Waiting") return "amber";
  if (status === "Blocked" || status === "Failed") return "red";
  return "neutral";
}

export function AgentCardsSection({ agents }: { agents: any[] }) {
  const [selected, setSelected] = useState<any | null>(null);

  return (
    <>
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {(agents || []).map((ag) => (
          <div
            key={ag.id}
            className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-4 shadow-sm"
          >
            <div>
              <div className="flex items-start justify-between gap-2 border-b border-slate-100 pb-3">
                <div className="flex items-center gap-2.5">
                  <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-blue-50 text-blue-600 ring-1 ring-blue-200">
                    <Bot className="h-4 w-4" />
                  </div>
                  <div>
                    <div className="text-sm font-bold text-slate-900">{ag.name}</div>
                    <div className="text-[11px] text-slate-500">{ag.role}</div>
                  </div>
                </div>
                <StatusBadge label={ag.status} tone={statusTone(ag.status)} />
              </div>

              <dl className="mt-3 space-y-1.5 text-xs">
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500">Current Task</dt>
                  <dd className="font-mono font-medium text-slate-900">{ag.current_task}</dd>
                </div>
                <div>
                  <dt className="text-slate-500">Current Situation</dt>
                  <dd className="mt-0.5 text-slate-700">{ag.current_situation}</dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500">Last Action</dt>
                  <dd className="font-mono text-slate-800">{ag.last_action}</dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500">Assigned Workload</dt>
                  <dd className="font-semibold text-slate-900">{ag.assigned_workload} pending</dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500">Blockers</dt>
                  <dd className={ag.blockers !== "None" ? "font-semibold text-red-600" : "text-slate-600"}>
                    {ag.blockers}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Next Step</dt>
                  <dd className="mt-0.5 text-slate-700">{ag.next_step}</dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500">Model Budget</dt>
                  <dd className="font-mono font-semibold text-slate-900">${ag.resource_consumption_usd}</dd>
                </div>
              </dl>
            </div>

            <div className="mt-4 border-t border-slate-100 pt-3">
              <button
                onClick={() => setSelected(ag)}
                className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:border-blue-400 hover:bg-blue-50 hover:text-blue-700"
              >
                <Eye className="h-3.5 w-3.5" />
                View Details
              </button>
            </div>
          </div>
        ))}
      </div>

      {selected && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
          <div className="max-h-[85vh] w-full max-w-2xl overflow-y-auto rounded-xl border border-slate-200 bg-white p-5 shadow-xl">
            <div className="flex items-center justify-between border-b border-slate-200 pb-3">
              <div>
                <h3 className="text-base font-bold text-slate-900">{selected.name}</h3>
                <p className="text-xs text-slate-500">{selected.role}</p>
              </div>
              <button
                onClick={() => setSelected(null)}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="mt-4 space-y-4 text-xs">
              <div>
                <div className="font-semibold text-slate-700">Tools Used ({selected.tools_used?.length ?? 0})</div>
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  {(selected.tools_used || []).length ? (
                    selected.tools_used.map((t: string) => (
                      <span key={t} className="rounded bg-slate-100 px-2 py-0.5 font-mono text-slate-700">
                        {t}
                      </span>
                    ))
                  ) : (
                    <span className="text-slate-400">No tools invoked yet.</span>
                  )}
                </div>
              </div>

              <div>
                <div className="font-semibold text-slate-700">Recent Activity History ({selected.history?.length ?? 0})</div>
                <div className="mt-1.5 max-h-60 overflow-y-auto rounded-lg border border-slate-200">
                  {(selected.history || []).length ? (
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-50 text-slate-500">
                        <tr>
                          <th className="px-3 py-2">Action</th>
                          <th className="px-3 py-2">Status</th>
                          <th className="px-3 py-2">Timestamp</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {selected.history.map((h: any, idx: number) => (
                          <tr key={idx}>
                            <td className="px-3 py-1.5 font-mono">{h.action}</td>
                            <td className="px-3 py-1.5">{h.status}</td>
                            <td className="px-3 py-1.5 font-mono text-slate-500">{h.timestamp || "-"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  ) : (
                    <div className="p-4 text-center text-slate-400">No activity recorded yet.</div>
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
    </>
  );
}

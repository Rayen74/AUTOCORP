export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE || "http://127.0.0.1:8000";

export type NavSection =
  | "dashboard"
  | "company"
  | "agents"
  | "workflows"
  | "finance"
  | "bank"
  | "compliance"
  | "board"
  | "simulation"
  | "reports"
  | "settings";

export interface AutocorpData {
  health: any;
  overview: any;
  finance: any;
  operations: any;
  governance: any;
  events: any;
  audit: any;
  agents: any;
  policy: any;
}

async function fetchJson(path: string, init?: RequestInit) {
  const res = await fetch(`${API_BASE}${path}`, init);
  if (!res.ok) {
    throw new Error(`HTTP ${res.status} on ${path}`);
  }
  return res.json();
}

export async function fetchAllAutocorpData(): Promise<AutocorpData> {
  const [health, overview, finance, operations, governance, events, audit, agents, policy] =
    await Promise.all([
      fetchJson("/api/health"),
      fetchJson("/api/overview"),
      fetchJson("/api/finance"),
      fetchJson("/api/operations"),
      fetchJson("/api/governance"),
      fetchJson("/api/events"),
      fetchJson("/api/audit"),
      fetchJson("/api/agents"),
      fetchJson("/api/governance/policy"),
    ]);
  return { health, overview, finance, operations, governance, events, audit, agents, policy };
}

export async function postPolicyUpdate(payload: {
  policy_version: string;
  max_auto_quote_usd?: string;
  max_auto_discount_pct?: string;
  updated_by?: string;
  rationale?: string;
}): Promise<any> {
  return fetchJson("/api/governance/policy", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function postSimulationAction(
  action: "step" | "run" | "reset"
): Promise<any> {
  return fetchJson(`/api/simulation/${action}`, { method: "POST" });
}

export async function postBoardDecision(
  requestId: string,
  decision: "approved" | "denied"
): Promise<any> {
  return fetchJson(`/api/governance/requests/${requestId}/decision`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      decision,
      decided_by: "board-chair-1",
      rationale: `Dashboard ${decision} decision`,
    }),
  });
}

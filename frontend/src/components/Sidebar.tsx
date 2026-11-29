"use client";

import {
  Activity,
  Bot,
  Building2,
  CreditCard,
  FileBarChart2,
  GitBranch,
  Landmark,
  LayoutDashboard,
  PlayCircle,
  Settings,
  ShieldCheck,
  UserCheck,
} from "lucide-react";
import type { NavSection } from "@/lib/api";

const NAV_ITEMS: { key: NavSection; label: string; icon: React.ComponentType<{ className?: string }> }[] = [
  { key: "dashboard", label: "Dashboard", icon: LayoutDashboard },
  { key: "company", label: "Company", icon: Building2 },
  { key: "agents", label: "Agents", icon: Bot },
  { key: "workflows", label: "Workflows", icon: GitBranch },
  { key: "finance", label: "Finance", icon: Landmark },
  { key: "bank", label: "Bank & Payments", icon: CreditCard },
  { key: "compliance", label: "Compliance", icon: ShieldCheck },
  { key: "board", label: "Board (HITL)", icon: UserCheck },
  { key: "simulation", label: "Simulation", icon: PlayCircle },
  { key: "reports", label: "Reports", icon: FileBarChart2 },
  { key: "settings", label: "Settings", icon: Settings },
];

export function Sidebar({
  active,
  onSelect,
  simDay,
  simMonth,
  completed,
}: {
  active: NavSection;
  onSelect: (k: NavSection) => void;
  simDay?: number;
  simMonth?: number;
  completed?: boolean;
}) {
  return (
    <aside className="flex w-60 shrink-0 flex-col border-r border-slate-200 bg-white">
      <div className="flex items-center gap-2.5 border-b border-slate-200 px-5 py-4">
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-blue-50 text-blue-600 ring-1 ring-blue-200">
          <Activity className="h-4 w-4" />
        </div>
        <div>
          <div className="text-sm font-bold tracking-wide text-slate-900">AUTOCORP</div>
          <div className="text-[11px] text-slate-500">Multi-Agent OS</div>
        </div>
      </div>

      <nav className="flex-1 space-y-1 p-3">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const isActive = active === item.key;
          return (
            <button
              key={item.key}
              onClick={() => onSelect(item.key)}
              className={`flex w-full items-center gap-3 rounded-lg px-3 py-2 text-xs font-medium transition ${
                isActive
                  ? "bg-blue-50 text-blue-700 ring-1 ring-blue-200"
                  : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
              }`}
            >
              <Icon className="h-4 w-4 shrink-0" />
              <span>{item.label}</span>
            </button>
          );
        })}
      </nav>

      <div className="border-t border-slate-200 p-4 text-xs text-slate-500">
        <div className="flex items-center justify-between">
          <span>Sim Clock</span>
          <span className="font-mono font-semibold text-slate-900">
            D{simDay ?? "-"} / M{simMonth ?? "-"}
          </span>
        </div>
        <div className="mt-1 flex items-center justify-between">
          <span>Status</span>
          <span className={completed ? "font-semibold text-emerald-600" : "font-semibold text-blue-600"}>
            {completed ? "Completed" : "Active"}
          </span>
        </div>
      </div>
    </aside>
  );
}

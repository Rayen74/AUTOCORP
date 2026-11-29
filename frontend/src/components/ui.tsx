"use client";

import React from "react";

export function KpiCard({
  label,
  value,
  sub,
  accent = "blue",
  icon,
}: {
  label: string;
  value: React.ReactNode;
  sub?: string;
  accent?: "blue" | "cyan" | "green" | "purple" | "orange";
  icon?: React.ReactNode;
}) {
  const accentMap = {
    blue: "border-t-blue-600",
    cyan: "border-t-cyan-500",
    green: "border-t-emerald-600",
    purple: "border-t-purple-600",
    orange: "border-t-orange-500",
  };
  return (
    <div
      className={`rounded-xl border border-slate-200 border-t-2 ${accentMap[accent]} bg-white p-4 shadow-sm`}
    >
      <div className="flex items-center justify-between">
        <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
          {label}
        </span>
        {icon && <span className="text-slate-400">{icon}</span>}
      </div>
      <div className="mt-2 text-2xl font-bold tracking-tight text-slate-900">
        {value}
      </div>
      {sub && <div className="mt-1 text-xs text-slate-500">{sub}</div>}
    </div>
  );
}

export function StatusBadge({
  label,
  tone = "neutral",
}: {
  label: string;
  tone?: "green" | "red" | "amber" | "blue" | "cyan" | "purple" | "neutral";
}) {
  const tones = {
    green: "bg-emerald-50 text-emerald-700 ring-emerald-200",
    red: "bg-red-50 text-red-700 ring-red-200",
    amber: "bg-amber-50 text-amber-700 ring-amber-200",
    blue: "bg-blue-50 text-blue-700 ring-blue-200",
    cyan: "bg-cyan-50 text-cyan-700 ring-cyan-200",
    purple: "bg-purple-50 text-purple-700 ring-purple-200",
    neutral: "bg-slate-100 text-slate-700 ring-slate-200",
  };
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-[11px] font-semibold ring-1 ${tones[tone]}`}
    >
      {label}
    </span>
  );
}

export function SectionCard({
  title,
  subtitle,
  right,
  children,
}: {
  title: string;
  subtitle?: string;
  right?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <section className="rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-5 py-3.5">
        <div>
          <h2 className="text-sm font-semibold text-slate-900">{title}</h2>
          {subtitle && <p className="text-xs text-slate-500">{subtitle}</p>}
        </div>
        {right}
      </div>
      <div className="p-5">{children}</div>
    </section>
  );
}

export function EmptyState({ message }: { message: string }) {
  return (
    <div className="rounded-lg border border-dashed border-slate-300 bg-slate-50 px-4 py-8 text-center text-xs text-slate-500">
      {message}
    </div>
  );
}

"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

export function FinanceBarChart({
  overview,
}: {
  overview: any;
}) {
  const data = [
    { name: "Initial", amount: Number(overview?.initial_capital || 0) },
    { name: "Final Cash", amount: Number(overview?.final_cash || 0) },
    { name: "Revenue", amount: Number(overview?.revenue || 0) },
    { name: "Expenses", amount: Number(overview?.expenses || 0) },
    { name: "Margin", amount: Number(overview?.margin || 0) },
    { name: "VAT", amount: Number(overview?.vat_payable || 0) },
  ];

  return (
    <div className="h-64 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 10, right: 12, left: 0, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
          <XAxis dataKey="name" stroke="#64748b" fontSize={11} />
          <YAxis stroke="#64748b" fontSize={11} />
          <Tooltip
            contentStyle={{
              backgroundColor: "#ffffff",
              borderColor: "#cbd5e1",
              color: "#0f172a",
              fontSize: "12px",
            }}
          />
          <Bar dataKey="amount" fill="#2563eb" radius={[4, 4, 0, 0]} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "AUTOCORP — Autonomous Company & Governance Dashboard",
  description: "Real-time FastAPI + Next.js observability and control dashboard for AUTOCORP.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}

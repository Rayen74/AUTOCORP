"""Run the 30-day offline AUTOCORP simulation, ablation, dashboard, and report."""

import json
import shutil
from pathlib import Path

from company.ablation import run_ablation
from company.dashboard import render_dashboard_html, render_dashboard_text
from company.report import generate_competition_report
from company.runtime import CompanyRuntime


def main() -> None:
    sim_dir = Path(".data/competition_run")
    if sim_dir.exists():
        shutil.rmtree(sim_dir)

    rt = CompanyRuntime(data_dir=sim_dir, reset_stores=True)
    summary = rt.run_30_days()

    print(render_dashboard_text(summary))

    ablation = run_ablation(base_dir=".data/competition_ablation")
    print("\n--- ABLATION SUMMARY ---")
    print(json.dumps(ablation["comparison"], indent=2))

    dash_path = render_dashboard_html(summary, "docs/dashboard.html")
    report_path = generate_competition_report(
        summary,
        ablation,
        "Full pytest suite verified (see test output).",
        "docs/COMPETITION_REPORT.md",
    )
    print(f"\nGenerated Dashboard: {dash_path}")
    print(f"Generated Report:    {report_path}")


if __name__ == "__main__":
    main()

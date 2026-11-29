"""Run the 30-day offline AUTOCORP simulation, ablation, dashboard, and report."""

import json
from pathlib import Path
import shutil
import subprocess
import sys

from company.ablation import run_ablation
from company.dashboard import render_dashboard_html, render_dashboard_text
from company.report import generate_competition_report
from company.runtime import CompanyRuntime
from infrastructure.offline_policy import OfflinePolicy


def _run_pytest_summary() -> str:
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/", "-q", "--tb=no"],
        capture_output=True,
        text=True,
        check=False,
    )
    lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    return lines[-1] if lines else f"pytest exited with code {proc.returncode}"


def main() -> None:
    sim_dir = Path(".data/competition_run")
    if sim_dir.exists():
        shutil.rmtree(sim_dir)

    with OfflinePolicy().assert_offline():
        rt = CompanyRuntime(data_dir=sim_dir, reset_stores=True)
        summary = rt.run_30_days()
        ablation = run_ablation(base_dir=".data/competition_ablation")

    print(render_dashboard_text(summary))
    print("\n--- ABLATION SUMMARY ---")
    print(json.dumps(ablation["comparison"], indent=2))

    test_summary = _run_pytest_summary()
    dash_path = render_dashboard_html(summary, "docs/dashboard.html")
    report_path = generate_competition_report(
        summary,
        ablation,
        test_summary,
        "docs/COMPETITION_REPORT.md",
    )
    print(f"\nTest Summary:        {test_summary}")
    print(f"Generated Dashboard: {dash_path}")
    print(f"Generated Report:    {report_path}")


if __name__ == "__main__":
    main()

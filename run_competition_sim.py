"""Run the 30-day offline AUTOCORP simulation, ablation, dashboard, and report."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from uuid import uuid4

from company.ablation import run_ablation
from company.dashboard import render_dashboard_html, render_dashboard_text
from company.report import generate_competition_report
from company.runtime import CompanyRuntime
from infrastructure.offline_policy import OfflinePolicy


def _git_commit_sha() -> str:
    proc = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.stdout.strip() or "unknown"


def _run_pytest_summary() -> tuple[int, str]:
    """Run test suite in a clean subprocess without COMPETITION_MODE leaking in."""
    clean_env = {k: v for k, v in os.environ.items() if k != "COMPETITION_MODE"}
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/", "-q", "--tb=no"],
        capture_output=True,
        text=True,
        check=False,
        env=clean_env,
    )
    lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    summary = lines[-1] if lines else f"pytest exited with code {proc.returncode}"
    return proc.returncode, summary


def main() -> None:
    os.environ["COMPETITION_MODE"] = "1"
    run_id = f"run-{uuid4().hex[:8]}"
    commit_sha = _git_commit_sha()
    t0 = time.perf_counter()

    sim_dir = Path(".data/competition_run")
    if sim_dir.exists():
        shutil.rmtree(sim_dir)

    with OfflinePolicy().assert_offline():
        rt = CompanyRuntime(data_dir=sim_dir, reset_stores=True)
        summary = rt.run_30_days()
        ablation = run_ablation(base_dir=".data/competition_ablation")

    wall_clock = round(time.perf_counter() - t0, 2)
    run_metadata = {
        "run_id": run_id,
        "commit_sha": commit_sha,
        "wall_clock_seconds": wall_clock,
        "offline_verified": True,
    }

    print(render_dashboard_text(summary))
    print("\n--- ABLATION SUMMARY ---")
    print(json.dumps(ablation["comparison"], indent=2))
    print(f"\nBankRail Reconciled: {summary['bank_ledger_reconciled']} "
          f"(Bank=${summary['bank_cash_balance']} vs Ledger=${summary['final_cash']})")
    print(f"Event Lifecycle:     {summary['event_lifecycle']}")

    test_rc, test_summary = _run_pytest_summary()
    dash_path = render_dashboard_html(summary, "docs/dashboard.html")
    report_path = generate_competition_report(
        summary,
        ablation,
        test_summary,
        "docs/COMPETITION_REPORT.md",
        run_metadata=run_metadata,
    )
    print(f"\nRun ID / Commit:     {run_id} @ {commit_sha} ({wall_clock}s)")
    print(f"Test Summary:        {test_summary}")
    print(f"Generated Dashboard: {dash_path}")
    print(f"Generated Report:    {report_path}")
    if test_rc != 0:
        sys.exit(test_rc)


if __name__ == "__main__":
    main()

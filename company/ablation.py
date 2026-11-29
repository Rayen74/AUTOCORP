"""Controlled ablation experiment: Dispute & Fraud Specialist enabled vs disabled."""

import shutil
import time
from pathlib import Path
from typing import Any

from company.runtime import CompanyRuntime


def run_ablation(base_dir: str | Path = ".data/ablation") -> dict[str, Any]:
    """Run identical 30-day simulation in two isolated environments."""
    base = Path(base_dir)
    if base.exists():
        shutil.rmtree(base)

    # Run A: Full company with Dispute & Fraud enabled
    t0 = time.perf_counter()
    rt_on = CompanyRuntime(data_dir=base / "specialist_on", specialist_enabled=True, reset_stores=True)
    res_on = rt_on.run_30_days()
    res_on["elapsed_seconds"] = round(time.perf_counter() - t0, 3)

    # Run B: Identical company with Dispute & Fraud disabled
    t1 = time.perf_counter()
    rt_off = CompanyRuntime(data_dir=base / "specialist_off", specialist_enabled=False, reset_stores=True)
    res_off = rt_off.run_30_days()
    res_off["elapsed_seconds"] = round(time.perf_counter() - t1, 3)

    return {
        "specialist_enabled": res_on,
        "specialist_disabled": res_off,
        "comparison": {
            "fraud_blocked_delta": res_on["fraud_blocked"] - res_off["fraud_blocked"],
            "fraud_missed_delta": res_on["fraud_missed"] - res_off["fraud_missed"],
            "false_positives_on": res_on["false_positives"],
            "legitimate_accepted_on": res_on["legitimate_accepted"],
            "disputes_resolved_on": len([d for d in res_on["dispute_cases"] if d["stage"] == "RESOLVED"]),
            "disputes_resolved_off": len([d for d in res_off["dispute_cases"] if d["stage"] == "RESOLVED"]),
            "final_cash_on": res_on["final_cash"],
            "final_cash_off": res_off["final_cash"],
        },
    }

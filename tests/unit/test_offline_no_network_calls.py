"""Offline network guard tests ensuring zero external network calls in competition mode."""

from pathlib import Path
import socket
import pytest

from company.runtime import CompanyRuntime
from infrastructure.offline_policy import OfflineNetworkBlockedError, OfflinePolicy


def test_offline_policy_blocks_external_socket() -> None:
    policy = OfflinePolicy()
    with policy.assert_offline():
        with pytest.raises(OfflineNetworkBlockedError, match="blocked by OfflinePolicy"):
            socket.create_connection(("example.com", 443), timeout=1)


def test_30_day_simulation_runs_under_offline_policy(tmp_path: Path) -> None:
    policy = OfflinePolicy()
    with policy.assert_offline():
        rt = CompanyRuntime(data_dir=tmp_path / "offline_sim")
        summary = rt.run_30_days()
    assert summary["sim_day"] == 30
    assert summary["sim_month"] == 1
    assert summary["final_cash"] == summary["bank_cash_balance"]

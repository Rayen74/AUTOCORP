"""Integration tests for the AUTOCORP FastAPI backend."""

from pathlib import Path

from fastapi.testclient import TestClient

from api.app import create_app


def test_fastapi_health_and_overview(tmp_path: Path) -> None:
    app = create_app(data_dir=tmp_path / "web_sim")
    client = TestClient(app)

    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"
    assert r_health.json()["sim_day"] == 1

    r_overview = client.get("/api/overview")
    assert r_overview.status_code == 200
    data = r_overview.json()
    assert data["initial_capital"] == "50000.00"
    assert data["bank_ledger_reconciled"] is True


def test_fastapi_step_run_and_reset_simulation(tmp_path: Path) -> None:
    app = create_app(data_dir=tmp_path / "web_sim_run")
    client = TestClient(app)

    # Step 1 day (Day 1 has a pre-accepted lead)
    r_step = client.post("/api/simulation/step")
    assert r_step.status_code == 200
    assert r_step.json()["processed_day"] == 1
    assert r_step.json()["events_executed"] >= 1

    # Run remaining 29 days to completion
    r_run = client.post("/api/simulation/run")
    assert r_run.status_code == 200
    assert r_run.json()["status"] == "completed"
    summary = r_run.json()["summary"]
    assert summary["bank_ledger_reconciled"] is True
    assert summary["final_cash"] == "68000.00"
    assert summary["event_lifecycle"]["completed"] == 11

    # Verify finance, operations, governance, events, and audit endpoints
    r_fin = client.get("/api/finance")
    assert r_fin.status_code == 200
    assert r_fin.json()["bank_cash_balance"] == "68000.00"
    assert len(r_fin.json()["invoices"]) >= 2

    r_ops = client.get("/api/operations")
    assert r_ops.status_code == 200
    assert len(r_ops.json()["crm"]["leads"]) >= 2

    r_gov = client.get("/api/governance")
    assert r_gov.status_code == 200
    assert r_gov.json()["escalation_metrics"]["standard_used"] == 4

    r_evt = client.get("/api/events")
    assert r_evt.status_code == 200
    assert len(r_evt.json()["lifecycle"]) == 11

    r_aud = client.get("/api/audit")
    assert r_aud.status_code == 200
    assert r_aud.json()["count"] > 0

    # Reset simulation
    r_reset = client.post("/api/simulation/reset")
    assert r_reset.status_code == 200
    assert r_reset.json()["status"] == "reset"
    assert r_reset.json()["summary"]["sim_day"] == 1
    assert r_reset.json()["summary"]["final_cash"] == "50000.00"

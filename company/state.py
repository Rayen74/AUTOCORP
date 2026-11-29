"""Shared Company-Level LangGraph state definition."""

from typing import Any, TypedDict


class CompanyGraphState(TypedDict, total=False):
    workflow_id: str
    sim_day: int
    sim_month: int
    event: dict[str, Any]
    event_type: str
    route: str
    specialist_enabled: bool
    growth_result: dict[str, Any] | None
    parallel_feasibility: dict[str, Any] | None
    parallel_finance: dict[str, Any] | None
    aggregator_result: dict[str, Any] | None
    conflict_resolution: dict[str, Any] | None
    delivery_result: dict[str, Any] | None
    finance_result: dict[str, Any] | None
    fraud_result: dict[str, Any] | None
    dispute_case: dict[str, Any] | None
    board_interrupt: dict[str, Any] | None
    board_decision: dict[str, Any] | None
    board_auth_refs: dict[str, str]
    transitions: list[dict[str, Any]]
    retry_count: int
    max_retries: int
    status: str
    error: str | None

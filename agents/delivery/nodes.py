"""Workflow node implementations for the Delivery agent."""

from datetime import date
from decimal import Decimal
from typing import Any

from agents.delivery.prompts import DELIVERABLE_TASK_TEMPLATES
from agents.delivery.schemas import (
    DeliveryPlan,
    DeliveryResult,
    DeliveryTask,
    FeasibilityAssessment,
    FeasibilityStatus,
    ProjectLifecycleStatus,
    ResourceRequirement,
    ScopeChangeRequest,
    TaskStatus,
)
from agents.delivery.state import DeliveryState
from agents.delivery.tools import (
    allocate_resource,
    check_resource_availability,
    create_project,
    create_task,
    execute_task,
    inspect_deliverable,
    record_verification,
    update_project_status,
)
from contracts.governance import AuthorizationVerificationError, POLICY_VERSION, fingerprint_parameters
from contracts.handoff import EvidenceRecord, HandoffRequest, HandoffResult, HandoffStatus, TrustLevel
from infrastructure.tool_gateway import GovernanceBlockedError, ToolGateway


def _rejected_result(state: DeliveryState, reason: str) -> DeliveryState:
    handoff_id = state.get("handoff_id", "unknown")
    result = HandoffResult(
        handoff_id=handoff_id,
        status=HandoffStatus.REJECTED,
        handled_by="delivery",
        notes=reason,
    ).model_dump(mode="json")
    return {
        **state,
        "status": ProjectLifecycleStatus.REJECTED.value,
        "error": reason,
        "handoff_result": result,
    }


def validate_handoff_node(state: DeliveryState, gateway: ToolGateway) -> DeliveryState:
    """Validate incoming Growth HandoffRequest against Gateway execution receipts."""
    raw_handoff = state.get("handoff")
    if not raw_handoff:
        return _rejected_result(state, "Missing HandoffRequest payload.")

    try:
        handoff = HandoffRequest(**raw_handoff)
        handoff.validate_for_delivery()
    except Exception as exc:
        gateway.audit_logger.log(
            agent="delivery",
            action="validate_handoff",
            status="rejected",
            details={"error": str(exc)},
        )
        return _rejected_result(state, str(exc))

    if handoff.source_agent != "growth" or handoff.target_agent != "delivery":
        return _rejected_result(
            state,
            f"Invalid handoff routing: {handoff.source_agent} -> {handoff.target_agent}.",
        )
    if handoff.policy_version != POLICY_VERSION:
        return _rejected_result(
            state,
            f"Unsupported policy_version '{handoff.policy_version}' (expected '{POLICY_VERSION}').",
        )
    if handoff.price <= Decimal("0") or not handoff.approved_scope.strip():
        return _rejected_result(state, "Invalid quotation price or empty approved_scope.")

    # Verify execution receipts against the authoritative ToolGateway registry.
    try:
        receipts = gateway.verify_receipts(
            receipt_ids=handoff.execution_receipt_ids,
            expected_agent="growth",
            expected_workflow_id=handoff.workflow_id,
        )
    except GovernanceBlockedError as exc:
        gateway.audit_logger.log(
            agent="delivery",
            action="verify_handoff_receipts",
            status="rejected",
            details={"error": str(exc)},
        )
        return _rejected_result(state, str(exc))

    receipt_auths = {r.board_authorization_ref for r in receipts if r.board_authorization_ref}
    if not handoff.authorization_references or not all(
        ref in receipt_auths for ref in handoff.authorization_references
    ):
        return _rejected_result(state, "Authorization references do not match verified execution receipts.")

    # ── Integrity check: verify quotation_fingerprint ─────────────────────────
    # If Growth set a fingerprint, recompute it from the handoff's own fields
    # and reject immediately if they diverge — this catches price/currency tampering
    # even when receipt_ids are authentic (they were issued for the ORIGINAL quotation).
    if handoff.quotation_fingerprint:
        expected_fingerprint = fingerprint_parameters({
            "quotation_id": handoff.quotation_id,
            "price": str(handoff.price),
            "currency": handoff.currency,
        })
        if expected_fingerprint != handoff.quotation_fingerprint:
            gateway.audit_logger.log(
                agent="delivery",
                action="validate_handoff",
                status="rejected",
                details={
                    "reason": "quotation_fingerprint_mismatch",
                    "handoff_id": handoff.handoff_id,
                    "expected": expected_fingerprint,
                    "got": handoff.quotation_fingerprint,
                },
            )
            return _rejected_result(
                state,
                f"Handoff integrity violation: quotation_fingerprint mismatch — "
                f"price or currency may have been tampered with.",
            )

    # Integrity check (legacy path): compare receipt-stored price/quotation_id if present.
    for receipt in receipts:
        if hasattr(receipt, "quotation_id") and receipt.quotation_id and receipt.quotation_id != handoff.quotation_id:
            return _rejected_result(
                state,
                f"Handoff integrity violation: quotation_id mismatch "
                f"(receipt={receipt.quotation_id}, handoff={handoff.quotation_id}).",
            )
        if hasattr(receipt, "price") and receipt.price and receipt.price != handoff.price:
            return _rejected_result(
                state,
                f"Handoff integrity violation: price mismatch "
                f"(receipt={receipt.price}, handoff={handoff.price}). Possible tampering.",
            )

    # Handoff carries customer-derived scope; keep untrusted until independently verified.
    evidence = list(state.get("evidence", []))
    evidence.append(
        EvidenceRecord(
            source="growth_handoff",
            trust_level=TrustLevel.UNTRUSTED,
            parent_evidence_ids=list(handoff.evidence_references),
            summary=f"Received handoff {handoff.handoff_id} for quotation {handoff.quotation_id}",
        ).model_dump(mode="json")
    )

    gateway.audit_logger.log(
        agent="delivery",
        action="validate_handoff",
        status="passed",
        details={"handoff_id": handoff.handoff_id, "quotation_id": handoff.quotation_id},
    )

    return {
        **state,
        "current_node": "validate_handoff",
        "handoff_id": handoff.handoff_id,
        "workflow_id": handoff.workflow_id,
        "customer_id": handoff.customer_id,
        "quotation_id": handoff.quotation_id,
        "approved_scope": handoff.approved_scope,
        "deliverables": list(handoff.deliverables),
        "deadline": handoff.deadline,
        "currency": handoff.currency,
        "approved_budget": str(handoff.price),
        "policy_version": handoff.policy_version,
        "authorization_references": list(handoff.authorization_references),
        "evidence": evidence,
        "evidence_references": list(handoff.evidence_references),
        "status": ProjectLifecycleStatus.FEASIBILITY_CHECK.value,
    }


def analyze_and_plan_node(state: DeliveryState, gateway: ToolGateway) -> DeliveryState:
    """Detect scope creep, map deliverables to tasks, and build a DeliveryPlan."""
    project_id = state.get("project_id") or f"PLAN-{state['handoff_id'][:8].upper()}"
    deliverables = state.get("deliverables", [])
    evidence = list(state.get("evidence", []))

    extra_requests = (state.get("pending_authorization_request") or {}).get("additional_deliverables", [])
    if extra_requests:
        ev = EvidenceRecord(
            source="customer_scope_change",
            trust_level=TrustLevel.UNTRUSTED,
            summary=f"Customer requested additional deliverables: {extra_requests}",
        ).model_dump(mode="json")
        evidence.append(ev)
        scope_req = ScopeChangeRequest(
            project_id=project_id,
            handoff_id=state["handoff_id"],
            approved_deliverables=deliverables,
            requested_additional_deliverables=extra_requests,
            reason="Requested deliverables exceed approved Growth handoff scope.",
        ).model_dump(mode="json")
        gateway.audit_logger.log(
            agent="delivery",
            action="detect_scope_creep",
            status="escalated_to_growth",
            details={"additional_deliverables": extra_requests},
        )
        return {
            **state,
            "current_node": "analyze_and_plan",
            "project_id": project_id,
            "evidence": evidence,
            "scope_change_request": scope_req,
            "status": ProjectLifecycleStatus.NEEDS_CLARIFICATION.value,
        }

    unknown = [d for d in deliverables if d not in DELIVERABLE_TASK_TEMPLATES]
    if unknown:
        gateway.audit_logger.log(
            agent="delivery",
            action="analyze_scope",
            status="needs_clarification",
            details={"unknown_deliverables": unknown},
        )
        return {
            **state,
            "current_node": "analyze_and_plan",
            "project_id": project_id,
            "clarification_questions": [
                f"Deliverable '{d}' has no mapped delivery template; please clarify scope."
                for d in unknown
            ],
            "status": ProjectLifecycleStatus.NEEDS_CLARIFICATION.value,
        }

    tasks: list[DeliveryTask] = []
    resources: list[ResourceRequirement] = []
    deps_map: dict[str, list[str]] = {}
    prev_task_id: str | None = None

    for idx, deliv in enumerate(deliverables, start=1):
        tpl = DELIVERABLE_TASK_TEMPLATES[deliv]
        task_id = f"T-{idx:02d}"
        task_deps = [prev_task_id] if (tpl["depends_on_previous"] and prev_task_id) else []
        deps_map[task_id] = task_deps

        tasks.append(
            DeliveryTask(
                task_id=task_id,
                project_id=project_id,
                deliverable=deliv,
                title=tpl["title"],
                description=tpl["description"],
                expected_output=tpl["expected_output"],
                dependencies=task_deps,
                estimated_effort_days=tpl["effort_days"],
            )
        )
        resources.append(
            ResourceRequirement(
                resource_id=f"RES-{idx:02d}",
                resource_type=tpl["resource_type"],
                purpose=f"Execute {tpl['title']}",
                required_date=state["deadline"],
                estimated_cost=tpl["resource_cost"],
            )
        )
        prev_task_id = task_id

    plan = DeliveryPlan(
        project_id=project_id,
        handoff_id=state["handoff_id"],
        original_scope=state["approved_scope"],
        planned_tasks=tasks,
        dependencies=deps_map,
        required_resources=resources,
        proposed_schedule={"deadline": state["deadline"], "task_count": len(tasks)},
    )

    gateway.audit_logger.log(
        agent="delivery",
        action="build_delivery_plan",
        status="completed",
        details={"project_id": project_id, "task_count": len(tasks)},
    )

    return {
        **state,
        "current_node": "analyze_and_plan",
        "project_id": project_id,
        "delivery_plan": plan.model_dump(mode="json"),
        "tasks": [t.model_dump(mode="json") for t in tasks],
        "dependencies": deps_map,
        "resource_requirements": [r.model_dump(mode="json") for r in resources],
    }


def feasibility_check_node(state: DeliveryState, gateway: ToolGateway) -> DeliveryState:
    """Assess deadline, resource availability, scope, and budget feasibility."""
    tasks = state.get("tasks", [])
    resources = state.get("resource_requirements", [])
    approved_budget = Decimal(str(state["approved_budget"]))

    total_days = sum((Decimal(str(t["estimated_effort_days"])) for t in tasks), Decimal("0"))
    total_cost = sum((Decimal(str(r["estimated_cost"])) for r in resources), Decimal("0"))

    try:
        target_date = date.fromisoformat(state["deadline"])
        if state.get("sim_date"):
            ref_date = date.fromisoformat(str(state["sim_date"]))
        elif state.get("sim_day") is not None:
            from datetime import timedelta
            ref_date = date(2026, 11, 1) + timedelta(days=max(0, int(state["sim_day"]) - 1))
        else:
            ref_date = date.today()
        available_days = (target_date - ref_date).days
    except ValueError:
        assessment = FeasibilityAssessment(
            status=FeasibilityStatus.UNCLEAR,
            deadline_feasible=False,
            resource_available=False,
            scope_complete=True,
            budget_ok=total_cost <= approved_budget,
            total_estimated_days=total_days,
            available_days=0,
            identified_risks=["Invalid deadline format; expected ISO YYYY-MM-DD."],
            recommendation="Request valid ISO deadline via Growth.",
        )
        return {
            **state,
            "current_node": "feasibility_check",
            "feasibility": assessment.model_dump(mode="json"),
            "status": ProjectLifecycleStatus.NEEDS_CLARIFICATION.value,
        }

    deadline_ok = available_days >= int(total_days)
    resources_ok = True
    updated_resources: list[dict[str, Any]] = []
    risks: list[str] = []

    for res in resources:
        avail = gateway.execute(
            agent_name="delivery",
            tool_name="check_resource_availability",
            tool_fn=check_resource_availability,
            parameters={"resource_type": res["resource_type"], "quantity": res["quantity"]},
            run_id=state["workflow_id"],
        )
        is_avail = bool(avail.get("available"))
        if not is_avail:
            resources_ok = False
            risks.append(f"Resource '{res['resource_type']}' unavailable.")
        updated_resources.append({**res, "availability_status": "available" if is_avail else "unavailable"})

    if not deadline_ok:
        risks.append(
            f"Deadline {state['deadline']} allows {available_days} days, below {total_days} estimated days."
        )

    budget_ok = total_cost <= approved_budget
    if not budget_ok:
        risks.append(f"Estimated resource cost {total_cost} exceeds approved budget {approved_budget}.")

    # All four conditions must hold for the project to be feasible.
    feasible = deadline_ok and resources_ok and budget_ok
    status_enum = FeasibilityStatus.FEASIBLE if feasible else FeasibilityStatus.INFEASIBLE
    lifecycle = ProjectLifecycleStatus.PLANNED if feasible else ProjectLifecycleStatus.INFEASIBLE

    assessment = FeasibilityAssessment(
        status=status_enum,
        deadline_feasible=deadline_ok,
        resource_available=resources_ok,
        scope_complete=True,
        budget_ok=budget_ok,
        total_estimated_days=total_days,
        available_days=available_days,
        identified_risks=risks,
        recommendation="Proceed to resource authorization." if feasible else "Escalate infeasibility to Growth.",
    )

    gateway.audit_logger.log(
        agent="delivery",
        action="feasibility_check",
        status=status_enum.value,
        details={"project_id": state["project_id"], "risks": risks},
    )

    return {
        **state,
        "current_node": "feasibility_check",
        "resource_requirements": updated_resources,
        "feasibility": assessment.model_dump(mode="json"),
        "status": lifecycle.value,
    }


def authorize_resources_node(state: DeliveryState, gateway: ToolGateway) -> DeliveryState:
    """Atomically reserve project budget and execute Board-authorized resource allocations."""
    resources = state.get("resource_requirements", [])
    board_auth_refs = dict(state.get("board_auth_refs", {}))
    pending_reqs = list(state.get("pending_approval_requests", []))
    approved_budget = state["approved_budget"]
    project_id = state["project_id"]

    # Skip reservation if already allocated on resume
    if state.get("authorization_status") == "approved" and state.get("resource_allocations"):
        return {**state, "current_node": "authorize_resources", "status": ProjectLifecycleStatus.READY.value}

    costs = [r["estimated_cost"] for r in resources]
    try:
        gateway.reserve_budget_batch(project_id, approved_budget, costs)
    except GovernanceBlockedError as exc:
        return {
            **state,
            "current_node": "authorize_resources",
            "status": ProjectLifecycleStatus.INFEASIBLE.value,
            "error": str(exc),
        }

    allocations: list[dict[str, Any]] = []
    spending = Decimal("0.00")
    reserved_total = sum((Decimal(str(c)) for c in costs), Decimal("0.00"))

    try:
        for res in resources:
            params = {
                "project_id": project_id,
                "resource_id": res["resource_id"],
                "resource_type": res["resource_type"],
                "estimated_cost": res["estimated_cost"],
                "approved_budget": approved_budget,
            }
            ref = board_auth_refs.get(res["resource_id"])
            alloc = gateway.execute(
                agent_name="delivery",
                tool_name="allocate_resource",
                tool_fn=allocate_resource,
                parameters=params,
                board_auth_ref=ref,
                run_id=state["workflow_id"],
                idempotency_key=f"{project_id}:{res['resource_id']}",
            )
            gateway.commit_reserved_budget(project_id, res["estimated_cost"])
            allocations.append(alloc)
            spending += Decimal(str(alloc["estimated_cost"]))
    except (GovernanceBlockedError, AuthorizationVerificationError) as exc:
        # Release any un-committed reservations so failed batch leaves budget clean
        uncommitted = max(Decimal("0.00"), reserved_total - spending)
        gateway.release_reserved_budget(project_id, uncommitted)
        for res in resources:
            params = {
                "project_id": project_id,
                "resource_id": res["resource_id"],
                "resource_type": res["resource_type"],
                "estimated_cost": res["estimated_cost"],
                "approved_budget": approved_budget,
            }
            req = gateway.board_auth_service.create_request(
                agent_name="delivery",
                action_name="allocate_resource",
                parameters=params,
                reason=str(exc),
            )
            pending_reqs.append(req.model_dump(mode="json"))
        return {
            **state,
            "current_node": "authorize_resources",
            "authorization_status": "pending",
            "pending_approval_requests": pending_reqs,
            "pending_authorization_request": {
                **(state.get("pending_authorization_request") or {}),
                "reason": str(exc),
            },
            "status": ProjectLifecycleStatus.AWAITING_AUTHORIZATION.value,
        }

    return {
        **state,
        "current_node": "authorize_resources",
        "resource_allocations": allocations,
        "authorization_status": "approved",
        "spending_total": str(spending.quantize(Decimal("0.01"))),
        "status": ProjectLifecycleStatus.READY.value,
    }


def prepare_project_node(state: DeliveryState, gateway: ToolGateway) -> DeliveryState:
    """Create the project and tasks idempotently via ToolGateway."""
    project = gateway.execute(
        agent_name="delivery",
        tool_name="create_project",
        tool_fn=create_project,
        parameters={
            "handoff_id": state["handoff_id"],
            "customer_id": state["customer_id"],
            "quotation_id": state["quotation_id"],
            "deadline": state["deadline"],
            "deliverables": state["deliverables"],
            "approved_budget": state["approved_budget"],
            "currency": state["currency"],
        },
        run_id=state["workflow_id"],
        idempotency_key=state["handoff_id"],
    )
    real_project_id = project["project_id"]

    for task in state.get("tasks", []):
        gateway.execute(
            agent_name="delivery",
            tool_name="create_task",
            tool_fn=create_task,
            parameters={
                "task_id": task["task_id"],
                "project_id": real_project_id,
                "deliverable": task["deliverable"],
                "title": task["title"],
                "dependencies": task.get("dependencies", []),
            },
            run_id=state["workflow_id"],
            idempotency_key=f"{real_project_id}:{task['task_id']}",
        )

    return {
        **state,
        "current_node": "prepare_project",
        "project_id": real_project_id,
        "status": ProjectLifecycleStatus.IN_PROGRESS.value,
    }


def execute_tasks_node(state: DeliveryState, gateway: ToolGateway) -> DeliveryState:
    """Execute pending or rework tasks in dependency order."""
    project_id = state["project_id"]
    tasks = list(state.get("tasks", []))
    completed = set(state.get("completed_tasks", []))
    task_results = dict(state.get("task_results", {}))
    failed_tasks = list(state.get("failed_tasks", []))
    attempts = int(state.get("execution_attempts", 0))
    fail_task_id = (state.get("pending_authorization_request") or {}).get("simulate_fail_task_id")

    for task in tasks:
        tid = task["task_id"]
        if tid in completed and task.get("status") == TaskStatus.COMPLETED.value:
            continue
        if any(dep not in completed for dep in task.get("dependencies", [])):
            return {
                **state,
                "current_node": "execute_tasks",
                "status": ProjectLifecycleStatus.FAILED.value,
                "error": f"Unmet dependencies for task '{tid}'.",
            }
        try:
            res = gateway.execute(
                agent_name="delivery",
                tool_name="execute_task",
                tool_fn=execute_task,
                parameters={
                    "task_id": tid,
                    "project_id": project_id,
                    "deliverable": task["deliverable"],
                    "simulate_failure": (tid == fail_task_id and attempts == 0),
                },
                run_id=state["workflow_id"],
                idempotency_key=f"{project_id}:{tid}:r{state.get('rework_count', 0)}",
            )
            task["status"] = TaskStatus.COMPLETED.value
            completed.add(tid)
            task_results[tid] = res
        except Exception as exc:
            task["status"] = TaskStatus.FAILED.value
            if tid not in failed_tasks:
                failed_tasks.append(tid)
            return {
                **state,
                "current_node": "execute_tasks",
                "tasks": tasks,
                "completed_tasks": sorted(completed),
                "failed_tasks": failed_tasks,
                "task_results": task_results,
                "execution_attempts": attempts + 1,
                "status": ProjectLifecycleStatus.FAILED.value,
                "error": str(exc),
            }

    return {
        **state,
        "current_node": "execute_tasks",
        "tasks": tasks,
        "completed_tasks": sorted(completed),
        "task_results": task_results,
        "execution_attempts": attempts + 1,
        "status": ProjectLifecycleStatus.QUALITY_CHECK.value,
    }


def verify_deliverables_node(state: DeliveryState, gateway: ToolGateway) -> DeliveryState:
    """Inspect all deliverables; trigger bounded rework or finalize DeliveryResult."""
    project_id = state["project_id"]
    tasks = list(state.get("tasks", []))
    task_results = state.get("task_results", {})
    rework_count = int(state.get("rework_count", 0))
    max_rework = int(state.get("max_rework_cycles", 1))
    force_fail_deliv = (state.get("pending_authorization_request") or {}).get("simulate_qa_fail_deliverable")

    verifications: dict[str, Any] = {}
    verification_evidence: list[str] = []
    failed_deliverables: list[str] = []

    for task in tasks:
        deliv = task["deliverable"]
        tid = task["task_id"]
        should_fail = bool(force_fail_deliv == deliv and rework_count == 0)
        inspection = gateway.execute(
            agent_name="delivery",
            tool_name="inspect_deliverable",
            tool_fn=inspect_deliverable,
            parameters={
                "project_id": project_id,
                "deliverable": deliv,
                "task_result": task_results.get(tid),
                "force_fail": should_fail,
            },
            run_id=state["workflow_id"],
        )
        verifications[deliv] = inspection
        if inspection.get("passed"):
            if "evidence_id" in inspection:
                verification_evidence.append(inspection["evidence_id"])
        else:
            failed_deliverables.append(deliv)
            task["status"] = TaskStatus.REWORK.value

    if failed_deliverables:
        if rework_count < max_rework:
            completed_set = {
                t["task_id"] for t in tasks if t["status"] == TaskStatus.COMPLETED.value
            }
            gateway.audit_logger.log(
                agent="delivery",
                action="request_rework",
                status="rework",
                details={"failed_deliverables": failed_deliverables, "rework_count": rework_count + 1},
            )
            return {
                **state,
                "current_node": "verify_deliverables",
                "tasks": tasks,
                "completed_tasks": sorted(completed_set),
                "rework_count": rework_count + 1,
                "verification_results": verifications,
                "status": ProjectLifecycleStatus.REWORK.value,
            }
        return {
            **state,
            "current_node": "verify_deliverables",
            "verification_results": verifications,
            "status": ProjectLifecycleStatus.FAILED.value,
            "error": f"Deliverables failed QA after {rework_count} rework cycles: {failed_deliverables}",
        }

    qa_record = gateway.execute(
        agent_name="delivery",
        tool_name="record_verification",
        tool_fn=record_verification,
        parameters={
            "project_id": project_id,
            "passed": True,
            "summary": f"All {len(tasks)} deliverables verified.",
        },
        run_id=state["workflow_id"],
    )
    gateway.execute(
        agent_name="delivery",
        tool_name="update_project_status",
        tool_fn=update_project_status,
        parameters={"project_id": project_id, "status": ProjectLifecycleStatus.COMPLETED.value},
        run_id=state["workflow_id"],
    )

    delivery_result = DeliveryResult(
        project_id=project_id,
        handoff_id=state["handoff_id"],
        final_status=ProjectLifecycleStatus.COMPLETED,
        completed_tasks=list(state.get("completed_tasks", [])),
        completed_deliverables=list(state.get("deliverables", [])),
        actual_costs=Decimal(state.get("spending_total", "0.00")),
        verification_evidence=verification_evidence + [qa_record["verification_id"]],
        completion_summary=f"Completed project {project_id} with {len(tasks)} verified deliverables.",
    ).model_dump(mode="json")

    handoff_result = HandoffResult(
        handoff_id=state["handoff_id"],
        status=HandoffStatus.COMPLETED,
        handled_by="delivery",
        output=delivery_result,
        notes=delivery_result["completion_summary"],
    ).model_dump(mode="json")

    return {
        **state,
        "current_node": "verify_deliverables",
        "verification_results": verifications,
        "delivery_result": delivery_result,
        "handoff_result": handoff_result,
        "status": ProjectLifecycleStatus.COMPLETED.value,
    }

# AutoCorp

Modular multi-agent automation platform with governance gates, centralized tool execution, and structured handoff contracts.

## Project Structure

- `agents/growth/`: Growth agent (`GrowthAgent`), LangGraph workflow, state, prompts, schemas, LLM intake (`llm.py`), and tools (`email_tools`, `crm_tools`, `quotation_tools`).
- `agents/delivery/`: Delivery agent (`DeliveryAgent`), LangGraph workflow, state, deliverable-to-task templates, schemas, and simulated tool adapters (`project_tools`, `task_tools`, `resource_tools`, `verification_tools`).
- `agents/finance_compliance/`: Finance & Compliance agent (`FinanceComplianceAgent`), ERP accounting (`erp_accounting.py`), bounded financial delegation (`delegation.py`), and ledger/invoice/payment/compliance tools.
- `agents/fraud_disputes/`: Fraud & Disputes Specialist agent (`FraudDisputesAgent`), dispute lifecycle (`disputes.py`), and read-only inspection/hold tools.
- `company/`: Authoritative `CompanyOrchestrator` (`orchestrator.py`), company-level LangGraph `StateGraph` (`graph.py`), 30-day `CompanyRuntime` (`runtime.py`), durable `EventLifecycleStore` (`events.py`), ablation (`ablation.py`), dashboard (`dashboard.py`), and report (`report.py`).
- `contracts/`: Shared `handoff` (`HandoffRequest`, `HandoffResult`, `EvidenceRecord`, `TrustLevel`), `governance` (`BoardAuthorizationService`, `REGISTERED_BOARD_MEMBERS`, `EscalationPolicyMatrix`), and `outcomes` (`WorkflowOutcome`, `WorkflowStatus`).
- `infrastructure/`: Centralized `ToolGateway` (with canonical callable registry), SQLite `StateStore`, SHA-256 hash-chained `AuditLogger`, and `OfflinePolicy`.
- `simulation/`: `SimulationClock`, `ModelBudgetTracker`, 7 offline adapters (`adapters.py`), and seeded reactive `CustomerPersona`/`SupplierPersona` (`personas.py`).
- `config/`: Agent and company configurations (`company.yaml`, `growth.yaml`, `delivery.yaml`).
- `tests/`: Unit, workflow, and integration tests.

## Delivery Agent Architecture

```mermaid
flowchart TD
    START([START]) --> V[validate_handoff]
    V -->|REJECTED| END([END])
    V -->|FEASIBILITY_CHECK| P[analyze_and_plan]
    P -->|NEEDS_CLARIFICATION| END
    P -->|OK| F[feasibility_check]
    F -->|INFEASIBLE| END
    F -->|PLANNED| A[authorize_resources]
    A -->|AWAITING_AUTHORIZATION| END
    A -->|READY| PR[prepare_project]
    PR --> EX[execute_tasks]
    EX -->|FAILED| END
    EX -->|QUALITY_CHECK| QA[verify_deliverables]
    QA -->|REWORK| EX
    QA -->|COMPLETED| END
```

### Delivery Components
- **Handoff Contract:** Consumes `contracts/handoff.py` (`HandoffRequest`) from Growth and returns `HandoffResult` + `DeliveryResult`.
- **State (`DeliveryState`):** Tracks workflow IDs, project metadata, planned tasks, dependencies, resource requirements, feasibility, governance status, rework count, and untrusted/trusted provenance (`EvidenceRecord`).
- **Tools & Permissions (`ToolGateway`):** All Delivery tools (`create_project`, `create_task`, `execute_task`, `check_resource_availability`, `allocate_resource`, `inspect_deliverable`, `record_verification`, `update_project_status`) require `ToolGateway` authorization tokens; `allocate_resource` is `RiskLevel.MEDIUM` and requires explicit approval + budget compliance.
- **Simulator Status & Limitations:** No live Delivery simulator endpoint exists in the repository; `agents/delivery/tools/*` are deterministic in-memory adapters clearly labeled `"adapter": "simulated"`.

## Quick Start

```powershell
.\.venv\Scripts\Activate.ps1
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe run_competition_sim.py
```

### Running Growth -> Delivery End-to-End

```powershell
.\.venv\Scripts\python.exe -c "
from decimal import Decimal
from agents.growth import GrowthAgent, LeadProfile
from agents.delivery import DeliveryAgent

growth = GrowthAgent()
lead = LeadProfile(
    lead_id='L-001',
    company_name='Acme Corp',
    contact_name='Ada Lovelace',
    contact_email='ada@acme.example.com',
    estimated_budget=Decimal('8000'),
    deadline='2027-03-01',
    customer_accepted=True,
)
g_res = growth.run(lead, approved=True, run_id='e2e-1')

delivery = DeliveryAgent()
d_res = delivery.run(g_res['handoff'], resource_approved=True)
print('Delivery status:', d_res['status'], 'Project:', d_res['project_id'])
"
```

# AutoCorp

Modular multi-agent automation platform with governance gates, centralized tool execution, and structured handoff contracts.

## Project Structure

- `agents/growth/`: Growth agent (`GrowthAgent`), LangGraph workflow, state, prompts, schemas, and tools (`email_tools`, `crm_tools`, `quotation_tools`).
- `contracts/`: Shared `handoff` and `governance` contracts.
- `infrastructure/`: `ToolGateway`, `StateStore`, and `AuditLogger`.
- `config/`: Agent configuration (`growth.yaml`).
- `tests/`: Unit, workflow, and integration tests.

## Quick Start

```bash
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -r requirements.txt
pytest
```

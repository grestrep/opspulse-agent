# OpsPulse — Synthetic Incident Triage & Remediation Copilot

**Track:** Enterprise Agents  
**Framework:** Google Agent Development Kit (ADK-Python)

OpsPulse is a 100% synthetic multi-agent Site Reliability & Incident Triage copilot built for a fictional storefront (**Acme Cloud Retail**). It demonstrates production AgentOps patterns across tool design, context/memory management, multi-agent Flash/Pro orchestration, Human-in-the-Loop (HITL) approvals, OpenTelemetry observability with active PII redaction, automated golden-dataset evaluation, and Terraform IaC.

---

## Architecture Overview

```text
User Prompt
   │
   ▼  before_model_callback: security_input_guardrail (blocks prompt injection, logs sanitized intent)
┌──────────────────────────────────────────────────────────────────────────┐
│  App("opspulse") + EventsCompactionConfig(interval=4, overlap=1)         │
│  ┌────────────────────────────────────────────────────────────────────┐  │
│  │ triage_coordinator (LlmAgent · gemini-2.5-flash)                   │  │
│  │  • Tools: recall_incident_memory (async)                           │  │
│  │  • after_agent_callback: auto_save_session_to_memory (non-blocking)│  │
│  └───────────────┬───────────────────────────────────┬────────────────┘  │
│                  │ Read-only lookup                  │ Full triage/fix   │
│                  ▼                                   ▼                   │
│  ┌──────────────────────────────┐  ┌──────────────────────────────────┐  │
│  │ diagnostics_agent (Flash)    │  │ incident_response_pipeline       │  │
│  │  • fetch_service_telemetry   │  │ (SequentialAgent)                │  │
│  │  • search_incident_runbooks  │  │  1. pipeline_diagnostics (Flash) │  │
│  └──────────────────────────────┘  │  2. remediation_planner  (Pro)   │  │
│                                    │  3. remediation_executor (Flash) │  │
│                                    │     ↳ create_critical_incident   │  │
│                                    │     ↳ execute_service_rollback   │  │
│                                    │       [HITL Confirmation Gate]   │  │
│                                    └──────────────────────────────────┘  │
└──────────────────────────────────────────────────────────────────────────┘
   │
   ▼  after_model_callback: self_eval_output_guardrail (scrubs leaked PII) + Cloud Trace / JSON Logs
```

---

## AgentOps Design Map (5 Pillars)

| Pillar | Implementation | Key Files |
| :--- | :--- | :--- |
| **1. Tool & Interface Design** | Verb-noun tool names (`fetch_service_telemetry`, `search_incident_runbooks`, `create_critical_incident`, `execute_service_rollback`, `recall_incident_memory`), Google-style docstrings, Pydantic v2 JSON schemas, and structured `GuidedErrorOutput` recovery hints. | `opspulse/tools.py`, `opspulse/schemas.py` |
| **2. Context & Memory** | Explicit system prompt constitutions, ADK `EventsCompactionConfig` + tool-level log compaction, persistent `DatabaseSessionService` (SQLite) / `VertexAiSessionService` + `VertexAiMemoryBankService`, and non-blocking async `auto_save_session_to_memory`. | `opspulse/prompts.py`, `opspulse/memory.py`, `opspulse/agent.py` |
| **3. Orchestration & Logic** | Root coordinator routing to a fast read-only specialist or a 3-stage `SequentialAgent` pipeline; strategic **Flash vs. Pro** model routing; prompt-injection & PII output callbacks; native ADK `tool_context.request_confirmation(...)` HITL stops. | `opspulse/agent.py`, `opspulse/config.py`, `opspulse/callbacks.py`, `opspulse/tools.py` |
| **4. Observability & Tracing** | Cloud Logging–compatible JSON formatter (`RedactingJsonFormatter`), explicit `intent_recorded` vs. `outcome_recorded` telemetry, OpenTelemetry distributed spans (`traced_operation` + Cloud Trace exporter), and recursive `PIIRedactor`. | `opspulse/observability.py`, `opspulse/security.py`, `opspulse/callbacks.py` |
| **5. Infrastructure & CI/CD** | 5-case golden dataset (`evals/golden_evalset.json`) + offline `pytest` unit suite + live ADK `AgentEvaluator`, least-privilege Terraform IaC, `agents-cli` & `adk deploy` docs, GitHub Actions + Cloud Build CI/CD, and runtime Secret Manager injection (zero hardcoded keys). | `evals/`, `tests/`, `terraform/`, `.github/workflows/ci.yml`, `cloudbuild.yaml`, `opspulse/secrets.py`, `docs/DEPLOYMENT.md` |

---

## Quick Start (Local Development)

### 1. Create a Virtual Environment & Install Dependencies

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e ".[dev]"
```

### 2. Run Offline Unit Tests (Zero API Keys Required)

```bash
pytest -v tests/test_opspulse_unit.py
```

### 3. Run Locally with ADK Web UI or CLI

Copy `.env.example` to `.env` and supply either `GEMINI_API_KEY` (Express Mode) or `GOOGLE_GENAI_USE_VERTEXAI=True` + `GOOGLE_CLOUD_PROJECT` (Standard Mode with ADC):

```bash
cp .env.example .env

# Launch interactive ADK developer UI
adk web .

# Or run the persistent SQLite session CLI runner
python run_local.py
```

### 4. Run Golden Evaluation Suite & Deploy to GCP

```bash
# Run ADK golden dataset evaluation
adk eval opspulse evals/golden_evalset.json --config_file_path=evals/test_config.json
```

For Terraform provisioning, Secret Manager setup, and `google-agents-cli` / Vertex AI Agent Engine deployment instructions, see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

"""Multi-agent ADK orchestration and App-level EventsCompactionConfig for OpsPulse."""

from __future__ import annotations

from google.adk.agents import LlmAgent, SequentialAgent
from google.adk.apps import App
from google.adk.apps.compaction import EventsCompactionConfig

from opspulse.callbacks import (
    security_input_guardrail,
    self_eval_output_guardrail,
    tool_audit_after_callback,
    tool_policy_before_callback,
)
from opspulse.config import OpsPulseConfig, load_config
from opspulse.memory import auto_save_session_to_memory
from opspulse.observability import configure_observability
from opspulse.prompts import (
    COORDINATOR_CONSTITUTION,
    DIAGNOSTICS_CONSTITUTION,
    REMEDIATION_EXECUTOR_CONSTITUTION,
    REMEDIATION_PLANNER_CONSTITUTION,
)
from opspulse.tools import (
    create_critical_incident,
    execute_service_rollback,
    fetch_service_telemetry,
    recall_incident_memory,
    search_incident_runbooks,
)


def create_opspulse_app(config: OpsPulseConfig | None = None) -> tuple[App, LlmAgent]:
    """Construct the OpsPulse multi-agent ADK hierarchy and compaction-enabled App.

    Architecture:
      - `triage_coordinator` (Flash): Entry-point router + long-term memory recall.
      - `diagnostics_specialist` (Flash): Fast read-only telemetry & runbook lookup.
      - `incident_response_pipeline` (`SequentialAgent`):
          1. `pipeline_diagnostics` (Flash) -> writes `diagnostic_report` to session state.
          2. `remediation_planner` (Pro)    -> deep RCA & risk plan into `remediation_plan`.
          3. `remediation_executor` (Flash) -> executes ticket/rollback behind HITL gates.
    """
    cfg = config or load_config()
    configure_observability()

    diagnostics_specialist = LlmAgent(
        name="diagnostics_agent",
        model=cfg.fast_model,
        description="Read-only specialist for fast microservice telemetry and runbook lookups.",
        instruction=DIAGNOSTICS_CONSTITUTION,
        tools=[fetch_service_telemetry, search_incident_runbooks],
        output_key="diagnostic_report",
        before_model_callback=security_input_guardrail,
        after_model_callback=self_eval_output_guardrail,
        before_tool_callback=tool_policy_before_callback,
        after_tool_callback=tool_audit_after_callback,
    )

    pipeline_diagnostics = LlmAgent(
        name="pipeline_diagnostics_agent",
        model=cfg.fast_model,
        description="Stage 1 of incident pipeline: gathers compacted telemetry and runbooks.",
        instruction=DIAGNOSTICS_CONSTITUTION,
        tools=[fetch_service_telemetry, search_incident_runbooks],
        output_key="diagnostic_report",
        before_model_callback=security_input_guardrail,
        after_model_callback=self_eval_output_guardrail,
        before_tool_callback=tool_policy_before_callback,
        after_tool_callback=tool_audit_after_callback,
    )

    remediation_planner = LlmAgent(
        name="remediation_planner",
        model=cfg.reasoning_model,  # Pro tier for deep root-cause synthesis & risk assessment
        description="Stage 2 of incident pipeline: synthesizes root cause and remediation plan.",
        instruction=REMEDIATION_PLANNER_CONSTITUTION,
        output_key="remediation_plan",
        before_model_callback=security_input_guardrail,
        after_model_callback=self_eval_output_guardrail,
    )

    remediation_executor = LlmAgent(
        name="remediation_executor",
        model=cfg.fast_model,
        description="Stage 3 of incident pipeline: creates tickets and executes HITL-gated rollbacks.",
        instruction=REMEDIATION_EXECUTOR_CONSTITUTION,
        tools=[create_critical_incident, execute_service_rollback],
        before_model_callback=security_input_guardrail,
        after_model_callback=self_eval_output_guardrail,
        before_tool_callback=tool_policy_before_callback,
        after_tool_callback=tool_audit_after_callback,
        after_agent_callback=auto_save_session_to_memory,
    )

    incident_response_pipeline = SequentialAgent(
        name="incident_response_pipeline",
        description=(
            "End-to-end incident triage pipeline: diagnostics (Flash) -> root cause & "
            "remediation planning (Pro) -> HITL-gated execution (Flash)."
        ),
        sub_agents=[pipeline_diagnostics, remediation_planner, remediation_executor],
    )

    coordinator = LlmAgent(
        name="triage_coordinator",
        model=cfg.fast_model,
        description="Root OpsPulse coordinator routing queries between diagnostics and full remediation.",
        instruction=COORDINATOR_CONSTITUTION,
        tools=[recall_incident_memory],
        sub_agents=[diagnostics_specialist, incident_response_pipeline],
        before_model_callback=security_input_guardrail,
        after_model_callback=self_eval_output_guardrail,
        before_tool_callback=tool_policy_before_callback,
        after_tool_callback=tool_audit_after_callback,
        after_agent_callback=auto_save_session_to_memory,
    )

    adk_app = App(
        name=cfg.app_name,
        root_agent=coordinator,
        events_compaction_config=EventsCompactionConfig(
            compaction_interval=cfg.compaction_interval,
            overlap_size=cfg.compaction_overlap_size,
        ),
    )
    return adk_app, coordinator


# Standard ADK CLI discovery entry points (`adk web`, `adk run`, `adk eval`).
app, root_agent = create_opspulse_app()

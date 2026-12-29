"""Explicit Pydantic v2 JSON input/output schemas for OpsPulse tools and agent handoffs."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class SeverityLevel(str, Enum):
    """Standard incident severity levels."""

    SEV1 = "SEV-1"
    SEV2 = "SEV-2"
    SEV3 = "SEV-3"
    SEV4 = "SEV-4"


class ServiceTelemetryOutput(BaseModel):
    """Structured output contract returned by `fetch_service_telemetry`."""

    status: str = Field(description="Execution status: 'ok' or 'error'.")
    service_name: str = Field(description="Canonical synthetic microservice identifier.")
    current_version: str = Field(description="Currently deployed release version.")
    previous_stable_version: str = Field(description="Last known healthy release version.")
    error_rate_pct: float = Field(ge=0.0, le=100.0, description="5-minute rolling 5xx error rate (%).")
    p99_latency_ms: int = Field(ge=0, description="5-minute rolling p99 request latency in ms.")
    cpu_utilization_pct: float = Field(ge=0.0, le=100.0, description="Average container CPU utilization (%).")
    active_alerts: list[str] = Field(default_factory=list, description="Currently firing synthetic alert names.")
    compacted_error_logs: list[str] = Field(
        default_factory=list,
        description="PII-redacted, context-compacted sample of recent error log lines.",
    )
    omitted_log_count: int = Field(
        ge=0,
        description="Number of verbose log lines omitted to prevent context bloat.",
    )


class RunbookEntry(BaseModel):
    """Single matched operational runbook entry."""

    runbook_id: str = Field(description="Unique runbook identifier (e.g., RB-101).")
    title: str = Field(description="Human-readable runbook title.")
    service_name: str = Field(description="Service covered by this runbook.")
    symptoms: list[str] = Field(description="Typical observable failure signals.")
    recommended_steps: list[str] = Field(description="Ordered safe remediation actions.")
    requires_human_approval: bool = Field(
        description="Whether executing remediation requires explicit Human-in-the-Loop approval."
    )


class RunbookSearchOutput(BaseModel):
    """Structured output contract returned by `search_incident_runbooks`."""

    status: str = Field(description="Execution status: 'ok' or 'error'.")
    query: str = Field(description="Normalized search query.")
    matches: list[RunbookEntry] = Field(default_factory=list, description="Matched runbooks.")
    total_matches: int = Field(ge=0, description="Count of matching runbooks.")


class IncidentCreateOutput(BaseModel):
    """Structured output contract returned by `create_critical_incident`."""

    status: str = Field(description="'created', 'pending_confirmation', 'cancelled', or 'error'.")
    incident_id: str | None = Field(default=None, description="Generated incident identifier (e.g., INC-1001).")
    service_name: str = Field(description="Affected synthetic service.")
    severity: SeverityLevel = Field(description="Assigned incident severity.")
    summary: str = Field(description="PII-redacted incident summary.")
    message: str = Field(description="Human-readable action status or confirmation prompt.")


class RollbackOutput(BaseModel):
    """Structured output contract returned by `execute_service_rollback`."""

    status: str = Field(description="'rolled_back', 'pending_confirmation', 'cancelled', or 'error'.")
    service_name: str = Field(description="Target synthetic service.")
    from_version: str | None = Field(default=None, description="Version rolled back from.")
    target_version: str = Field(description="Target stable release version.")
    blast_radius: str = Field(description="Estimated service impact scope.")
    message: str = Field(description="Outcome summary or HITL approval prompt.")


class GuidedErrorOutput(BaseModel):
    """Structured guided recovery error returned when tool inputs fail validation."""

    status: str = Field(default="error", description="Always 'error'.")
    error_code: str = Field(description="Machine-readable error code (e.g., UNKNOWN_SERVICE).")
    message: str = Field(description="Clear explanation of what failed.")
    recovery_hint: str = Field(description="Actionable step the agent should take to recover.")
    available_options: list[str] = Field(
        default_factory=list,
        description="Valid options the agent can choose from on retry.",
    )


def export_tool_json_schemas() -> dict[str, dict[str, Any]]:
    """Return explicit JSON Schema definitions for all OpsPulse tool output contracts."""
    return {
        "ServiceTelemetryOutput": ServiceTelemetryOutput.model_json_schema(),
        "RunbookSearchOutput": RunbookSearchOutput.model_json_schema(),
        "IncidentCreateOutput": IncidentCreateOutput.model_json_schema(),
        "RollbackOutput": RollbackOutput.model_json_schema(),
        "GuidedErrorOutput": GuidedErrorOutput.model_json_schema(),
    }

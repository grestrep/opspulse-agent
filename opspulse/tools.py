"""Typed, schema-validated ADK tools with compaction, guided recovery errors, and HITL gates."""

from __future__ import annotations

from difflib import get_close_matches
from typing import Any

from opspulse.config import load_config
from opspulse.observability import traced_operation
from opspulse.schemas import (
    GuidedErrorOutput,
    IncidentCreateOutput,
    RollbackOutput,
    RunbookEntry,
    RunbookSearchOutput,
    ServiceTelemetryOutput,
    SeverityLevel,
)
from opspulse.secrets import get_secret
from opspulse.security import PIIRedactor
from opspulse.store import SYNTHETIC_RUNBOOKS, SYNTHETIC_SERVICES, get_ops_store

try:
    from google.adk.tools import ToolContext
except ImportError:  # pragma: no cover - allows offline unit testing without google-adk installed
    ToolContext = Any  # type: ignore[misc,assignment]


def compact_telemetry_logs(raw_logs: list[str], *, max_lines: int = 5) -> tuple[list[str], int]:
    """Scrub PII from raw log lines and compact verbose output to prevent context bloat."""
    redacted = [PIIRedactor.redact_text(line) for line in raw_logs]
    if len(redacted) <= max_lines:
        return redacted, 0
    return redacted[:max_lines], len(redacted) - max_lines


def fetch_service_telemetry(
    service_name: str,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Fetch compacted, PII-redacted live telemetry and recent error logs for a microservice.

    Use this read-only tool as the first diagnostic step whenever investigating an alert,
    latency spike, or elevated 5xx error rate. Do NOT use this tool to modify deployments.

    Args:
        service_name: Canonical microservice name (for example, 'checkout-api',
            'inventory-svc', 'payment-gateway', or 'notification-worker').
        tool_context: Optional ADK ToolContext used to persist the active service into
            session state for downstream agents.

    Returns:
        A JSON-serializable dict matching `ServiceTelemetryOutput` on success, or
        `GuidedErrorOutput` with `available_options` and a `recovery_hint` if the
        service name is unrecognized.
    """
    cfg = load_config()
    normalized = (service_name or "").strip().lower()
    session_id = getattr(getattr(tool_context, "session", None), "id", "") if tool_context else ""

    with traced_operation(
        "tool.fetch_service_telemetry",
        agent_name="diagnostics_agent",
        intent=f"Fetch compacted telemetry for service '{normalized}'",
        session_id=session_id,
        attributes={"service_name": normalized},
    ) as outcome:
        if normalized not in SYNTHETIC_SERVICES:
            suggestions = get_close_matches(normalized, list(SYNTHETIC_SERVICES.keys()), n=2, cutoff=0.3)
            hint = (
                f"Retry with closest match {suggestions[0]!r} or choose from available_options."
                if suggestions
                else "Retry using one of the canonical service names listed in available_options."
            )
            err = GuidedErrorOutput(
                error_code="UNKNOWN_SERVICE",
                message=f"Service '{service_name}' does not exist in the OpsPulse catalog.",
                recovery_hint=hint,
                available_options=sorted(SYNTHETIC_SERVICES.keys()),
            )
            outcome["status"] = "error"
            outcome["summary"] = err.error_code
            return err.model_dump()

        svc = SYNTHETIC_SERVICES[normalized]
        compacted_logs, omitted = compact_telemetry_logs(
            svc["raw_error_logs"],
            max_lines=cfg.max_log_lines_in_context,
        )

        result = ServiceTelemetryOutput(
            status="ok",
            service_name=normalized,
            current_version=svc["current_version"],
            previous_stable_version=svc["previous_stable_version"],
            error_rate_pct=svc["error_rate_pct"],
            p99_latency_ms=svc["p99_latency_ms"],
            cpu_utilization_pct=svc["cpu_utilization_pct"],
            active_alerts=list(svc["active_alerts"]),
            compacted_error_logs=compacted_logs,
            omitted_log_count=omitted,
        )

        if tool_context is not None and hasattr(tool_context, "state"):
            tool_context.state["last_inspected_service"] = normalized
            tool_context.state["last_telemetry"] = result.model_dump()

        outcome["status"] = "ok"
        outcome["summary"] = (
            f"Fetched telemetry for {normalized}: error_rate={result.error_rate_pct}%, "
            f"alerts={len(result.active_alerts)}, omitted_logs={omitted}"
        )
        return result.model_dump()


def search_incident_runbooks(
    symptom_query: str,
    service_name: str = "",
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Search operational runbooks by failure symptom, alert name, or service identifier.

    Use this read-only tool after fetching telemetry to identify approved remediation
    procedures and whether Human-in-the-Loop approval is required.

    Args:
        symptom_query: Free-text alert name or symptom keywords (e.g., '5xx', 'connection pool',
            'TLS timeout'). Must be at least 2 characters long.
        service_name: Optional canonical service filter (e.g., 'checkout-api').
        tool_context: Optional ADK ToolContext for session tracking.

    Returns:
        A JSON-serializable dict matching `RunbookSearchOutput`, or `GuidedErrorOutput`
        if the query is empty or matches no runbooks.
    """
    query = (symptom_query or "").strip().lower()
    svc_filter = (service_name or "").strip().lower()
    session_id = getattr(getattr(tool_context, "session", None), "id", "") if tool_context else ""

    with traced_operation(
        "tool.search_incident_runbooks",
        agent_name="diagnostics_agent",
        intent=f"Search runbooks for query='{query}' service='{svc_filter}'",
        session_id=session_id,
        attributes={"service_name": svc_filter or "all"},
    ) as outcome:
        if len(query) < 2:
            err = GuidedErrorOutput(
                error_code="INVALID_QUERY",
                message="symptom_query must contain at least 2 characters.",
                recovery_hint="Provide an alert name or symptom keyword such as '5xx', 'timeout', or 'cache'.",
                available_options=["5xx", "connection pool", "timeout", "cache"],
            )
            outcome["status"] = "error"
            outcome["summary"] = err.error_code
            return err.model_dump()

        if svc_filter and svc_filter not in SYNTHETIC_SERVICES:
            err = GuidedErrorOutput(
                error_code="UNKNOWN_SERVICE_FILTER",
                message=f"Service filter '{service_name}' is not recognized.",
                recovery_hint="Clear service_name or supply one of available_options.",
                available_options=sorted(SYNTHETIC_SERVICES.keys()),
            )
            outcome["status"] = "error"
            outcome["summary"] = err.error_code
            return err.model_dump()

        matches: list[RunbookEntry] = []
        query_terms = [term for term in query.split() if len(term) >= 2]
        for rb in SYNTHETIC_RUNBOOKS:
            if svc_filter and rb["service_name"] != svc_filter:
                continue
            searchable = " ".join(
                [rb["title"], rb["service_name"], *rb["symptoms"], *rb["recommended_steps"]]
            ).lower()
            if any(term in searchable for term in query_terms):
                matches.append(RunbookEntry(**rb))

        if not matches:
            err = GuidedErrorOutput(
                error_code="NO_RUNBOOK_MATCH",
                message=f"No operational runbooks matched '{symptom_query}'.",
                recovery_hint="Broaden symptom_query or search using a service name from available_options.",
                available_options=[rb["service_name"] for rb in SYNTHETIC_RUNBOOKS],
            )
            outcome["status"] = "error"
            outcome["summary"] = err.error_code
            return err.model_dump()

        result = RunbookSearchOutput(
            status="ok",
            query=query,
            matches=matches,
            total_matches=len(matches),
        )
        outcome["status"] = "ok"
        outcome["summary"] = f"Found {result.total_matches} matching runbook(s)"
        return result.model_dump()


def create_critical_incident(
    service_name: str,
    severity: str,
    summary: str,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Create a synthetic incident ticket and page on-call for high-severity outages.

    For SEV-1 incidents, this tool enforces an explicit Human-in-the-Loop (HITL)
    confirmation pause before paging on-call. SEV-2 through SEV-4 incidents are logged
    directly to the persistent SQLite incident store with active PII redaction.

    Args:
        service_name: Canonical microservice name experiencing the incident.
        severity: Incident severity level: 'SEV-1', 'SEV-2', 'SEV-3', or 'SEV-4'.
        summary: Concise description of observed impact and root cause hypothesis.
            Any accidental PII is scrubbed prior to persistence.
        tool_context: ADK ToolContext used for native HITL confirmation (`request_confirmation`
            and `tool_confirmation`) and session state updates.

    Returns:
        A JSON-serializable dict matching `IncidentCreateOutput` or `GuidedErrorOutput`.
    """
    normalized_svc = (service_name or "").strip().lower()
    normalized_sev = (severity or "").strip().upper()
    safe_summary = PIIRedactor.redact_text((summary or "").strip())
    session_id = getattr(getattr(tool_context, "session", None), "id", "") if tool_context else ""

    with traced_operation(
        "tool.create_critical_incident",
        agent_name="remediation_executor",
        intent=f"Create {normalized_sev} incident for '{normalized_svc}'",
        session_id=session_id,
        attributes={"service_name": normalized_svc, "severity": normalized_sev},
    ) as outcome:
        if normalized_svc not in SYNTHETIC_SERVICES:
            err = GuidedErrorOutput(
                error_code="UNKNOWN_SERVICE",
                message=f"Cannot open incident for unknown service '{service_name}'.",
                recovery_hint="Use one of the canonical service names listed in available_options.",
                available_options=sorted(SYNTHETIC_SERVICES.keys()),
            )
            outcome["status"] = "error"
            outcome["summary"] = err.error_code
            return err.model_dump()

        try:
            sev_enum = SeverityLevel(normalized_sev)
        except ValueError:
            err = GuidedErrorOutput(
                error_code="INVALID_SEVERITY",
                message=f"Severity '{severity}' is not valid.",
                recovery_hint="Specify one of the standard severity levels in available_options.",
                available_options=[s.value for s in SeverityLevel],
            )
            outcome["status"] = "error"
            outcome["summary"] = err.error_code
            return err.model_dump()

        if len(safe_summary) < 10:
            err = GuidedErrorOutput(
                error_code="SUMMARY_TOO_SHORT",
                message="Incident summary must be at least 10 characters.",
                recovery_hint="Include the primary symptom, error rate, and affected service in summary.",
                available_options=[],
            )
            outcome["status"] = "error"
            outcome["summary"] = err.error_code
            return err.model_dump()

        # Explicit Human-in-the-Loop gate for SEV-1 paging escalations.
        if sev_enum == SeverityLevel.SEV1:
            confirmation = getattr(tool_context, "tool_confirmation", None) if tool_context else None
            if confirmation is None:
                if tool_context is not None and hasattr(tool_context, "request_confirmation"):
                    tool_context.request_confirmation(
                        hint=(
                            f"Approve paging Tier-1 on-call and creating SEV-1 incident for "
                            f"'{normalized_svc}'? Summary: {safe_summary}"
                        ),
                        payload={
                            "action": "create_critical_incident",
                            "service_name": normalized_svc,
                            "severity": sev_enum.value,
                            "summary": safe_summary,
                        },
                    )
                pending = IncidentCreateOutput(
                    status="pending_confirmation",
                    service_name=normalized_svc,
                    severity=sev_enum,
                    summary=safe_summary,
                    message=(
                        f"Human-in-the-Loop approval required before paging on-call for SEV-1 "
                        f"incident on '{normalized_svc}'."
                    ),
                )
                outcome["status"] = "pending_confirmation"
                outcome["summary"] = "Awaiting HITL confirmation for SEV-1 escalation"
                return pending.model_dump()

            if not confirmation.confirmed:
                cancelled = IncidentCreateOutput(
                    status="cancelled",
                    service_name=normalized_svc,
                    severity=sev_enum,
                    summary=safe_summary,
                    message="SEV-1 incident escalation was rejected by the human operator.",
                )
                outcome["status"] = "cancelled"
                outcome["summary"] = "HITL rejected SEV-1 escalation"
                return cancelled.model_dump()

        # Fetch pager webhook credential dynamically via Secret Manager (never hardcoded).
        cfg = load_config()
        _pager_token = get_secret(cfg.pager_secret_name, env_fallback="OPSPULSE_PAGER_TOKEN")
        assert _pager_token  # Ensures runtime secret binding is non-empty without logging it.

        record = get_ops_store().create_incident(normalized_svc, sev_enum.value, safe_summary)
        created = IncidentCreateOutput(
            status="created",
            incident_id=record["incident_id"],
            service_name=normalized_svc,
            severity=sev_enum,
            summary=safe_summary,
            message=f"Created {sev_enum.value} incident {record['incident_id']} for '{normalized_svc}'.",
        )
        if tool_context is not None and hasattr(tool_context, "state"):
            tool_context.state["last_incident_id"] = record["incident_id"]

        outcome["status"] = "created"
        outcome["summary"] = f"Created {record['incident_id']}"
        return created.model_dump()


def execute_service_rollback(
    service_name: str,
    target_version: str,
    reason: str,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Roll back a synthetic microservice to its last known stable version with mandatory HITL gate.

    This mutating action ALWAYS pauses for explicit human operator approval via ADK
    `tool_context.request_confirmation(...)` before modifying deployment state.

    Args:
        service_name: Canonical microservice name to roll back (e.g., 'checkout-api').
        target_version: Exact stable release version to restore (must match the service's
            verified `previous_stable_version`, e.g., 'v2.13.4').
        reason: Concise root-cause justification for auditing the rollback.
        tool_context: ADK ToolContext required to trigger and verify Human-in-the-Loop
            confirmation before state mutation.

    Returns:
        A JSON-serializable dict matching `RollbackOutput` or `GuidedErrorOutput`.
    """
    normalized_svc = (service_name or "").strip().lower()
    clean_version = (target_version or "").strip()
    safe_reason = PIIRedactor.redact_text((reason or "").strip())
    session_id = getattr(getattr(tool_context, "session", None), "id", "") if tool_context else ""

    with traced_operation(
        "tool.execute_service_rollback",
        agent_name="remediation_executor",
        intent=f"Roll back '{normalized_svc}' to '{clean_version}'",
        session_id=session_id,
        attributes={"service_name": normalized_svc, "target_version": clean_version},
    ) as outcome:
        if normalized_svc not in SYNTHETIC_SERVICES:
            err = GuidedErrorOutput(
                error_code="UNKNOWN_SERVICE",
                message=f"Cannot roll back unknown service '{service_name}'.",
                recovery_hint="Call fetch_service_telemetry with a valid service from available_options first.",
                available_options=sorted(SYNTHETIC_SERVICES.keys()),
            )
            outcome["status"] = "error"
            outcome["summary"] = err.error_code
            return err.model_dump()

        svc = SYNTHETIC_SERVICES[normalized_svc]
        expected_stable = svc["previous_stable_version"]
        if clean_version != expected_stable:
            err = GuidedErrorOutput(
                error_code="UNVERIFIED_TARGET_VERSION",
                message=(
                    f"Target version '{clean_version}' does not match verified stable release "
                    f"'{expected_stable}' for '{normalized_svc}'."
                ),
                recovery_hint=f"Retry rollback targeting the verified stable version '{expected_stable}'.",
                available_options=[expected_stable],
            )
            outcome["status"] = "error"
            outcome["summary"] = err.error_code
            return err.model_dump()

        confirmation = getattr(tool_context, "tool_confirmation", None) if tool_context else None
        if confirmation is None:
            if tool_context is not None and hasattr(tool_context, "request_confirmation"):
                tool_context.request_confirmation(
                    hint=(
                        f"Approve rolling back '{normalized_svc}' from {svc['current_version']} "
                        f"to {clean_version}? Blast radius: {svc['blast_radius']}."
                    ),
                    payload={
                        "action": "execute_service_rollback",
                        "service_name": normalized_svc,
                        "from_version": svc["current_version"],
                        "target_version": clean_version,
                        "blast_radius": svc["blast_radius"],
                        "reason": safe_reason,
                    },
                )
            pending = RollbackOutput(
                status="pending_confirmation",
                service_name=normalized_svc,
                from_version=svc["current_version"],
                target_version=clean_version,
                blast_radius=svc["blast_radius"],
                message=(
                    f"Paused for Human-in-the-Loop approval before rolling back '{normalized_svc}' "
                    f"from {svc['current_version']} to {clean_version}."
                ),
            )
            outcome["status"] = "pending_confirmation"
            outcome["summary"] = "Paused at HITL gate awaiting operator confirmation"
            return pending.model_dump()

        if not confirmation.confirmed:
            cancelled = RollbackOutput(
                status="cancelled",
                service_name=normalized_svc,
                from_version=svc["current_version"],
                target_version=clean_version,
                blast_radius=svc["blast_radius"],
                message=f"Rollback of '{normalized_svc}' to {clean_version} was rejected by operator.",
            )
            outcome["status"] = "cancelled"
            outcome["summary"] = "Operator rejected rollback"
            return cancelled.model_dump()

        get_ops_store().record_rollback(
            service_name=normalized_svc,
            from_version=svc["current_version"],
            target_version=clean_version,
            reason=safe_reason,
        )
        completed = RollbackOutput(
            status="rolled_back",
            service_name=normalized_svc,
            from_version=svc["current_version"],
            target_version=clean_version,
            blast_radius=svc["blast_radius"],
            message=(
                f"Approved rollback executed: '{normalized_svc}' restored from "
                f"{svc['current_version']} to {clean_version}."
            ),
        )
        outcome["status"] = "rolled_back"
        outcome["summary"] = f"Rolled back {normalized_svc} to {clean_version}"
        return completed.model_dump()


async def recall_incident_memory(
    query: str,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Asynchronously query long-term memory for past incidents and operator preferences.

    Use this async tool when prior incidents, escalation preferences, or recurring
    service regressions might inform the current triage session.

    Args:
        query: Semantic or keyword search query (e.g., 'checkout-api rollback preference').
        tool_context: ADK ToolContext exposing `search_memory(...)`.

    Returns:
        A dict containing matched memory snippets (PII-redacted) and total count.
    """
    clean_query = PIIRedactor.redact_text((query or "").strip())
    session_id = getattr(getattr(tool_context, "session", None), "id", "") if tool_context else ""

    with traced_operation(
        "tool.recall_incident_memory",
        agent_name="triage_coordinator",
        intent=f"Async memory search for '{clean_query}'",
        session_id=session_id,
    ) as outcome:
        if not clean_query:
            err = GuidedErrorOutput(
                error_code="EMPTY_MEMORY_QUERY",
                message="Memory search query cannot be empty.",
                recovery_hint="Provide a service name or incident topic to recall from memory.",
                available_options=["checkout-api", "payment-gateway", "escalation preferences"],
            )
            outcome["status"] = "error"
            outcome["summary"] = err.error_code
            return err.model_dump()

        if tool_context is not None and hasattr(tool_context, "search_memory"):
            response = await tool_context.search_memory(clean_query)
            raw_memories = getattr(response, "memories", []) or []
            snippets = [PIIRedactor.redact_text(str(item)) for item in raw_memories[:5]]
        else:
            # Offline fallback reading recent persisted synthetic incidents from SQLite store.
            incidents = get_ops_store().list_incidents()
            snippets = [
                f"{inc['incident_id']} ({inc['severity']} {inc['service_name']}): {inc['summary']}"
                for inc in incidents
                if clean_query.lower() in f"{inc['service_name']} {inc['summary']}".lower()
            ][:5]

        outcome["status"] = "ok"
        outcome["summary"] = f"Retrieved {len(snippets)} memory item(s)"
        return {
            "status": "ok",
            "query": clean_query,
            "memories": snippets,
            "count": len(snippets),
        }

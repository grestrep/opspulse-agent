"""Structured JSON logging, intent-vs-outcome capture, and OpenTelemetry tracing."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from opspulse.config import load_config
from opspulse.security import PIIRedactor

try:
    from opentelemetry import trace
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter
    from opentelemetry.trace import Status, StatusCode

    _OTEL_AVAILABLE = True
except ImportError:  # pragma: no cover - fallback when opentelemetry isn't installed yet
    _OTEL_AVAILABLE = False
    trace = None  # type: ignore[assignment]
    Status = None  # type: ignore[assignment]
    StatusCode = None  # type: ignore[assignment]


class RedactingJsonFormatter(logging.Formatter):
    """Formats every log record as Cloud Logging-compatible JSON with active PII redaction."""

    def format(self, record: logging.LogRecord) -> str:
        trace_id = ""
        span_id = ""
        if _OTEL_AVAILABLE and trace is not None:
            current_span = trace.get_current_span()
            span_ctx = current_span.get_span_context() if current_span else None
            if span_ctx and span_ctx.is_valid:
                trace_id = format(span_ctx.trace_id, "032x")
                span_id = format(span_ctx.span_id, "016x")

        base_entry: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "severity": record.levelname,
            "logger": record.name,
            "message": PIIRedactor.redact_text(record.getMessage()),
            "trace_id": trace_id,
            "span_id": span_id,
        }

        # Attach structured telemetry fields (intent, outcome, agent, tool, latency, etc.)
        for field in (
            "event_type",
            "agent_name",
            "session_id",
            "tool_name",
            "intent",
            "outcome",
            "status",
            "latency_ms",
            "metadata",
        ):
            val = getattr(record, field, None)
            if val is not None:
                base_entry[field] = PIIRedactor.redact_payload(val)

        return json.dumps(base_entry, default=str)


def configure_observability(
    *,
    service_name: str = "opspulse-agent",
    enable_console_spans: bool = False,
) -> logging.Logger:
    """Initialize structured JSON logging and OpenTelemetry distributed tracing."""
    cfg = load_config()
    logger = logging.getLogger("opspulse")
    logger.setLevel(getattr(logging, cfg.log_level.upper(), logging.INFO))

    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(RedactingJsonFormatter())
        logger.addHandler(handler)
        logger.propagate = False

    if _OTEL_AVAILABLE and trace is not None:
        current_provider = trace.get_tracer_provider()
        if not isinstance(current_provider, TracerProvider):
            resource = Resource.create({"service.name": service_name})
            provider = TracerProvider(resource=resource)

            if cfg.enable_cloud_trace and cfg.project_id:
                try:  # pragma: no cover - requires live GCP credentials
                    from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter

                    provider.add_span_processor(
                        BatchSpanProcessor(CloudTraceSpanExporter(project_id=cfg.project_id))
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "Cloud Trace exporter unavailable; continuing with local tracer.",
                        extra={"event_type": "otel_init_warning", "metadata": {"error": str(exc)}},
                    )
            elif enable_console_spans:
                provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))

            trace.set_tracer_provider(provider)

    return logger


def get_tracer(name: str = "opspulse") -> Any:
    """Return an OpenTelemetry tracer when available, or None in minimal stdlib mode."""
    if _OTEL_AVAILABLE and trace is not None:
        return trace.get_tracer(name)
    return None


@contextmanager
def traced_operation(
    operation_name: str,
    *,
    agent_name: str,
    intent: str,
    session_id: str = "",
    attributes: dict[str, Any] | None = None,
) -> Iterator[dict[str, Any]]:
    """Trace an agent or tool step with OpenTelemetry and log sanitized intent vs. outcome."""
    logger = configure_observability()
    start_ns = time.perf_counter_ns()
    safe_attrs = PIIRedactor.redact_payload(attributes or {})
    safe_intent = PIIRedactor.redact_text(intent)
    outcome_holder: dict[str, Any] = {"status": "ok", "summary": ""}

    logger.info(
        f"Starting {operation_name}",
        extra={
            "event_type": "intent_recorded",
            "agent_name": agent_name,
            "session_id": session_id,
            "intent": safe_intent,
            "metadata": safe_attrs,
        },
    )

    tracer = get_tracer("opspulse")
    if tracer is not None:
        with tracer.start_as_current_span(operation_name) as span:
            span.set_attribute("opspulse.agent_name", agent_name)
            span.set_attribute("opspulse.intent", safe_intent)
            if session_id:
                span.set_attribute("opspulse.session_id", session_id)
            for key, val in safe_attrs.items():
                span.set_attribute(f"opspulse.{key}", str(val))
            try:
                yield outcome_holder
                if Status is not None and StatusCode is not None:
                    span.set_status(Status(StatusCode.OK))
            except Exception as exc:
                outcome_holder["status"] = "error"
                outcome_holder["summary"] = PIIRedactor.redact_text(str(exc))
                if Status is not None and StatusCode is not None:
                    span.set_status(Status(StatusCode.ERROR, outcome_holder["summary"]))
                raise
            finally:
                latency_ms = round((time.perf_counter_ns() - start_ns) / 1_000_000, 2)
                span.set_attribute("opspulse.outcome_status", str(outcome_holder.get("status", "ok")))
                span.set_attribute(
                    "opspulse.outcome_summary",
                    PIIRedactor.redact_text(str(outcome_holder.get("summary", ""))),
                )
                span.set_attribute("opspulse.latency_ms", latency_ms)
                logger.info(
                    f"Completed {operation_name}",
                    extra={
                        "event_type": "outcome_recorded",
                        "agent_name": agent_name,
                        "session_id": session_id,
                        "intent": safe_intent,
                        "outcome": outcome_holder,
                        "status": outcome_holder.get("status", "ok"),
                        "latency_ms": latency_ms,
                    },
                )
    else:
        try:
            yield outcome_holder
        except Exception as exc:
            outcome_holder["status"] = "error"
            outcome_holder["summary"] = PIIRedactor.redact_text(str(exc))
            raise
        finally:
            latency_ms = round((time.perf_counter_ns() - start_ns) / 1_000_000, 2)
            logger.info(
                f"Completed {operation_name}",
                extra={
                    "event_type": "outcome_recorded",
                    "agent_name": agent_name,
                    "session_id": session_id,
                    "intent": safe_intent,
                    "outcome": outcome_holder,
                    "status": outcome_holder.get("status", "ok"),
                    "latency_ms": latency_ms,
                },
            )

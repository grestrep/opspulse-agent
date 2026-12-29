"""Runtime configuration and strategic model routing for OpsPulse."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class OpsPulseConfig:
    """Centralized configuration loaded strictly from environment variables."""

    app_name: str = "opspulse"
    project_id: str = os.getenv("GOOGLE_CLOUD_PROJECT", "")
    location: str = os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1")
    use_vertex_ai: bool = os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "False").lower() == "true"

    # Strategic model routing:
    # - fast_model (Flash): low-latency routing, telemetry lookups, schema-bound tool execution
    # - reasoning_model (Pro): deep root-cause correlation, blast-radius analysis, remediation planning
    fast_model: str = os.getenv("OPSPULSE_FAST_MODEL", "gemini-2.5-flash")
    reasoning_model: str = os.getenv("OPSPULSE_REASONING_MODEL", "gemini-2.5-pro")

    # Session & memory configuration
    session_db_url: str = os.getenv(
        "OPSPULSE_SESSION_DB_URL",
        "sqlite+aiosqlite:///./data/opspulse_sessions.db",
    )
    agent_engine_id: str = os.getenv("OPSPULSE_AGENT_ENGINE_ID", "")

    # Context compaction parameters
    compaction_interval: int = int(os.getenv("OPSPULSE_COMPACTION_INTERVAL", "4"))
    compaction_overlap_size: int = int(os.getenv("OPSPULSE_COMPACTION_OVERLAP", "1"))
    max_log_lines_in_context: int = int(os.getenv("OPSPULSE_MAX_LOG_LINES", "5"))

    # Secret Manager & observability
    pager_secret_name: str = os.getenv("OPSPULSE_API_SECRET_NAME", "opspulse-pager-webhook-token")
    enable_cloud_trace: bool = os.getenv("OPSPULSE_ENABLE_CLOUD_TRACE", "false").lower() == "true"
    log_level: str = os.getenv("OPSPULSE_LOG_LEVEL", "INFO")


def load_config() -> OpsPulseConfig:
    """Return a fresh configuration snapshot from the current environment."""
    return OpsPulseConfig(
        project_id=os.getenv("GOOGLE_CLOUD_PROJECT", ""),
        location=os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1"),
        use_vertex_ai=os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "False").lower() == "true",
        fast_model=os.getenv("OPSPULSE_FAST_MODEL", "gemini-2.5-flash"),
        reasoning_model=os.getenv("OPSPULSE_REASONING_MODEL", "gemini-2.5-pro"),
        session_db_url=os.getenv(
            "OPSPULSE_SESSION_DB_URL",
            "sqlite+aiosqlite:///./data/opspulse_sessions.db",
        ),
        agent_engine_id=os.getenv("OPSPULSE_AGENT_ENGINE_ID", ""),
        compaction_interval=int(os.getenv("OPSPULSE_COMPACTION_INTERVAL", "4")),
        compaction_overlap_size=int(os.getenv("OPSPULSE_COMPACTION_OVERLAP", "1")),
        max_log_lines_in_context=int(os.getenv("OPSPULSE_MAX_LOG_LINES", "5")),
        pager_secret_name=os.getenv("OPSPULSE_API_SECRET_NAME", "opspulse-pager-webhook-token"),
        enable_cloud_trace=os.getenv("OPSPULSE_ENABLE_CLOUD_TRACE", "false").lower() == "true",
        log_level=os.getenv("OPSPULSE_LOG_LEVEL", "INFO"),
    )

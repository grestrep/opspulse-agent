"""Persistent session storage, long-term memory factory, and async memory persistence."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

from opspulse.config import OpsPulseConfig, load_config
from opspulse.observability import traced_operation

logger = logging.getLogger("opspulse.memory")

# Track background async memory tasks so they are never garbage-collected mid-flight.
_BACKGROUND_MEMORY_TASKS: set[asyncio.Task[Any]] = set()


def build_session_service(config: OpsPulseConfig | None = None) -> Any:
    """Create a persistent ADK session service.

    - Production (GCP + Agent Engine ID): uses `VertexAiSessionService`.
    - Local / Staging: uses SQLite-backed `DatabaseSessionService` so multi-turn
      session history survives process restarts.
    """
    cfg = config or load_config()
    if cfg.use_vertex_ai and cfg.project_id and cfg.agent_engine_id:
        from google.adk.sessions import VertexAiSessionService

        return VertexAiSessionService(
            project=cfg.project_id,
            location=cfg.location,
            agent_engine_id=cfg.agent_engine_id,
        )

    from google.adk.sessions import DatabaseSessionService

    if cfg.session_db_url.startswith("sqlite"):
        Path("./data").mkdir(parents=True, exist_ok=True)
    return DatabaseSessionService(db_url=cfg.session_db_url)


def build_memory_service(config: OpsPulseConfig | None = None) -> Any:
    """Create a long-term ADK memory service.

    - Production (GCP + Agent Engine ID): uses `VertexAiMemoryBankService` for
      semantic cross-session recall.
    - Local / Dev: uses `InMemoryMemoryService`.
    """
    cfg = config or load_config()
    if cfg.use_vertex_ai and cfg.project_id and cfg.agent_engine_id:
        from google.adk.memory import VertexAiMemoryBankService

        return VertexAiMemoryBankService(
            project=cfg.project_id,
            location=cfg.location,
            agent_engine_id=cfg.agent_engine_id,
        )

    from google.adk.memory import InMemoryMemoryService

    return InMemoryMemoryService()


async def _persist_session_async(callback_context: Any) -> None:
    """Execute non-blocking session-to-memory ingestion with OpenTelemetry tracing."""
    agent_name = getattr(callback_context, "agent_name", "opspulse")
    session_id = getattr(getattr(callback_context, "session", None), "id", "")
    with traced_operation(
        "memory.add_session_to_memory",
        agent_name=agent_name,
        intent="Asynchronously persist completed session context to long-term memory",
        session_id=session_id,
    ) as outcome:
        try:
            await callback_context.add_session_to_memory()
            outcome["status"] = "ok"
            outcome["summary"] = "Session persisted to long-term memory"
        except Exception as exc:
            outcome["status"] = "error"
            outcome["summary"] = f"Async memory save skipped: {exc}"
            logger.warning(
                "Background memory persistence encountered an error.",
                extra={"event_type": "memory_save_error", "metadata": {"error": str(exc)}},
            )


async def auto_save_session_to_memory(callback_context: Any) -> None:
    """ADK `after_agent_callback` that schedules non-blocking async memory ingestion.

    Runs memory ingestion as a background `asyncio.Task` when an event loop is active
    so end-user response latency is not blocked by long-term memory extraction.
    """
    invocation_ctx = getattr(callback_context, "_invocation_context", None) or getattr(
        callback_context, "invocation_context", None
    )
    memory_service = getattr(invocation_ctx, "memory_service", None) if invocation_ctx else None
    if memory_service is None or not hasattr(callback_context, "add_session_to_memory"):
        return None

    task = asyncio.create_task(_persist_session_async(callback_context))
    _BACKGROUND_MEMORY_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_MEMORY_TASKS.discard)
    return None

"""OpsPulse synthetic multi-agent incident triage copilot package."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from opspulse.agent import app, root_agent

__all__ = ["app", "root_agent"]


def __getattr__(name: str) -> Any:
    """Lazily expose ADK `app` and `root_agent` so offline unit tests can import submodules."""
    if name in ("app", "root_agent"):
        from opspulse import agent as _agent

        return getattr(_agent, name)
    raise AttributeError(f"module 'opspulse' has no attribute {name!r}")

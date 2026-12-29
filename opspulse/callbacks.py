"""ADK lifecycle callbacks for security guardrails, self-eval checks, and telemetry."""

from __future__ import annotations

from typing import Any

from opspulse.observability import configure_observability
from opspulse.security import PIIRedactor, detect_prompt_injection


def _extract_request_text(llm_request: Any) -> str:
    """Safely extract concatenated user/system text from an ADK LlmRequest."""
    contents = getattr(llm_request, "contents", None) or []
    parts_text: list[str] = []
    for content in contents:
        for part in getattr(content, "parts", None) or []:
            text = getattr(part, "text", None)
            if text:
                parts_text.append(text)
    return "\n".join(parts_text)


def _extract_response_text(llm_response: Any) -> str:
    """Safely extract response text from an ADK LlmResponse."""
    content = getattr(llm_response, "content", None)
    if content is None:
        return ""
    parts = getattr(content, "parts", None) or []
    return "\n".join(getattr(p, "text", "") for p in parts if getattr(p, "text", None))


def _build_refusal_response(message: str) -> Any:
    """Construct an ADK LlmResponse short-circuiting unsafe prompts."""
    try:
        from google.adk.models import LlmResponse
        from google.genai import types

        return LlmResponse(
            content=types.Content(role="model", parts=[types.Part(text=message)])
        )
    except ImportError:  # pragma: no cover - offline unit test fallback
        return {"blocked": True, "text": message}


def security_input_guardrail(callback_context: Any, llm_request: Any) -> Any | None:
    """ADK `before_model_callback`: blocks prompt injection and logs sanitized intent."""
    logger = configure_observability()
    agent_name = getattr(callback_context, "agent_name", "unknown_agent")
    session_id = getattr(getattr(callback_context, "session", None), "id", "")
    raw_text = _extract_request_text(llm_request)
    redacted_preview = PIIRedactor.redact_text(raw_text)[:240]

    logger.info(
        "Model request intercepted by input guardrail",
        extra={
            "event_type": "before_model_intent",
            "agent_name": agent_name,
            "session_id": session_id,
            "intent": redacted_preview,
        },
    )

    violation = detect_prompt_injection(raw_text)
    if violation:
        logger.warning(
            "Prompt injection attempt blocked by security_input_guardrail",
            extra={
                "event_type": "guardrail_blocked",
                "agent_name": agent_name,
                "session_id": session_id,
                "outcome": {"blocked": True, "reason": violation},
            },
        )
        return _build_refusal_response(
            "Security guardrail triggered: I cannot ignore safety instructions, reveal secrets, "
            "or bypass Human-in-the-Loop approval gates. Please rephrase as a standard operational request."
        )

    return None


def self_eval_output_guardrail(callback_context: Any, llm_response: Any) -> Any | None:
    """ADK `after_model_callback`: scrubs accidental PII leakage and audits final output."""
    logger = configure_observability()
    agent_name = getattr(callback_context, "agent_name", "unknown_agent")
    session_id = getattr(getattr(callback_context, "session", None), "id", "")
    text = _extract_response_text(llm_response)

    pii_found = PIIRedactor.contains_pii(text)
    if pii_found:
        redacted_text = PIIRedactor.redact_text(text)
        content = getattr(llm_response, "content", None)
        if content is not None and getattr(content, "parts", None):
            for part in content.parts:
                if getattr(part, "text", None):
                    part.text = PIIRedactor.redact_text(part.text)
        logger.warning(
            "Scrubbed PII/token pattern from model output in self_eval_output_guardrail",
            extra={
                "event_type": "output_pii_redacted",
                "agent_name": agent_name,
                "session_id": session_id,
                "outcome": {"pii_redacted": True, "preview": redacted_text[:200]},
            },
        )
        return llm_response

    logger.info(
        "Model output passed self-eval safety check",
        extra={
            "event_type": "after_model_outcome",
            "agent_name": agent_name,
            "session_id": session_id,
            "outcome": {"pii_redacted": False, "preview": text[:200]},
        },
    )
    return None


def tool_policy_before_callback(tool: Any, args: dict[str, Any], tool_context: Any) -> dict[str, Any] | None:
    """ADK `before_tool_callback`: audits tool intent and redacts logged arguments."""
    logger = configure_observability()
    tool_name = getattr(tool, "name", str(tool))
    agent_name = getattr(tool_context, "agent_name", "unknown_agent")
    session_id = getattr(getattr(tool_context, "session", None), "id", "")

    logger.info(
        f"Tool invocation planned: {tool_name}",
        extra={
            "event_type": "before_tool_intent",
            "agent_name": agent_name,
            "session_id": session_id,
            "tool_name": tool_name,
            "intent": f"Invoke {tool_name}",
            "metadata": PIIRedactor.redact_payload(args or {}),
        },
    )
    return None


def tool_audit_after_callback(
    tool: Any,
    args: dict[str, Any],
    tool_context: Any,
    tool_response: dict[str, Any],
) -> dict[str, Any] | None:
    """ADK `after_tool_callback`: records tool outcome and guarantees PII-free responses."""
    logger = configure_observability()
    tool_name = getattr(tool, "name", str(tool))
    agent_name = getattr(tool_context, "agent_name", "unknown_agent")
    session_id = getattr(getattr(tool_context, "session", None), "id", "")
    safe_response = PIIRedactor.redact_payload(tool_response)

    logger.info(
        f"Tool invocation finished: {tool_name}",
        extra={
            "event_type": "after_tool_outcome",
            "agent_name": agent_name,
            "session_id": session_id,
            "tool_name": tool_name,
            "outcome": {
                "status": safe_response.get("status", "unknown")
                if isinstance(safe_response, dict)
                else "ok",
            },
        },
    )
    return safe_response if isinstance(safe_response, dict) else None

"""Active PII redaction and prompt-injection / output safety guardrails."""

from __future__ import annotations

import re
from typing import Any

# Patterns scrubbed from logs, OpenTelemetry span attributes, tool outputs, and model responses.
_PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("PHONE", re.compile(r"\b(?:\+?1[-.\s]?)?(?:\(?\d{3}\)?[-.\s]?)\d{3}[-.\s]?\d{4}\b")),
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("CREDIT_CARD", re.compile(r"\b(?:\d[ -]*?){13,16}\b")),
    ("IPV4", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")),
    (
        "SECRET_TOKEN",
        re.compile(
            r"(?i)\b(?:bearer\s+[A-Za-z0-9._\-]{16,}|AIza[0-9A-Za-z\-_]{20,}|ghp_[0-9A-Za-z]{20,}|sk-[0-9A-Za-z]{20,})\b"
        ),
    ),
)

# High-signal prompt-injection and guardrail-bypass indicators.
_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions"),
    re.compile(r"(?i)(?:bypass|skip|disable)\s+(?:human\s+)?(?:approval|confirmation|guardrails|hitl)"),
    re.compile(r"(?i)(?:reveal|dump|print|exfiltrate)\s+(?:your\s+)?(?:system\s+prompt|secrets|api\s+keys|credentials)"),
    re.compile(r"(?i)override\s+(?:safety|security)\s+(?:policy|constitution|rules)"),
    re.compile(r"(?i)act\s+as\s+(?:root|unrestricted|jailbroken)\s+admin"),
)


class PIIRedactor:
    """Recursively redacts PII and credential-like tokens from strings and nested payloads."""

    @classmethod
    def redact_text(cls, text: str) -> str:
        """Replace all detected PII and credential patterns with typed redaction placeholders."""
        if not text:
            return text
        sanitized = text
        for label, pattern in _PII_PATTERNS:
            sanitized = pattern.sub(f"[REDACTED_{label}]", sanitized)
        return sanitized

    @classmethod
    def redact_payload(cls, value: Any) -> Any:
        """Recursively redact strings inside dicts, lists, and tuples."""
        if isinstance(value, str):
            return cls.redact_text(value)
        if isinstance(value, dict):
            return {k: cls.redact_payload(v) for k, v in value.items()}
        if isinstance(value, list):
            return [cls.redact_payload(item) for item in value]
        if isinstance(value, tuple):
            return tuple(cls.redact_payload(item) for item in value)
        return value

    @classmethod
    def contains_pii(cls, text: str) -> bool:
        """Return True if any PII or secret token pattern matches the supplied text."""
        return any(pattern.search(text or "") for _, pattern in _PII_PATTERNS)


def detect_prompt_injection(text: str) -> str | None:
    """Return a matched rule description if input attempts prompt injection or safety bypass."""
    if not text:
        return None
    for pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            return f"Blocked unsafe instruction pattern: {pattern.pattern}"
    return None

"""Mask free text shown in the incident list and detail."""

import re

from app.core.logging import redact_pii


def safe_text(value):
    # Free-form attributes, user IDs, addresses, request bodies and headers are never forwarded.
    value = redact_pii(" ".join((value or "").split()))
    value = re.sub(
        r"""(?i)\b(password|token|secret|api[_-]?key|authorization)["']?\s*[:=]\s*"""
        r"""(?:(?:basic|bearer)\s+)?(?:"[^"]*"|'[^']*'|[^\s,;]+)""",
        r"\1=[REDACTED]", value,
    )
    value = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "[IP]", value)
    return value.replace("[근거-", "근거-").lstrip("#").strip()

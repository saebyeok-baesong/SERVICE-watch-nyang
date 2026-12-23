"""Safe, per-attempt diagnostics. Never store the exception, model text or log contents."""

import re

from pydantic import ValidationError

from app.llm.errors import LLMError

# Also recognize common misspellings and display labels. Other model strings are untrusted.
_CODE = re.compile(r"(?:[A-Za-z]{1,3}[-_]?[0-9]{1,6}|\[?근거[- ]?[0-9]{1,6}\]?)")


class CitationError(LLMError):
    def __init__(self, code, issues):
        super().__init__(code, "분석 항목의 인용 근거를 확인해 주세요.")
        self.issues = issues


def issue(section, slot, allowed, invalid=(), *, reason="invalid", paragraph=None):
    def safe_codes(values):
        return list(dict.fromkeys(v for v in values if isinstance(v, str) and _CODE.fullmatch(v)))

    return {
        "section": section, "slot": slot, "paragraph": paragraph, "reason": reason,
        "invalid_refs": safe_codes(invalid), "allowed_refs": safe_codes(allowed),
        "redacted": any(not isinstance(v, str) or not _CODE.fullmatch(v) for v in invalid),
    }


def validation_issues(error, choices, *, daily=False):
    """Extract only known citation fields from a failed structured response."""
    while error is not None and not isinstance(error, ValidationError):
        error = error.__cause__
    if error is None:
        return []
    issues = []
    for item in error.errors(include_url=False, include_context=False):
        path = item["loc"]
        if len(path) < (3 if daily else 2):
            continue
        section, slot = path[0], path[2 if daily else 1]
        allowed = choices.get((section, slot))
        if allowed is None:
            continue
        paragraph = path[1] + 1 if daily and isinstance(path[1], int) else None
        value = item.get("input")
        # A missing-field error's input is the *whole parent*. Never copy it.
        if item["type"] in {"missing", "too_short"} or value is None:
            reason, invalid = "missing", []
        elif item["type"] == "too_long":
            reason, invalid = "limit", []
        else:
            reason, invalid = "invalid", [value]
        issues.append(issue(section, slot, allowed, invalid, reason=reason, paragraph=paragraph))
    return issues

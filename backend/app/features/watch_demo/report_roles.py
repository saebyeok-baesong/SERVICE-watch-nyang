"""Report permissions for the authenticated service, independent of log areas."""

REPORT_ROLES = {
    "author": ("WATCH_REPORT_AUTHOR", "보고서 작성 담당자"),
    "first": ("WATCH_REPORT_FIRST", "보고서 1차 결재자"),
    "second": ("WATCH_REPORT_FINAL", "보고서 2차 최종 결재자"),
}

# Supplemental permission, never an actor or a candidate role.
FIRST_FINALIZE_ROLE = "WATCH_REPORT_FIRST_FINALIZE"


def may_finalize_first(roles: set[str] | frozenset[str]) -> bool:
    return REPORT_ROLES["first"][0] in roles and FIRST_FINALIZE_ROLE in roles

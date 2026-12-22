"""Report permissions for the local authenticated service, independent of log areas."""

REPORT_ROLES = {
    "author": ("WATCH_REPORT_AUTHOR", "보고서 작성 담당자"),
    "first": ("WATCH_REPORT_FIRST", "보고서 1차 결재자"),
    "second": ("WATCH_REPORT_FINAL", "보고서 2차 최종 결재자"),
}

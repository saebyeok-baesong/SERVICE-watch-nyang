type ReportTitle = { report_no: string; revision_no: number; title: string };

// 결재 검증에 쓰이는 판별 원문은 유지하고, 두 판을 표시할 때만 시연용 접두어를 숨긴다.
export function reportDisplayTitle({ report_no, revision_no, title }: ReportTitle) {
  if (report_no === "RPT-I-INC-20261221-903" && (revision_no === 1 || revision_no === 2)) {
    return title.replace(/^\[샘플\]\s*/, "");
  }
  return title;
}

import type { Role } from "./_data";
import type { HomeCollection, HomeIncidents, HomeMetricComparison } from "./homeData";
import type { HomeReport } from "./HomeReports";

const HOME_REPORT_DATE = "2026-12-17";
const previousDay = new Date(`${HOME_REPORT_DATE}T00:00:00Z`);
previousDay.setUTCDate(previousDay.getUTCDate() - 1);
const earlierDate = previousDay.toISOString().slice(0, 10);
const dayNumber = HOME_REPORT_DATE.replaceAll("-", "");
const earlierNumber = earlierDate.replaceAll("-", "");

export const MOCK_COLLECTIONS: HomeCollection[] = [
  { target: "infrastructure", status: "complete", count: 6, last_received_at: `${HOME_REPORT_DATE}T10:36:00+09:00` },
  { target: "security", status: "complete", count: 3, last_received_at: `${HOME_REPORT_DATE}T10:14:00+09:00` },
  { target: "security_incident", status: "complete", count: 1, last_received_at: null },
];

export const MOCK_INCIDENTS: HomeIncidents = {
  open_incidents: [
    { incident_id: `SEC-${earlierNumber}-901`, title: "로그인 실패 증가", domain: "security", severity: "P3",
      status: "investigating", detected_at: `${earlierDate}T16:45:00+09:00`, earlier: true },
  ],
  completed_incidents: [
    { incident_id: `INC-${dayNumber}-901`, title: "API 응답 오류", domain: "infrastructure", severity: "P3",
      status: "resolved", detected_at: `${HOME_REPORT_DATE}T10:10:00+09:00`, earlier: false },
  ],
};

export const MOCK_METRICS: HomeMetricComparison = {
  metrics: [
    { metric_name: "request_count", status: "available", value: 100, numerator: null, denominator: null },
    { metric_name: "http_5xx_rate", status: "available", value: 3, numerator: 3, denominator: 100 },
    { metric_name: "login_failure_count", status: "available", value: 12, numerator: null, denominator: null },
  ],
  previous_metrics: [
    { metric_name: "request_count", status: "available", value: 80, numerator: null, denominator: null },
    { metric_name: "http_5xx_rate", status: "available", value: 2.5, numerator: 2, denominator: 80 },
    { metric_name: "login_failure_count", status: "available", value: 7, numerator: null, denominator: null },
  ],
};

type MockReport = HomeReport & {
  mock: true;
  report_stage: "final" | null;
  body_markdown: string;
  appendix_markdown: null;
  source_type: "system";
};

const MOCK_REPORTS: { report: MockReport; previewAssignee?: Role }[] = [
  { report: {
    report_no: `RPT-D-${dayNumber}`, kind: "daily", report_date: HOME_REPORT_DATE,
    revision_no: 0, title: `일일 종합 보고서 · ${HOME_REPORT_DATE}`, status: "completed", pending_step: null,
    my_task: null, mock: true, report_stage: null, appendix_markdown: null, source_type: "system",
    body_markdown: "## 요약\n가상 요청 100건 중 서버 오류가 3건 발생했습니다.\n\n## 확인 사항\n반복된 로그인 실패는 추가 확인 대상으로 분류했습니다.",
  } },
  { previewAssignee: "infra", report: {
    report_no: `RPT-I-INC-${dayNumber}-901`, kind: "incident", report_date: null,
    revision_no: 0, title: "API 응답 오류 긴급 보고서", status: "approval_pending", pending_step: 1,
    my_task: "approve", mock: true, report_stage: "final", appendix_markdown: null, source_type: "system",
    body_markdown: "## 장애 요약\n일부 API 요청에서 서버 오류가 발생했습니다.\n\n## 조치 결과\n복구 후 API 응답을 확인했습니다.",
  } },
  { previewAssignee: "security", report: {
    report_no: `RPT-D-${earlierNumber}`, kind: "daily", report_date: earlierDate,
    revision_no: 0, title: `일일 종합 보고서 · ${earlierDate}`, status: "rejected", pending_step: null,
    my_task: "revise", mock: true, report_stage: null, appendix_markdown: null, source_type: "system",
    body_markdown: "## 반려 사유\n로그인 실패와 관련된 영향 범위와 조치 결과를 더 구체적으로 작성해야 합니다.",
  } },
];

export function mockHomeReports(previewRole?: Role): HomeReport[] {
  return MOCK_REPORTS.map(({ report, previewAssignee }) => ({
    ...report,
    my_task: previewAssignee && previewAssignee === previewRole ? report.my_task : null,
  }));
}

export function mockHomeReport(reportNo: string) {
  return MOCK_REPORTS.find(({ report }) => report.report_no === reportNo)?.report;
}

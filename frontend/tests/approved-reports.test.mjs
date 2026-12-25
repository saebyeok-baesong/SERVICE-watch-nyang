import assert from "node:assert/strict";
import test from "node:test";

import { approvalLists, filterApprovals, recentWeek } from "../src/app/watch/reports/approvedFilters.ts";

const reports = [
  { report_no: "RPT-D-20261231", approved_at: "2026-12-31T15:00:00Z", kind: "daily", title: "일일 종합 보고서" },
  { report_no: "RPT-I-INF-20261222-003", approved_at: "2027-01-01T23:59:59+09:00", kind: "incident", title: "결제 API 오류" },
  { report_no: "RPT-I-SEC-20261225-001", approved_at: "2026-12-25T14:59:59Z", kind: "incident", title: "로그인 오류" },
  { report_no: "RPT-D-20261225", approved_at: "2026-12-25T15:00:00Z", kind: "daily", title: "API 요청 요약" },
  { report_no: "RPT-D-20270101", approved_at: "2027-01-01T15:00:00Z", kind: "daily", title: "일일 종합 보고서" },
];

test("최종 승인 시각순으로 최근 세 건을 선택하고 전체 목록과 원래 순서를 보존한다", () => {
  const { all, recent } = approvalLists(reports);
  assert.deepEqual(recent, [reports[4], reports[1], reports[0]]);
  assert.deepEqual(all, [...recent, reports[3], reports[2]]);
  assert.deepEqual(approvalLists([reports[0]]).recent, [reports[0]]);
  assert.deepEqual(approvalLists([]), { recent: [], all: [] });
});

test("한국 시간으로 오늘 포함 7일을 적용하고 시작일과 종료일의 자정을 구분한다", () => {
  const week = recentWeek(Date.parse("2026-12-31T15:00:00Z"));
  assert.deepEqual(week, { start: "2026-12-26", end: "2027-01-01", title: "", kind: "all" });
  assert.deepEqual(filterApprovals(reports, week), [reports[0], reports[1], reports[3]]);
  assert.deepEqual(filterApprovals(reports, { ...week, start: week.end }), [reports[0], reports[1]]);
});

test("종류와 제목 부분 검색을 함께 적용하고 날짜를 비우면 전체 기간을 조회한다", () => {
  const filters = { start: "", end: "", title: " api ", kind: "incident" };
  assert.deepEqual(filterApprovals(reports, filters), [reports[1]]);
  assert.deepEqual(filterApprovals(reports, { ...filters, kind: "daily" }), [reports[3]]);
  assert.deepEqual(filterApprovals(reports, { ...filters, title: "로그인" }), [reports[2]]);
  assert.deepEqual(filterApprovals(reports, { ...filters, title: "없는 제목" }), []);
  assert.deepEqual(filterApprovals(reports, { ...filters, kind: "all", title: "" }), reports);
});

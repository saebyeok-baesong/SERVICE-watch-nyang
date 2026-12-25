"use client";

import { useQuery } from "@tanstack/react-query";
import { ChevronDown, RotateCcw, Search } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { Card } from "../_components/Shell";
import { readReport, useWatchReadAccess } from "../_components/readAccess";
import { docNo, kst } from "../_data";
import { homeReportHref } from "../HomeReports";
import { reportDisplayTitle } from "../reportTitle";
import { approvalLists, filterApprovals, recentWeek, type ApprovalFilters, type ApprovedReport } from "./approvedFilters";
import { ReportPdfButton } from "./ReportPdfButton";

const field = "h-9 min-w-0 rounded-md border border-(--wn-line) bg-white px-2 text-sm text-(--wn-ink)";
const secondary = "inline-flex h-9 items-center justify-center gap-1 rounded-md border border-(--wn-line) bg-white px-3 text-sm text-(--wn-navy) hover:bg-(--wn-cream)";

function selectApproved({ reports }: { reports: ApprovedReport[] }) {
  return approvalLists(reports.map(report => ({ ...report, title: reportDisplayTitle(report) })));
}

function ApprovalRows({ reports }: { reports: ApprovedReport[] }) {
  return (
    <ul className="divide-y divide-(--wn-line)">
      {reports.map(report => {
        const number = docNo(report.report_no, report.revision_no);
        return (
          <li key={number} className="flex flex-wrap items-center gap-x-4 gap-y-2 py-2 text-sm">
            <div className="min-w-0 flex-1 basis-72">
              {report.can_read
                ? <Link href={homeReportHref(report)} className="font-medium wrap-anywhere text-(--wn-navy) underline underline-offset-2">{report.title}</Link>
                : <span className="font-medium wrap-anywhere">{report.title}</span>}
              <div className="mt-1 flex flex-wrap items-baseline gap-x-3 gap-y-1 text-xs text-(--wn-muted)">
                <span className="font-medium text-(--wn-navy)">{report.kind === "daily" ? "일일보고" : "긴급보고"}</span>
                <span className="font-mono">{number}</span>
                <time dateTime={report.approved_at}>승인 {kst(report.approved_at).slice(0, 16)} KST</time>
              </div>
            </div>
            <ReportPdfButton report={report} />
          </li>
        );
      })}
    </ul>
  );
}

function ApprovalSearch({ reports }: { reports: ApprovedReport[] }) {
  const [draft, setDraft] = useState<ApprovalFilters>(() => recentWeek());
  const [filters, setFilters] = useState(draft);
  const rows = filterApprovals(reports, filters);
  const invalid = !!draft.start && !!draft.end && draft.start > draft.end;

  function apply(next: ApprovalFilters) {
    setDraft(next);
    setFilters(next);
  }

  return (
    <>
      <form aria-label="최종 승인본 조회" className="mt-3 flex flex-wrap items-end gap-3 rounded-md border border-(--wn-line) bg-(--wn-paper) p-3 text-xs"
        onSubmit={event => { event.preventDefault(); if (!invalid) setFilters(draft); }}>
        <fieldset className="min-w-0">
          <legend className="mb-1.5 font-medium">승인일 (KST)</legend>
          <div className="flex flex-wrap items-center gap-1.5">
            <input type="date" aria-label="승인 시작일" className={field} value={draft.start}
              onChange={e => setDraft({ ...draft, start: e.target.value })} />
            <span aria-hidden>~</span>
            <input type="date" aria-label="승인 종료일" className={field} value={draft.end}
              onChange={e => setDraft({ ...draft, end: e.target.value })} />
            <button type="button" className={secondary} onClick={() => apply({ ...draft, start: "", end: "" })}>전체 기간</button>
          </div>
        </fieldset>
        <label className="grid gap-1.5 font-medium">보고서 종류
          <select className={field} value={draft.kind}
            onChange={e => setDraft({ ...draft, kind: e.target.value as ApprovalFilters["kind"] })}>
            <option value="all">전체</option>
            <option value="daily">일일보고</option>
            <option value="incident">긴급보고</option>
          </select>
        </label>
        <label className="grid min-w-0 flex-1 basis-44 gap-1.5 font-medium">보고서 제목
          <input type="search" className={field} placeholder="제목 검색" value={draft.title}
            onChange={e => setDraft({ ...draft, title: e.target.value })} />
        </label>
        <div className="flex gap-2">
          <button type="submit" disabled={invalid} className="inline-flex h-9 items-center gap-1 rounded-md bg-(--wn-navy) px-4 text-sm font-medium text-white hover:bg-(--wn-ink) disabled:opacity-50">
            <Search className="size-4" aria-hidden />조회
          </button>
          <button type="button" className={secondary} onClick={() => apply(recentWeek())}>
            <RotateCcw className="size-3.5" aria-hidden />초기화
          </button>
        </div>
        {invalid && <p role="alert" className="w-full text-sm text-(--wn-danger)">시작일을 종료일보다 늦게 설정할 수 없습니다.</p>}
      </form>
      <p role="status" className="mt-4 mb-1 text-sm font-medium">조회 결과 {rows.length.toLocaleString("ko-KR")}건</p>
      <div className="max-h-[min(22rem,45dvh)] overflow-y-auto">
        {rows.length ? <ApprovalRows reports={rows} /> : (
          <p className="py-8 text-center text-sm text-(--wn-muted)">조건에 맞는 승인본이 없습니다. 기간이나 검색 조건을 변경해 주세요.</p>
        )}
      </div>
    </>
  );
}

export function ApprovedReports() {
  const access = useWatchReadAccess();
  const [expanded, setExpanded] = useState(false);
  const approved = useQuery({
    queryKey: ["watch", "approved-reports", access.scope],
    enabled: access.canRead,
    gcTime: 0,
    queryFn: ({ signal }) => readReport<{ reports: ApprovedReport[] }>("/reports/approved", { signal }),
    select: selectApproved,
    retry: false,
  });

  return (
    <Card className="mb-4">
      <div className="mb-1 flex items-center justify-between gap-3">
        <h2 className="font-semibold">최종 승인본</h2>
        <button type="button" aria-expanded={expanded && approved.isSuccess} aria-controls="approved-report-list"
          disabled={!approved.isSuccess} onClick={() => setExpanded(value => !value)}
          className="inline-flex items-center gap-1 rounded px-2 py-1 text-sm font-medium text-(--wn-navy) hover:bg-(--wn-paper) disabled:opacity-50">
          {expanded ? "접기" : "전체보기"}
          <ChevronDown className={`size-4 ${expanded ? "rotate-180" : ""}`} aria-hidden />
        </button>
      </div>
      <div id="approved-report-list">
        {approved.isPending ? <p role="status" className="text-sm text-(--wn-muted)">승인본을 조회하고 있습니다.</p>
          : approved.isError ? <p role="alert" className="text-sm text-(--wn-danger)">승인본 목록을 불러오지 못했습니다.
            <button type="button" onClick={() => void approved.refetch()} className="ml-2 underline">다시 조회</button>
          </p>
          : expanded ? <ApprovalSearch reports={approved.data.all} />
          : approved.data.recent.length ? <ApprovalRows reports={approved.data.recent} />
          : <p className="text-sm text-(--wn-muted)">확인할 수 있는 최종 승인본이 없습니다.</p>}
      </div>
    </Card>
  );
}

"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { useAuthDialog } from "@/meerkit";

import { AreaFilter, areaLabel } from "../_components/AreaFilter";
import { Card } from "../_components/Shell";
import { readReport, useWatchReadAccess } from "../_components/readAccess";
import { docNo, kst } from "../_data";
import { homeReportHref, homeReportStatus, type HomeReport } from "../HomeReports";
import type { LogArea } from "../logs/paths";
import { reportDisplayTitle } from "../reportTitle";
import { ReportPdfButton } from "./ReportPdfButton";

const TABS = [
  { kind: "daily", label: "일일 종합" },
  { kind: "incident", label: "긴급 장애 조치" },
] as const;

const INCIDENT_PREFIX = { infrastructure: /^RPT-I-(?:INF|INC)-/, security: /^RPT-I-SEC-/ } as const;

type ReportRow = Omit<HomeReport, "my_task"> & {
  created_at: string;
  author_name: string | null;
};
type ApprovedReport = Pick<HomeReport, "report_no" | "revision_no" | "title"> & {
  can_read: boolean;
  can_download: boolean;
};

export function ReportsView() {
  const [tab, setTab] = useState<HomeReport["kind"]>("daily");
  const [area, setArea] = useState<LogArea>("all");
  const access = useWatchReadAccess();
  const openAuth = useAuthDialog(state => state.openDialog);
  const canRead = access.canRead;
  const list = useQuery<{ reports: ReportRow[] }>({
    queryKey: ["watch", "report-menu", access.scope],
    enabled: canRead,
    gcTime: 0,
    queryFn: ({ signal }) => readReport("/reports", { signal }),
    retry: false,
  });
  const approved = useQuery<{ reports: ApprovedReport[] }>({
    queryKey: ["watch", "approved-reports", access.scope],
    enabled: canRead,
    gcTime: 0,
    queryFn: ({ signal }) => readReport("/reports/approved", { signal }),
    retry: false,
  });
  const reports = canRead && list.isSuccess ? list.data.reports : undefined;
  const rows = reports?.filter(report => report.kind === tab && (
    tab === "daily" || area === "all" || INCIDENT_PREFIX[area].test(report.report_no)
  )) ?? [];
  return (
    <div className="mx-auto max-w-[1250px]">
      {canRead ? (
        <Card className="mb-4">
          <h2 className="mb-2 font-semibold">최종 승인본</h2>
          {approved.isPending ? <p role="status" className="text-sm text-(--wn-muted)">승인본을 조회하고 있습니다.</p> : null}
          {approved.isError ? <p role="alert" className="text-sm text-(--wn-danger)">승인본 목록을 불러오지 못했습니다.</p> : null}
          {approved.isSuccess && approved.data.reports.length === 0 ? <p className="text-sm text-(--wn-muted)">확인할 수 있는 최종 승인본이 없습니다.</p> : null}
          <ul className="divide-y divide-(--wn-line)">
            {approved.isSuccess && approved.data.reports.map(report => <li key={report.report_no} className="flex flex-wrap gap-x-3 gap-y-1 py-2 text-sm">
              <div className="min-w-0 flex-1 basis-64">
                {report.can_read
                  ? <Link href={homeReportHref(report)}
                    className="font-medium text-(--wn-navy) underline underline-offset-2">{reportDisplayTitle(report)}</Link>
                  : <span className="font-medium text-(--wn-ink)">{reportDisplayTitle(report)}</span>}
                <p className="mt-0.5 font-mono text-xs text-(--wn-muted)">{docNo(report.report_no, report.revision_no)}</p>
              </div>
              <ReportPdfButton report={report} />
            </li>)}
          </ul>
        </Card>
      ) : null}
      <div role="tablist" aria-label="보고서 종류" className="mb-3 flex gap-1">
        {TABS.map(({ kind, label }) => (
          <button
            key={kind}
            role="tab"
            type="button"
            aria-selected={tab === kind}
            onClick={() => {
              if (kind !== tab) setArea("all");
              setTab(kind);
            }}
            className={`rounded px-4 py-2 text-sm font-medium ${tab === kind ? "bg-(--wn-navy) text-(--wn-cream)" : "bg-white text-(--wn-ink) border border-(--wn-line)"}`}
          >
            {label}{reports && ` (${reports.filter(report => report.kind === kind).length})`}
          </button>
        ))}
      </div>
      {tab === "incident" && reports ? (
        <div className="mb-3 flex flex-wrap items-end gap-3">
          <AreaFilter name="incident-report-area" area={area} onChange={setArea} />
          <span role="status" className="pb-2 text-sm text-(--wn-muted)">
            {areaLabel[area]} {rows.length.toLocaleString("ko-KR")}건
          </span>
        </div>
      ) : null}
      {access.isLoading ? <Card><p role="status" className="text-sm">로그인 상태를 확인하고 있습니다.</p></Card>
        : access.needsLogin ? <Card>
          <p className="text-sm">보고서 목록을 보려면 로그인해 주세요.</p>
          <button type="button" onClick={() => openAuth("login")} className="mt-2 text-sm font-semibold underline">로그인</button>
        </Card>
        : access.accountUnavailable ? <Card><p role="alert" className="text-sm">계정 정보를 확인할 수 없습니다. 다시 로그인해 주세요.</p></Card>
        : list.isError ? <Card>
          <p role="alert" className="text-sm text-(--wn-danger)">보고서 목록을 불러오지 못했습니다.</p>
          <button type="button" onClick={() => { void list.refetch(); }} className="mt-2 text-sm font-semibold underline">다시 불러오기</button>
        </Card>
        : !reports ? <Card><p role="status" className="text-sm">보고서 목록을 조회하고 있습니다.</p></Card>
        : rows.length === 0 ? <Card><p className="text-sm">
          {tab === "incident" && area !== "all"
            ? `열람할 수 있는 ${areaLabel[area]} 긴급 보고서가 없습니다.`
            : "열람할 수 있는 보고서가 없습니다."}
        </p></Card>
        : <Card className="@container overflow-x-auto p-0!">
        <table className="w-full min-w-[34rem] text-left text-sm">
          <caption className="sr-only">보고서 목록</caption>
          <thead className="border-b border-(--wn-line) bg-(--wn-cream)/50 text-xs text-(--wn-muted)">
            <tr>
              <th scope="col" className="px-3 py-2 font-medium @max-4xl:hidden">문서 번호</th>
              <th scope="col" className="px-3 py-2 font-medium">제목<span className="@4xl:hidden"> · 문서 번호</span></th>
              <th scope="col" className="px-3 py-2 font-medium @max-4xl:w-24">상태</th>
              <th scope="col" className="whitespace-nowrap px-3 py-2 font-medium @max-4xl:w-32">버전 저장 시각(KST)</th>
              <th scope="col" className="w-32 px-3 py-2 font-medium @4xl:w-40">작성자</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((report) => (
              <tr key={report.report_no} className="border-b border-(--wn-line) last:border-0">
                <td className="whitespace-nowrap px-3 py-2 font-mono text-xs @max-4xl:hidden">{docNo(report.report_no, report.revision_no)}</td>
                <td className="px-3 py-2 font-medium break-keep wrap-anywhere">
                  <Link href={homeReportHref(report)} className="text-(--wn-navy) underline underline-offset-2">
                    {reportDisplayTitle(report)}
                  </Link>
                  <span className="mt-1 block font-mono text-xs font-normal text-(--wn-muted) @4xl:hidden">
                    {docNo(report.report_no, report.revision_no)}
                  </span>
                </td>
                <td className="px-3 py-2 break-keep @4xl:whitespace-nowrap">
                  <span className={`text-sm font-bold ${report.status === "rejected" ? "text-(--wn-danger)" : "text-(--wn-ink)"}`}>
                    {homeReportStatus(report)}
                  </span>
                </td>
                <td className="px-3 py-2 text-xs tabular-nums @4xl:whitespace-nowrap">{kst(report.created_at)}</td>
                <td className="px-3 py-2 break-keep wrap-anywhere">{report.author_name ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>}
    </div>
  );
}

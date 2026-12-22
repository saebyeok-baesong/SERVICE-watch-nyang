"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { useAuthDialog } from "@/meerkit";

import { Card } from "../_components/Shell";
import { localReadOnlyPreview, readWatch, useWatchReadAccess } from "../_components/readAccess";
import { docNo, kst } from "../_data";
import { homeReportHref, homeReportStatus, type HomeReport } from "../HomeReports";

const TABS = [
  { kind: "daily", label: "일일 종합" },
  { kind: "incident", label: "긴급 장애 조치" },
] as const;

type ReportRow = Omit<HomeReport, "my_task"> & { created_at: string };
type ApprovedReport = { report_no: string; revision_no: number; title: string };

export function ReportsView() {
  const [tab, setTab] = useState<HomeReport["kind"]>("daily");
  const access = useWatchReadAccess();
  const openAuth = useAuthDialog(state => state.openDialog);
  const localReportsEnabled = process.env.NODE_ENV === "development";
  const canRead = localReportsEnabled && access.canRead;
  const canReadApproved = canRead && !localReadOnlyPreview;
  const list = useQuery<{ reports: ReportRow[] }>({
    queryKey: ["watch", "report-menu", access.scope],
    enabled: canRead,
    queryFn: ({ signal }) => readWatch("/reports", { signal }),
    retry: false,
  });
  const approved = useQuery<{ reports: ApprovedReport[] }>({
    queryKey: ["watch", "approved-reports", access.scope],
    enabled: canReadApproved,
    queryFn: ({ signal }) => readWatch("/reports/approved", { signal }),
    retry: false,
  });
  const reports = canRead && list.isSuccess ? list.data.reports : undefined;
  const rows = reports?.filter(report => report.kind === tab) ?? [];
  return (
    <>
      {canReadApproved ? (
        <Card className="mb-4">
          <h2 className="mb-2 font-semibold">열람 가능한 승인본</h2>
          {approved.isPending ? <p role="status" className="text-sm text-(--wn-muted)">승인본을 조회하고 있습니다.</p> : null}
          {approved.isError ? <p role="alert" className="text-sm text-(--wn-danger)">승인본 목록을 불러오지 못했습니다.</p> : null}
          {approved.data?.reports.length === 0 ? <p className="text-sm text-(--wn-muted)">열람할 수 있는 승인본이 없습니다.</p> : null}
          <ul className="divide-y divide-(--wn-line)">
            {approved.data?.reports.map(report => <li key={report.report_no} className="flex flex-wrap gap-x-3 gap-y-1 py-2 text-sm">
              <Link href={homeReportHref(report)}
                className="font-medium text-(--wn-navy) underline underline-offset-2">{report.title}</Link>
              <span className="text-(--wn-muted)">{docNo(report.report_no, report.revision_no)}</span>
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
            onClick={() => setTab(kind)}
            className={`rounded px-4 py-2 text-sm font-medium ${tab === kind ? "bg-(--wn-navy) text-(--wn-cream)" : "bg-white text-(--wn-ink) border border-(--wn-line)"}`}
          >
            {label}{reports && ` (${reports.filter(report => report.kind === kind).length})`}
          </button>
        ))}
      </div>
      {!localReportsEnabled ? <Card><p className="text-sm">보고서 목록은 로컬 개발 환경에서 조회할 수 있습니다.</p></Card>
        : access.isLoading ? <Card><p role="status" className="text-sm">로그인 상태를 확인하고 있습니다.</p></Card>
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
        : rows.length === 0 ? <Card><p className="text-sm">열람할 수 있는 보고서가 없습니다.</p></Card>
        : <Card className="overflow-x-auto p-0">
        <table className="w-full text-left text-sm">
          <caption className="sr-only">보고서 목록</caption>
          <thead className="border-b border-(--wn-line) bg-(--wn-cream)/50 text-xs text-(--wn-muted)">
            <tr>
              <th scope="col" className="px-3 py-2 font-medium">문서 번호</th>
              <th scope="col" className="px-3 py-2 font-medium">제목</th>
              <th scope="col" className="px-3 py-2 font-medium">상태</th>
              <th scope="col" className="px-3 py-2 font-medium">버전 저장 시각(KST)</th>
              <th scope="col" className="px-3 py-2 font-medium"><span className="sr-only">열기</span></th>
            </tr>
          </thead>
          <tbody>
            {rows.map((report) => (
              <tr key={report.report_no} className="border-b border-(--wn-line) last:border-0">
                <td className="whitespace-nowrap px-3 py-2 font-mono text-xs">{docNo(report.report_no, report.revision_no)}</td>
                <td className="px-3 py-2 font-medium">{report.title}</td>
                <td className="whitespace-nowrap px-3 py-2">
                  <span className={`text-sm font-bold ${report.status === "rejected" ? "text-(--wn-danger)" : "text-(--wn-ink)"}`}>
                    {homeReportStatus(report)}
                  </span>
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-xs tabular-nums">{kst(report.created_at)}</td>
                <td className="whitespace-nowrap px-3 py-2 text-right">
                  {localReadOnlyPreview ? <Link href={`${homeReportHref(report)}?view=versions`}
                    className="mr-3 text-xs font-medium text-(--wn-navy) underline underline-offset-2">버전 이력</Link> : null}
                  <Link href={homeReportHref(report)} className="text-xs font-medium text-(--wn-navy) underline underline-offset-2">
                    상세 조회
                  </Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>}
    </>
  );
}

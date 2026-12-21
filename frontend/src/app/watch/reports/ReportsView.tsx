"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { Card } from "../_components/Shell";
import { localReadOnlyPreview, readWatch, useWatchReadAccess } from "../_components/readAccess";
import { REPORTS, STATUS_COLOR, STATUS_LABEL, docNo, kst } from "../_data";

const TABS = [
  { v: "daily", l: "일일 종합", test: (k: string) => k === "일일" },
  { v: "urgent", l: "긴급 장애 조치", test: (k: string) => k.startsWith("긴급") },
] as const;

type ApprovedReport = { report_no: string; revision_no: number; title: string };

export function ReportsView() {
  const [tab, setTab] = useState<(typeof TABS)[number]["v"]>("daily");
  const access = useWatchReadAccess();
  const canReadApproved = process.env.NODE_ENV === "development" && !localReadOnlyPreview && access.canRead;
  const approved = useQuery<{ reports: ApprovedReport[] }>({
    queryKey: ["watch", "approved-reports", access.scope],
    enabled: canReadApproved,
    queryFn: ({ signal }) => readWatch("/reports/approved", { signal }),
    retry: false,
  });
  const rows = REPORTS.filter((r) => TABS.find((t) => t.v === tab)!.test(r.kind));
  return (
    <>
      {localReadOnlyPreview ? <nav aria-label="보고서 메뉴" className="mb-3">
        <Link href="/watch/reports/local/RPT-I-INC-20261221-903?view=versions"
          className="text-sm font-medium text-(--wn-navy) underline underline-offset-4">버전 이력</Link>
      </nav> : null}
      {canReadApproved ? (
        <Card className="mb-4">
          <h2 className="mb-2 font-semibold">열람 가능한 승인본</h2>
          {approved.isPending ? <p role="status" className="text-sm text-(--wn-muted)">승인본을 조회하고 있습니다.</p> : null}
          {approved.isError ? <p role="alert" className="text-sm text-(--wn-danger)">승인본 목록을 불러오지 못했습니다.</p> : null}
          {approved.data?.reports.length === 0 ? <p className="text-sm text-(--wn-muted)">열람할 수 있는 승인본이 없습니다.</p> : null}
          <ul className="divide-y divide-(--wn-line)">
            {approved.data?.reports.map(report => <li key={report.report_no} className="flex flex-wrap gap-x-3 gap-y-1 py-2 text-sm">
              <Link href={`/watch/reports/local/${encodeURIComponent(report.report_no)}`}
                className="font-medium text-(--wn-navy) underline underline-offset-2">{report.title}</Link>
              <span className="text-(--wn-muted)">{docNo(report.report_no, report.revision_no)}</span>
            </li>)}
          </ul>
        </Card>
      ) : null}
      <div role="tablist" aria-label="보고서 종류" className="mb-3 flex gap-1">
        {TABS.map((t) => (
          <button
            key={t.v}
            role="tab"
            type="button"
            aria-selected={tab === t.v}
            onClick={() => setTab(t.v)}
            className={`rounded px-4 py-2 text-sm font-medium ${tab === t.v ? "bg-(--wn-navy) text-(--wn-cream)" : "bg-white text-(--wn-ink) border border-(--wn-line)"}`}
          >
            {t.l} ({REPORTS.filter((r) => t.test(r.kind)).length})
          </button>
        ))}
      </div>
      <Card className="overflow-x-auto p-0">
        <table className="w-full text-left text-sm">
          <caption className="sr-only">보고서 목록</caption>
          <thead className="border-b border-(--wn-line) bg-(--wn-cream)/50 text-xs text-(--wn-muted)">
            <tr>
              <th scope="col" className="px-3 py-2 font-medium">문서 번호</th>
              <th scope="col" className="px-3 py-2 font-medium">제목</th>
              <th scope="col" className="px-3 py-2 font-medium">상태</th>
              <th scope="col" className="px-3 py-2 font-medium">마지막 수정(KST)</th>
              <th scope="col" className="px-3 py-2 font-medium"><span className="sr-only">열기</span></th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.report_id} className="border-b border-(--wn-line) last:border-0">
                <td className="whitespace-nowrap px-3 py-2 font-mono text-xs">{docNo(r.report_id, r.version)}</td>
                <td className="px-3 py-2 font-medium">{r.title}</td>
                <td className="whitespace-nowrap px-3 py-2">
                  <span className={`text-sm font-bold ${STATUS_COLOR[r.status]}`}>{r.step && r.status === "승인 대기" ? `${r.step}차 ` : ""}{STATUS_LABEL[r.status]}</span>
                  {r.waitingFor ? <span className="block text-xs text-(--wn-muted)">{r.waitingFor} 차례</span> : null}
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-xs tabular-nums">{kst(r.updated)}</td>
                <td className="whitespace-nowrap px-3 py-2 text-right">
                  <Link href={`/watch/reports/${r.report_id}`} className="text-xs font-medium text-(--wn-navy) underline underline-offset-2">
                    상세 조회
                  </Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </>
  );
}

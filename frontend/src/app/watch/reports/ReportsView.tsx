"use client";

import Link from "next/link";
import { useState } from "react";

import { Card } from "../_components/Shell";
import { REPORTS, STATUS_COLOR, STATUS_LABEL, docNo, kst } from "../_data";

const TABS = [
  { v: "daily", l: "일일 종합", test: (k: string) => k === "일일" },
  { v: "urgent", l: "긴급 장애 조치", test: (k: string) => k.startsWith("긴급") },
] as const;


export function ReportsView() {
  const [tab, setTab] = useState<(typeof TABS)[number]["v"]>("daily");
  const rows = REPORTS.filter((r) => TABS.find((t) => t.v === tab)!.test(r.kind));
  return (
    <>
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

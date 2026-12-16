"use client";

import Link from "next/link";
import { useState } from "react";

import { Card, Pill } from "../../../_components/Shell";
import { DAILY_DRAFT, docNo, kst, REPORTS } from "../../../_data";
import { ReportDocument } from "../ReportDocument";

export function ReadView({ reportId }: { reportId: string }) {
  const row = REPORTS.find((r) => r.report_id === reportId);
  const [read, setRead] = useState(false);
  if (!row || row.status !== "전달됨") {
    return (
      <>
        <Card className="mb-4 text-sm"><strong>열람할 수 없는 보고서입니다.</strong> 수신자는 전달된 보고서만 볼 수 있습니다.</Card>
        <Link href="/watch/reports" className="text-sm underline">
          보고서 목록으로
        </Link>
      </>
    );
  }
  // 가상 본문: 일일 종합 보고서 초안의 구조를 그대로 쓰되, 전달된 보고서라는 표시를 붙인다
  return (
    <>
      <p className="mb-3 text-sm text-(--wn-muted)">
        <span className="font-medium text-(--wn-ink)">{row.title}</span> · {docNo(row.report_id, row.version)} · 보안 담당 승인 {kst(row.updated)} KST
      </p>
      <Card className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Pill tone="ok">전달됨</Pill>
          <span className="text-xs text-(--wn-muted)">모든 항목에 근거 연결</span>
        </div>
        <button type="button" onClick={() => setRead(true)} disabled={read} className="rounded bg-(--wn-navy) px-3 py-1.5 text-xs font-medium text-(--wn-cream) disabled:opacity-50">
          {read ? "읽음으로 기록됨" : "읽음으로 표시"}
        </button>
      </Card>
      <ReportDocument title={row.title} reportId={row.report_id} version={row.version} status="전달됨" items={DAILY_DRAFT.items} />
      <p className="mt-4 text-xs text-(--wn-muted)">가려진 값의 원문은 로그 화면에서 권한자가 사유를 남기고 확인합니다.</p>
    </>
  );
}

"use client";

import Link from "next/link";
import { useRef, useState, type ReactNode } from "react";

import { Card } from "./_components/Shell";
import { STAGES, docNo } from "./_data";
import { reportDisplayTitle } from "./reportTitle";

export type HomeReport = {
  report_no: string;
  kind: "daily" | "incident";
  report_date: string | null;
  revision_no: number;
  title: string;
  status: string;
  pending_step: number | null;
  resubmitted?: boolean;
  my_task: "approve" | "revise" | null;
};

const STATES: Record<string, string> = {
  draft: "초안 작성 중",
  completed: "작성 완료",
  approval_pending: "승인 대기",
  approved: "결재 완료",
  rejected: "반려",
  delivered: "전달 완료",
};
const ACTIVE_STEP: Partial<Record<string, number>> = { draft: 0, approval_pending: 1, approved: 2, delivered: 3 };
const VISIBLE_REPORTS = 2;

function reportDay(report: HomeReport) {
  if (report.kind === "daily") return report.report_date;
  // 긴급 보고서는 연결된 사건 번호에 한국 날짜가 들어가고 report_date는 비어 있다.
  const parts = /^RPT-I-(?:SEC|INF|INC)-(\d{4})(\d{2})(\d{2})-\d{3}$/.exec(report.report_no);
  return parts ? parts.slice(1).join("-") : null;
}

export function groupHomeReports(reports: HomeReport[], basisDay: string | null) {
  const current: HomeReport[] = [];
  const earlier: HomeReport[] = [];
  for (const report of reports) {
    const day = reportDay(report);
    if (day && day === basisDay) current.push(report);
    if (day && basisDay && day < basisDay && (report.status === "approval_pending" || report.status === "rejected")) {
      earlier.push(report);
    }
  }
  current.sort((a, b) => Number(b.kind === "daily") - Number(a.kind === "daily"));
  return { current, earlier };
}

export function homeReportHref(report: Pick<HomeReport, "report_no">) {
  return "/watch/reports/" + encodeURIComponent(report.report_no);
}

export function homeReportStatus(report: Pick<HomeReport, "status" | "pending_step" | "kind" | "resubmitted">) {
  if (report.status === "approval_pending" && report.pending_step) {
    return `${report.resubmitted ? "재상신 · " : ""}${report.pending_step}차 결재 대기`;
  }
  return STATES[report.status] ?? "상태 확인 필요";
}

export function homeReportTitle(report: HomeReport) {
  if (report.kind === "daily") return `일일 종합 보고서 · ${report.report_date}`;
  const displayTitle = reportDisplayTitle(report);
  if (displayTitle !== report.title) return displayTitle;
  const title = report.title.replace(/^\[가상\]\s*/, "");
  // 로컬 보고서에는 별도 사유 필드가 없어 저장된 제목 앞부분을 사용한다.
  const reason = title.replace(/(?:^|\s)(?:긴급 장애 조치|긴급|보안 사건) 보고서$/, "");
  return reason ? `긴급 보고서 · ${reason}` : "긴급 보고서";
}

function Reports({ reports }: { reports: HomeReport[] }) {
  return (
    <ul className="divide-y divide-(--wn-line)">
      {reports.map((report) => {
        const title = homeReportTitle(report);
        const step = ACTIVE_STEP[report.status];
        const completedThrough = step ?? (report.status === "completed" ? 1 : 0);
        const note = report.status === "completed" ? "승인 요청 전" : report.status === "rejected" ? "다시 작성 필요" : null;
        return (
          <li key={report.report_no} className="py-2.5 last:pb-0">
            <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
              <Link href={homeReportHref(report)} className="text-sm font-semibold text-(--wn-navy) underline underline-offset-2">{title}</Link>
              <span className={`rounded border px-1.5 py-0.5 text-[11px] font-semibold ${report.status === "rejected" ? "border-[#eac5be] bg-[#fff1ef] text-(--wn-danger)" : "border-(--wn-line) bg-(--wn-paper) text-(--wn-muted)"}`}>
                {homeReportStatus(report)}
              </span>
            </div>
            <p className="mt-0.5 text-xs break-all text-(--wn-muted)">{docNo(report.report_no, report.revision_no)}</p>
            <ol className="mt-1.5 grid grid-cols-4 gap-1" aria-label={`${title} 진행 단계`}>
              {STAGES.map((label, index) => (
                <li key={label} aria-current={index === step ? "step" : undefined} className={`rounded px-0.5 py-1 text-center text-[11px] ${index === step ? "bg-(--wn-navy) font-semibold text-white" : index < completedThrough ? "bg-[#dce1f0] text-(--wn-navy)" : "bg-[#efedf1] text-(--wn-muted)"}`}>
                  {label}
                </li>
              ))}
            </ol>
            {note ? <p className="mt-1 text-xs text-(--wn-muted)">{note}</p> : null}
          </li>
        );
      })}
    </ul>
  );
}

export function HomeReportProgress({
  current, earlier, notice, basisDay,
}: {
  current: HomeReport[];
  earlier: HomeReport[];
  notice: ReactNode;
  basisDay: string | null;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [openGroup, setOpenGroup] = useState<"current" | "earlier" | null>(null);
  const groups = [
    { key: "current", title: "기준일 보고서", date: basisDay, reports: current, empty: basisDay ? "기준일에 표시할 보고서가 없습니다." : "집계 기준일이 아직 없습니다." },
    { key: "earlier", title: "이전 미처리 보고서", reports: earlier, empty: basisDay ? "이전 날짜의 미처리 보고서가 없습니다." : "집계 기준일이 아직 없습니다." },
  ] as const;
  const selected = groups.find(group => group.key === openGroup);

  return (
    <Card className="mb-4">
      <h2 className="mb-2 text-base font-semibold">보고서 진행 상태</h2>
      {notice ?? (
        <>
          <div className="grid gap-4 lg:grid-cols-2">
            {groups.map(group => (
              <section key={group.key} aria-label={group.title} className="min-w-0">
                <div className="flex flex-wrap items-baseline justify-between gap-1 rounded bg-[#f3efe9] px-2 py-1.5">
                  <h3 className="text-sm font-semibold">{group.title}</h3>
                  {"date" in group && group.date ? <time dateTime={group.date} className="text-xs text-(--wn-muted)">{group.date}</time> : null}
                </div>
                {group.reports.length ? <Reports reports={group.reports.slice(0, VISIBLE_REPORTS)} /> : (
                  <p className="py-3 text-sm text-(--wn-muted)">{group.empty}</p>
                )}
                {group.reports.length > VISIBLE_REPORTS ? (
                  <button type="button" aria-label={`${group.title} 더 보기`} aria-haspopup="dialog"
                    className="mt-2 rounded border border-(--wn-line) px-3 py-1 text-xs text-(--wn-navy) hover:bg-(--wn-paper)"
                    onClick={() => { setOpenGroup(group.key); dialog.current?.showModal(); }}>
                    더 보기
                  </button>
                ) : null}
              </section>
            ))}
          </div>
          <dialog ref={dialog} aria-labelledby="home-full-reports-title" onClose={() => setOpenGroup(null)}
            className="m-auto max-h-[80vh] w-[min(580px,calc(100%_-_2rem))] overflow-auto wn-card-surface border border-(--wn-line) bg-white p-4 text-(--wn-ink) backdrop:bg-black/30">
            <div className="mb-2 flex items-center justify-between gap-3">
              <h2 id="home-full-reports-title" className="text-base font-semibold">{selected?.title}</h2>
              <form method="dialog"><button className="rounded border border-(--wn-line) px-3 py-1 text-xs text-(--wn-navy)">닫기</button></form>
            </div>
            {selected ? <Reports reports={selected.reports} /> : null}
          </dialog>
        </>
      )}
    </Card>
  );
}

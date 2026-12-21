"use client";

import { useQuery } from "@tanstack/react-query";
import axios from "axios";
import { ArrowLeft, FileText, Link2 } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";

import { useAuthDialog } from "@/meerkit";
import { MockDataLabel } from "../../../_components/MockDataLabel";
import { localReadOnlyPreview, readWatch, useWatchReadAccess } from "../../../_components/readAccess";
import { mockHomeReport } from "../../../homeMockData";
import { ReportAnalysis, type ReportEvidence as Evidence } from "./ReportAnalysis";

type Report = {
  report_no: string; kind: "daily" | "incident"; revision_no: number; title: string;
  status: string; report_stage: string | null; report_date: string | null;
  pending_step: number | null; body_markdown: string; appendix_markdown: string | null;
  source_type: string; approved_at?: string;
};
type Result = { report: Report; evidence: Evidence[]; analysis_preview?: boolean; approval_preview?: boolean };
const STATUS: Record<string, string> = { draft: "초안 작성 중", completed: "작성 완료", approval_pending: "승인 대기", approved: "승인", rejected: "반려", delivered: "전달 완료" };
const STAGE: Record<string, string> = { initial: "1보", progress: "경과보", final: "최종보" };
const TYPE: Record<string, string> = { incident: "사건·장애", event: "이벤트", security_event: "보안 이벤트", metric_aggregate: "일일 집계" };
const METRIC: Record<string, string> = { request_count: "전체 요청", http_5xx_count: "5xx 오류", http_5xx_rate: "5xx 오류율", login_failure_count: "로그인 실패", login_success_count: "로그인 성공" };
const COL: Record<string, string> = { security: "보안", infrastructure: "인프라", application: "서비스", audit: "감사" };
const STATE: Record<string, string> = { investigating: "조사 중", mitigating: "조치 중", resolved: "복구 완료", closed: "종결", unknown: "확인 필요" };

function timeKst(value: string | number | null | undefined) {
  if (!value || typeof value !== "string") return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(date) + " KST";
}

// Only a small text subset is rendered. Markdown/HTML from the database is never executed.
function Inline({ text, references }: { text: string; references: Set<string> }) {
  return <>{text.split(/(\[근거-\d+\])/g).map((part, index) => {
    const label = part.slice(1, -1);
    return /^\[근거-\d+\]$/.test(part) && references.has(label)
      ? <a key={`${index}-${part}`} href={`#${label}`} className="ml-1 whitespace-nowrap rounded bg-[#f2ece4] px-1.5 py-0.5 text-xs font-medium text-(--wn-navy) hover:underline">{part}</a>
      : part;
  })}</>;
}
function DocumentBody({ text, references }: { text: string; references: Set<string> }) {
  return <div className="space-y-3 text-sm leading-7 text-(--wn-ink)">{text.split("\n").map((line, index) => {
    if (!line.trim()) return null;
    if (line.startsWith("## ")) return <h3 key={index} className="pt-3 text-base font-semibold"><Inline text={line.slice(3)} references={references} /></h3>;
    if (line.startsWith("# ")) return <h2 key={index} className="text-lg font-semibold"><Inline text={line.slice(2)} references={references} /></h2>;
    return <p key={index} className="whitespace-pre-wrap break-words"><Inline text={line} references={references} /></p>;
  })}</div>;
}
function Value({ label, value }: { label: string; value: string | number | null | undefined }) {
  if (value === null || value === undefined || value === "") return null;
  return <div className="flex gap-3 border-t border-[#f1ebe4] py-2 text-xs"><dt className="w-20 shrink-0 text-(--wn-muted)">{label}</dt><dd className="min-w-0 break-all text-(--wn-ink)">{value}</dd></div>;
}
function EvidenceDetail({ item }: { item: Evidence }) {
  const d = item.detail;
  return <li id={item.ref_label} className="scroll-mt-5 wn-card-surface border border-(--wn-line) bg-white p-4">
    <div className="flex flex-wrap items-center gap-2"><span className="rounded bg-(--wn-cream) px-2 py-1 text-xs font-semibold text-(--wn-navy)">{item.ref_label}</span><span className="text-xs text-(--wn-muted)">{TYPE[item.source_type] ?? item.source_type} · {item.source_system}</span></div>
    <p className="mt-2 break-all text-sm font-medium">{item.masked_excerpt ?? "저장된 근거 요약 없음"}</p>
    <p className="mt-1 break-all font-mono text-[11px] text-(--wn-muted)">{item.source_id}</p>
    {item.source_status === "unavailable" ? <p className="mt-2 text-xs text-(--wn-warn)">근거 제공처에 연결할 수 없어 저장된 요약만 표시합니다.</p> : null}
    {item.source_status === "not_found" ? <p className="mt-2 text-xs text-(--wn-warn)">연결된 원본을 찾을 수 없어 저장된 요약만 표시합니다.</p> : null}
    {item.source_status === "not_supported" ? <p className="mt-2 text-xs text-(--wn-muted)">이 제공처의 상세 조회는 아직 연결되지 않았습니다.</p> : null}
    {d ? <details className="mt-3"><summary className="cursor-pointer text-xs font-medium text-(--wn-navy)">근거 상세 보기</summary><dl className="mt-2">
      {item.source_type === "incident" ? <><Value label="제목" value={d.title} /><Value label="영역" value={COL[String(d.domain)] ?? d.domain} /><Value label="상태" value={STATE[String(d.status)] ?? d.status} /><Value label="등급" value={d.severity} /><Value label="탐지 시각" value={timeKst(d.detected_at)} /><Value label="영향" value={d.impact_summary} /></> : null}
      {item.source_type === "event" || item.source_type === "security_event" ? <><Value label="이벤트" value={d.event_name} /><Value label="영역" value={COL[String(d.category)] ?? d.category} /><Value label="발생 시각" value={timeKst(d.timestamp)} /><Value label="수준" value={d.level} /><Value label="결과" value={d.outcome} /><Value label="결과 대상" value={d.outcome_subject} /><Value label="요약" value={d.summary} /></> : null}
      {item.source_type === "metric_aggregate" ? <><Value label="지표" value={METRIC[String(d.metric_name)] ?? d.metric_name} /><Value label="기준 날짜" value={d.report_date} /><Value label="값" value={d.status === "available" && d.value !== null ? `${Number(d.value).toLocaleString("ko-KR", { maximumFractionDigits: 2 })}${d.unit ?? ""}` : "확인 불가"} /><Value label="분자 / 분모" value={d.numerator !== null && d.denominator !== null ? `${d.numerator} / ${d.denominator}` : null} /><Value label="집계 기준" value={d.method} /></> : null}
    </dl></details> : null}
  </li>;
}

export function LocalReportView({ reportNo, mock = false }: { reportNo: string; mock?: boolean }) {
  const search = useSearchParams();
  const access = useWatchReadAccess();
  const openAuth = useAuthDialog((state) => state.openDialog);
  const report = useQuery<Result>({
    queryKey: ["watch", "local-report", access.scope, reportNo],
    enabled: access.canRead && !mock,
    retry: false,
    queryFn: ({ signal }) => readWatch<Result>(`/reports/${encodeURIComponent(reportNo)}`, { signal }),
  });
  const refs = new Set(report.data?.evidence.map((item) => item.ref_label) ?? []);
  const errorCode = axios.isAxiosError(report.error) ? report.error.response?.status : undefined;
  const approvedNeedsLogin = localReadOnlyPreview && axios.isAxiosError(report.error)
    && report.error.response?.headers["x-watch-error"] === "APPROVED_LOGIN_REQUIRED";
  const title = report.data?.report;
  const analysisEnabled = localReadOnlyPreview && report.data?.analysis_preview === true;
  const previewEnabled = localReadOnlyPreview && report.data?.approval_preview === true;
  const showBaseNumber = previewEnabled && ["versions", "approval"].includes(search.get("view") ?? "");
  const sample = mock && access.canRead ? mockHomeReport(reportNo) : undefined;
  if (approvedNeedsLogin) {
    return <section className="wn-card-surface border border-(--wn-line) bg-white p-6">
      <h1 className="text-lg font-semibold">승인본 열람</h1>
      <p className="mt-2 text-sm text-(--wn-muted)">해당 보고서의 상신자와 결재자는 로그인 화면에서 승인본을 열 수 있습니다.</p>
      <Link href={`http://localhost:3000/watch/reports/local/${encodeURIComponent(reportNo)}`}
        className="mt-4 inline-flex rounded bg-(--wn-navy) px-3 py-2 text-sm text-white">로그인 후 승인본 열기</Link>
    </section>;
  }
  if (sample) {
    return (
      <div className="mx-auto max-w-[1250px] pb-10">
        <Link href="/watch" className="mb-5 inline-flex items-center gap-1.5 text-sm text-(--wn-muted) hover:text-(--wn-navy)">
          <ArrowLeft className="size-4" />홈으로 돌아가기
        </Link>
        <article className="wn-card-surface border border-(--wn-line) bg-white p-6 sm:p-8">
          <div className="mb-4 flex flex-wrap items-center gap-2 border-b border-(--wn-line) pb-3">
            <h1 className="text-xl font-semibold">{sample.title}</h1>
            <MockDataLabel />
          </div>
          <DocumentBody text={sample.body_markdown} references={refs} />
        </article>
      </div>
    );
  }
  return <div className="mx-auto max-w-[1250px] pb-10">
    <Link href="/watch" className="mb-5 inline-flex items-center gap-1.5 text-sm text-(--wn-muted) hover:text-(--wn-navy)"><ArrowLeft className="size-4" />홈으로 돌아가기</Link>
    {access.isLoading ? <p role="status" className="wn-card-surface border border-(--wn-line) bg-white p-6 text-sm text-(--wn-muted)">로그인 상태를 확인하고 있습니다.</p> : access.needsLogin ? <section className="wn-card-surface border border-(--wn-line) bg-white p-6"><h1 className="text-lg font-semibold">로그인이 필요합니다</h1><p className="mt-2 text-sm text-(--wn-muted)">보고서 본문과 근거는 권한이 있는 로그인 계정만 볼 수 있습니다.</p><button type="button" onClick={() => openAuth("login")} className="mt-4 rounded bg-(--wn-navy) px-4 py-2 text-sm text-white">로그인</button></section> : access.accountUnavailable ? <p role="alert" className="wn-card-surface border border-(--wn-line) bg-white p-6 text-sm text-(--wn-danger)">계정 정보를 확인할 수 없습니다. 다시 로그인해 주세요.</p> : report.isLoading ? <p role="status" className="wn-card-surface border border-(--wn-line) bg-white p-6 text-sm text-(--wn-muted)">보고서를 불러오고 있습니다.</p> : report.isError ? (
      <section role="alert" className="wn-card-surface border border-(--wn-line) bg-white p-6">
        <h1 className="text-lg font-semibold">
          {errorCode === 403 ? "열람 권한이 없습니다" : errorCode === 404 ? "보고서를 찾을 수 없습니다" : "보고서를 불러오지 못했습니다"}
        </h1>
        <p className="mt-2 text-sm text-(--wn-muted)">
          {errorCode === 403 ? "해당 보고서의 승인본은 상신자와 결재자가 열람할 수 있습니다."
            : errorCode === 404 ? "보고서가 없거나 이 계정에 조회 권한이 없습니다." : "연결 상태를 확인하고 다시 시도해 주세요."}
        </p>
        {errorCode === 403 || errorCode === 404 ? null : (
          <button type="button" onClick={() => { void report.refetch(); }} className="mt-3 text-sm text-(--wn-navy) underline">다시 불러오기</button>
        )}
      </section>
    ) : title ? <>
      <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-xs font-semibold text-(--wn-muted)">
            {title.kind === "daily" ? "일일 종합" : "긴급 장애 조치"}{title.report_stage ? ` · ${STAGE[title.report_stage] ?? title.report_stage}` : ""}
          </p>
          <h1 className="mt-1 text-xl font-semibold">{title.title}</h1>
          <p className="mt-1 text-xs text-(--wn-muted)">
            {title.report_no}{showBaseNumber ? "" : `-${String(title.revision_no).padStart(3, "0")}`} · 로컬 보고서 DB
            {title.approved_at ? ` · ${timeKst(title.approved_at)} 승인` : ""}
          </p>
        </div>
        {showBaseNumber ? null : <span className={`rounded-full px-3 py-1.5 text-xs font-semibold ${title.status === "rejected" ? "bg-[#fbe8e4] text-(--wn-danger)" : title.status === "delivered" ? "bg-[#e8f2ec] text-(--wn-ok)" : "bg-[#eceef7] text-(--wn-navy)"}`}>
          {title.status === "approval_pending" && title.pending_step ? `${title.pending_step}차 ` : ""}
          {title.status === "approved" ? "결재 완료" : STATUS[title.status] ?? "상태 확인"}
        </span>}
      </div>
      <ReportAnalysis enabled={previewEnabled} analysisEnabled={analysisEnabled}
        reportNo={reportNo} originalBody={title.body_markdown} evidence={report.data?.evidence ?? []}
        renderDocument={(body, references) => <DocumentBody text={body} references={references} />}
        renderEvidence={(item) => <EvidenceDetail key={item.ref_label} item={item} />}>
      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1.5fr)_minmax(300px,1fr)]">
        <div className="space-y-4"><article className="wn-card-surface border border-(--wn-line) bg-white p-6 sm:p-8"><div className="mb-5 flex items-center gap-2 border-b border-(--wn-line) pb-3 text-xs text-(--wn-muted)"><FileText className="size-4" />보고서 본문</div><DocumentBody text={title.body_markdown} references={refs} /></article>{title.appendix_markdown ? <section className="wn-card-surface border border-(--wn-line) bg-white p-6 sm:p-8"><p className="mb-4 text-xs text-(--wn-muted)">별첨</p><DocumentBody text={title.appendix_markdown} references={refs} /></section> : null}</div>
        <aside><div className="mb-3 flex items-center gap-2"><Link2 className="size-4 text-(--wn-muted)" /><h2 className="text-base font-semibold">근거</h2><span className="text-xs text-(--wn-muted)">{report.data?.evidence.length ?? 0}건</span></div><p className="mb-3 text-xs leading-5 text-(--wn-muted)">본문의 근거 번호를 선택하면 해당 항목으로 이동합니다. 제공처 값이 달라졌을 수 있어 저장된 요약과 구분해 보여줍니다.</p>{report.data?.evidence.length ? <ul className="space-y-2">{report.data.evidence.map((item) => <EvidenceDetail key={item.ref_label} item={item} />)}</ul> : <p className="wn-card-surface border border-(--wn-line) bg-white p-4 text-sm text-(--wn-muted)">저장된 근거가 없습니다.</p>}</aside>
      </div>
      </ReportAnalysis>
    </> : null}
  </div>;
}

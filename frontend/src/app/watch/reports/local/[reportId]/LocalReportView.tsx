"use client";

import { useQuery } from "@tanstack/react-query";
import axios from "axios";
import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";

import { useAuthDialog } from "@/meerkit";
import { MockDataLabel } from "../../../_components/MockDataLabel";
import { localReadOnlyPreview, readWatch, useWatchReadAccess } from "../../../_components/readAccess";
import { mockHomeReport } from "../../../homeMockData";
import { LocalApproval, type Actor } from "./LocalApproval";
import { ReportAnalysis, type ReportEvidence } from "./ReportAnalysis";
import { ReportDocument, type ReportDocumentData, type TimelineLayout } from "./ReportDocument";

type Evidence = ReportEvidence & { observed_at?: string | null };
type Result = {
  report: ReportDocumentData;
  evidence: Evidence[];
  analysis_preview?: boolean;
  approval_preview?: boolean;
  workflow?: { actor: Actor; analysis: boolean; initial_review: boolean };
  initial_review_preview?: boolean;
};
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
    const label = /^\[(근거-\d+)\]$/.exec(part)?.[1];
    if (!label) return part;
    return references.has(label)
      ? <a key={`${index}-${part}`} href={`#${label}`} className="ml-1 whitespace-nowrap rounded bg-[#f2ece4] px-1.5 py-0.5 text-xs font-medium text-(--wn-navy) hover:underline">{label}</a>
      : label;
  })}</>;
}

type TimelineGroup = { time: string; records: string[]; stacked: boolean };
const TIMED_RECORD = /^(\d{2}:\d{2}(?::\d{2})?)(?:\s+·\s+|\s+)(.+)$/;
const INCIDENT_RECORD_TYPES = new Map([
  ["detection", { label: "탐지", tone: "text-(--wn-danger)" }],
  ["action", { label: "조치", tone: "text-(--wn-warn)" }],
  ["recovery", { label: "복구 확인", tone: "text-(--wn-ok)" }],
  ["evidence", { label: "관측", tone: "text-(--wn-muted)" }],
  ["context", { label: "경과", tone: "text-(--wn-muted)" }],
]);
const UNCLASSIFIED_RECORD = { label: "기록", tone: "text-(--wn-muted)" };

function groupTimelineRecords(lines: string[], groupIncidentTimeline = false): (string | TimelineGroup)[] {
  const blocks: (string | TimelineGroup)[] = [];
  let groups: Map<string, TimelineGroup> | null = groupIncidentTimeline ? new Map() : null;
  for (const line of lines) {
    const heading = /^#{1,2}\s+(.+?)\s*$/.exec(line);
    if (heading) groups = groupIncidentTimeline || /^주요\s*기록(?:\s*\(KST\))?$/i.test(heading[1]) ? new Map() : null;

    const record = TIMED_RECORD.exec(line.trim());
    if (!record) {
      blocks.push(line);
      if (line.trim() && !heading) groups?.clear();
      continue;
    }
    const [, time, text] = record;
    const existing = groups?.get(time);
    if (existing) {
      existing.records.push(text);
      continue;
    }
    const block = { time, records: [text], stacked: groups !== null };
    groups?.set(time, block);
    blocks.push(block);
  }
  return blocks;
}

function IncidentTimelineGroup({ group, recordTypes, references }: {
  group: TimelineGroup;
  recordTypes: Map<string, string>;
  references: Set<string>;
}) {
  return <div className="grid gap-2 border-t border-(--wn-line) py-2 sm:grid-cols-[4.75rem_minmax(0,1fr)]">
    <time dateTime={group.time} className="font-mono text-xs leading-6 font-semibold tabular-nums text-(--wn-navy)">{group.time}</time>
    <ul className="ml-1 space-y-2 border-l border-(--wn-line) pl-4 sm:ml-0">
      {group.records.map((record, index) => {
        const types = new Set([...record.matchAll(/\[(근거-\d+)\]/g)]
          .map(([, label]) => recordTypes.get(label)).filter(type => typeof type === "string"));
        const type = types.size === 1 ? types.values().next().value : undefined;
        const { label, tone } = INCIDENT_RECORD_TYPES.get(type ?? "") ?? UNCLASSIFIED_RECORD;
        return <li key={index} className="relative grid gap-y-0.5 text-sm leading-6 sm:grid-cols-[5rem_minmax(0,1fr)] sm:gap-x-2">
          <span className={`font-semibold ${tone}`}>
            <span aria-hidden="true" className="absolute top-2 -left-5 size-2 rounded-full bg-current" />{label}
          </span>
          <p className="wrap-anywhere"><Inline text={record} references={references} /></p>
        </li>;
      })}
    </ul>
  </div>;
}

function DocumentBody({ text, references, timeline, evidence = [] }: {
  text: string;
  references: Set<string>;
  timeline?: TimelineLayout;
  evidence?: ReportEvidence[];
}) {
  const lines = text.split(/\r?\n/);
  const incidentTimeline = timeline === "incident";
  const recordTypes = new Map<string, string>();
  for (const item of evidence) {
    const linkType = item.detail?.link_type;
    if (typeof linkType === "string") recordTypes.set(item.ref_label, linkType);
  }
  return <div className="space-y-3 text-sm leading-7 text-(--wn-ink)">{(timeline ? groupTimelineRecords(lines, incidentTimeline) : lines).map((line, index) => {
    if (typeof line !== "string") {
      if (incidentTimeline) return <IncidentTimelineGroup key={index} group={line} recordTypes={recordTypes} references={references} />;
      return <div key={index} className={`border-t border-(--wn-line) pt-2 ${line.stacked ? "" : "grid grid-cols-[4.25rem_minmax(0,1fr)] items-baseline gap-2"}`}>
        <time dateTime={line.time} className="block font-mono text-xs font-semibold tabular-nums text-(--wn-muted)">{line.time}</time>
        {line.stacked ? <ul className="mt-1 space-y-1 border-l border-(--wn-line) pl-3">
          {line.records.map((record, recordIndex) => (
            <li key={recordIndex} className="wrap-anywhere"><Inline text={record} references={references} /></li>
          ))}
        </ul> : <p className="wrap-anywhere"><Inline text={line.records[0]} references={references} /></p>}
      </div>;
    }
    if (!line.trim()) return null;
    if (line.startsWith("### ")) return <h4 key={index} className="pt-1 font-semibold"><Inline text={line.slice(4)} references={references} /></h4>;
    if (line.startsWith("## ")) return <h3 key={index} className="pt-3 text-base font-semibold"><Inline text={line.slice(3)} references={references} /></h3>;
    if (line.startsWith("# ")) return <h2 key={index} className="text-lg font-semibold"><Inline text={line.slice(2)} references={references} /></h2>;
    return <p key={index} className="whitespace-pre-wrap break-words"><Inline text={line} references={references} /></p>;
  })}</div>;
}
function Value({ label, value }: { label: string; value: string | number | null | undefined }) {
  if (value === null || value === undefined || value === "") return null;
  return <div className="flex gap-3 border-t border-[#f1ebe4] py-2 text-xs"><dt className="w-20 shrink-0 text-(--wn-muted)">{label}</dt><dd className="min-w-0 break-all text-(--wn-ink)">{value}</dd></div>;
}
function EvidenceDetail({ item, inDocument = false }: { item: Evidence; inDocument?: boolean }) {
  const d = item.detail;
  return <li id={item.ref_label} tabIndex={-1} className={`scroll-mt-5 ${inDocument
    ? "min-w-0 py-4 last:pb-0 target:bg-(--wn-paper) lg:last:pb-4"
    : "wn-card-surface border border-(--wn-line) bg-white p-4"}`}>
    <div className="flex flex-wrap items-center gap-2">
      <span className="rounded bg-(--wn-cream) px-2 py-1 text-xs font-semibold text-(--wn-navy)">{item.ref_label}</span>
      <span className="text-xs text-(--wn-muted)">{TYPE[item.source_type] ?? item.source_type} · {item.source_system}</span>
      {item.added_by_author ? <span className="rounded bg-(--wn-cream) px-2 py-1 text-xs font-medium text-(--wn-navy)">담당자 추가</span> : null}
      {inDocument && item.observed_at ? <time className="text-xs tabular-nums text-(--wn-muted)" dateTime={item.observed_at}>{timeKst(item.observed_at)}</time> : null}
    </div>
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
  const errorResponse = axios.isAxiosError(report.error) ? report.error.response : undefined;
  const errorCode = errorResponse?.status;
  const approvedNeedsLogin = localReadOnlyPreview && errorResponse?.headers["x-watch-error"] === "APPROVED_LOGIN_REQUIRED";
  const showApprovedStatus = approvedNeedsLogin && errorResponse?.headers["x-watch-approval-preview"] === "status";
  const title = report.data?.report;
  const workflow = localReadOnlyPreview ? undefined : report.data?.workflow;
  const analysisEnabled = localReadOnlyPreview ? report.data?.analysis_preview === true : workflow?.analysis === true;
  const initialReviewEnabled = localReadOnlyPreview ? report.data?.initial_review_preview === true : workflow?.initial_review === true;
  const previewEnabled = localReadOnlyPreview ? report.data?.approval_preview === true : Boolean(workflow);
  const view = search.get("view");
  const showBaseNumber = previewEnabled && (view === "versions" || view === "approval");
  const showWorkflowHeading = showBaseNumber || (previewEnabled && analysisEnabled && (view === "analysis" || view === "review"));
  const sample = mock && access.canRead ? mockHomeReport(reportNo) : undefined;

  function renderReport(document: ReportDocumentData, evidence: Evidence[]) {
    return <ReportDocument report={document} evidence={evidence}
      alignNavigationWithTabs={previewEnabled}
      approvedTime={document.approved_at ? timeKst(document.approved_at) : undefined}
      renderText={(body, references, timeline) => <DocumentBody text={body} references={references} timeline={timeline}
        evidence={timeline === "incident" ? evidence : undefined} />}
      renderEvidence={item => <EvidenceDetail key={item.ref_label} item={item} inDocument />} />;
  }

  if (approvedNeedsLogin) {
    return <div className="mx-auto max-w-[1250px] space-y-4 pb-10">
      {showApprovedStatus ? <Link href="/watch/reports" className="inline-flex items-center gap-1.5 text-sm text-(--wn-muted)">
        <ArrowLeft className="size-4" />보고서 목록으로 돌아가기
      </Link> : null}
      {showApprovedStatus && view === "approval" ? <LocalApproval reportNo={reportNo} /> : null}
      <section className="wn-card-surface border border-(--wn-line) bg-white p-6">
        <h1 className="text-lg font-semibold">승인본 열람</h1>
        <p className="mt-2 text-sm text-(--wn-muted)">해당 보고서의 상신자와 결재자는 로그인 화면에서 승인본을 열 수 있습니다.</p>
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <Link href={`http://localhost:3000/watch/reports/local/${encodeURIComponent(reportNo)}`}
            className="rounded bg-(--wn-navy) px-3 py-2 text-sm text-white">로그인 후 승인본 열기</Link>
          {showApprovedStatus && view !== "approval" ? <Link href="?view=approval" className="text-sm text-(--wn-navy) underline">
            결재 상태 보기
          </Link> : null}
        </div>
      </section>
    </div>;
  }
  if (sample) {
    return (
      <div className="mx-auto max-w-[1250px] pb-10">
        <Link href="/watch/reports" className="mb-5 inline-flex items-center gap-1.5 text-sm text-(--wn-muted) hover:text-(--wn-navy)">
          <ArrowLeft className="size-4" />보고서 목록으로 돌아가기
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
    <Link href="/watch/reports" className="mb-5 inline-flex items-center gap-1.5 text-sm text-(--wn-muted) hover:text-(--wn-navy)"><ArrowLeft className="size-4" />보고서 목록으로 돌아가기</Link>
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
      {showWorkflowHeading ? <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-xs font-semibold text-(--wn-muted)">
            {title.kind === "daily" ? "일일 종합" : "긴급 장애 조치"}{title.report_stage ? ` · ${STAGE[title.report_stage] ?? title.report_stage}` : ""}
          </p>
          <h1 className="mt-1 text-xl font-semibold">{title.title}</h1>
          <p className="mt-1 text-xs text-(--wn-muted)">
            {title.report_no}{showBaseNumber ? "" : `-${String(title.revision_no).padStart(3, "0")}`}
            {title.approved_at ? ` · ${timeKst(title.approved_at)} 승인` : ""}
          </p>
        </div>
        {showBaseNumber ? null : <span className={`rounded-full px-3 py-1.5 text-xs font-semibold ${title.status === "rejected" ? "bg-[#fbe8e4] text-(--wn-danger)" : title.status === "delivered" ? "bg-[#e8f2ec] text-(--wn-ok)" : "bg-[#eceef7] text-(--wn-navy)"}`}>
          {title.status === "approval_pending" && title.pending_step ? `${title.pending_step}차 ` : ""}
          {title.status === "approved" ? "결재 완료" : STATUS[title.status] ?? "상태 확인"}
        </span>}
      </div> : null}
      <ReportAnalysis key={`${access.scope}:${reportNo}`} loginActor={workflow?.actor}
        enabled={previewEnabled} analysisEnabled={analysisEnabled} initialReviewEnabled={initialReviewEnabled}
        reportNo={reportNo} revisionNo={title.revision_no} originalBody={title.body_markdown} evidence={report.data?.evidence ?? []}
        renderDocument={(body, references) => <DocumentBody text={body} references={references} />}
        renderEvidence={(item) => <EvidenceDetail key={item.ref_label} item={item} />}
        renderSavedReport={({ evidence, ...version }) => renderReport({ ...title, ...version, pending_step: null, approved_at: undefined }, evidence)}>
        {renderReport(title, report.data?.evidence ?? [])}
      </ReportAnalysis>
    </> : null}
  </div>;
}

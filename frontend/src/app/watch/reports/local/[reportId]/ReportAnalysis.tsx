"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import axios from "axios";
import { useSearchParams } from "next/navigation";
import { useId, useRef, useState, type ReactNode } from "react";

import { readWatch, useWatchReadAccess, writeWatch } from "../../../_components/readAccess";
import { LocalApproval, type Actor, type ApprovalState } from "./LocalApproval";
import type { ReportDocumentData } from "./ReportDocument";

type AnalysisLog = {
  id: string;
  name: string;
  summary: string;
  occurred_at: string;
  received_at: string;
};
type AnalysisAttempt = {
  id: string;
  mode: "original" | "retry" | "latest";
  attempted_at: string;
  input_no: number;
  log_count: number;
};
type AnalysisState = {
  original: { logs: AnalysisLog[] };
  attempts: AnalysisAttempt[];
  saved_revision_no: number | null;
  candidate: {
    attempt_id: string;
    body_markdown: string;
    log_count: number;
    added_evidence: (AnalysisLog & { ref_label: string })[];
  } | null;
};
type AnalysisAction = { mode: "retry" | "latest"; request_id: string };
type ReportTab = "report" | "analysis" | "review" | "versions" | "approval";
export type ReportEvidence = {
  ref_label: string;
  source_system: string;
  source_type: string;
  source_id: string;
  source_revision: string | null;
  masked_excerpt: string | null;
  added_by_author?: boolean;
  retrieved_at: string;
  source_status: "available" | "not_found" | "unavailable" | "not_supported";
  detail: Record<string, string | number | null> | null;
};
type SavedVersion = Pick<ReportDocumentData, "revision_no" | "title" | "status" | "body_markdown" | "appendix_markdown" | "source_type"> & {
  rejection_reason?: string | null;
  created_at: string;
  evidence: ReportEvidence[];
};
type RenderDocument = (body: string, refs: Set<string>) => ReactNode;
type WorkingVersionSave = {
  previous_request_id?: string;
  mode: "current" | "new";
  revision_no: number;
  expected_body: string;
  body: string;
  evidence_additions: { event_id: string; ref_label: string }[];
};
type EvidenceOption = {
  event_id: string;
  event_name: string;
  occurred_at: string;
  received_at: string;
  summary: string | null;
  arrived_after_analysis: boolean;
};

const TABS = [
  { id: "report", label: "보고서" },
  { id: "analysis", label: "분석 기록" },
  { id: "review", label: "문서 검토" },
  { id: "approval", label: "결재" },
  { id: "versions", label: "버전 이력" },
] as const;
const ATTEMPT = { original: "최초 초안", retry: "같은 입력으로 재시도", latest: "최신 로그로 다시 분석" };
const panel = "wn-card-surface border border-(--wn-line) bg-white p-4 sm:p-5";
const actionButton = "rounded-md border border-(--wn-line) px-3 py-2 text-sm font-medium text-(--wn-navy) hover:bg-(--wn-cream) disabled:opacity-50";
const kst = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
});

function AnalysisHistory({ data, evidence, pending, onRun }: {
  data: AnalysisState; evidence: ReportEvidence[]; pending: boolean;
  onRun: (mode: AnalysisAction["mode"]) => void;
}) {
  return (
    <div className="space-y-4">
      <section className={panel}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="font-semibold">분석 시도</h2>
          <div className="flex flex-wrap gap-2">
            <button className={actionButton} disabled={pending} onClick={() => onRun("retry")}>같은 입력으로 재시도</button>
            <button className={actionButton} disabled={pending} onClick={() => onRun("latest")}>최신 로그로 다시 분석</button>
          </div>
        </div>
        <ul className="mt-3 divide-y divide-(--wn-line) border-t border-(--wn-line) text-sm">
          {data.attempts.map(attempt => (
            <li key={attempt.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2">
              <span className="font-medium">{ATTEMPT[attempt.mode]}</span>
              <span>입력 묶음 {attempt.input_no} · {attempt.log_count}건</span>
              <time className="text-(--wn-muted)" dateTime={attempt.attempted_at}>{kst.format(new Date(attempt.attempted_at))} KST</time>
            </li>
          ))}
        </ul>
      </section>
      <div className="grid gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(16rem,1fr)]">
        <section className={panel}>
          <h2 className="font-semibold">000판 전체 입력 로그 <span className="text-sm">{data.original.logs.length}건</span></h2>
          <div className="mt-3 max-h-[30rem] overflow-auto">
            <table className="w-full table-fixed text-left text-xs">
              <thead className="sticky top-0 bg-white text-(--wn-muted)">
                <tr className="border-b border-(--wn-line)">
                  <th scope="col" className="w-28 py-2 pr-2 font-medium">발생 (KST)</th>
                  <th scope="col" className="py-2 font-medium">이벤트 · 요약</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-(--wn-line)">
                {data.original.logs.map(log => (
                  <tr key={log.id}>
                    <td className="py-2 pr-2 align-top tabular-nums">
                      <time dateTime={log.occurred_at}>{kst.format(new Date(log.occurred_at))}</time>
                    </td>
                    <td className="py-2">
                      <p className="break-all font-medium">{log.name}</p>
                      <p>{log.summary}</p>
                      <p className="break-all text-(--wn-muted)">{log.id}</p>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
        <section className={panel}>
          <h2 className="font-semibold">000판 인용 근거 <span className="text-sm">{evidence.length}건</span></h2>
          <ul className="mt-3 divide-y divide-(--wn-line) text-sm">
            {evidence.map(item => (
              <li key={item.ref_label} className="py-2">
                <span className="font-medium">{item.ref_label}</span> · {item.masked_excerpt}
                <p className="break-all text-xs text-(--wn-muted)">{item.source_id}</p>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  );
}

function CandidateReview({
  originalBody, originalCount, evidenceCount, candidate, savedVersion, pending, onSave, onOpenVersion, renderDocument,
}: {
  originalBody: string; originalCount: number; evidenceCount: number;
  savedVersion: number | null; pending: boolean; onSave: (attemptId: string) => void;
  onOpenVersion: (revision: number) => void;
  candidate: AnalysisState["candidate"]; renderDocument: RenderDocument;
}) {
  if (!candidate) return <p className={panel}>분석 기록에서 최신 로그로 다시 분석하면 비교할 후보가 여기에 표시됩니다.</p>;
  const added = candidate.added_evidence;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap justify-end gap-2">
        {savedVersion === null ? (
          <button type="button" className={actionButton} onClick={() => onSave(candidate.attempt_id)} disabled={pending}>
            {pending ? "저장 중…" : "새 버전 저장"}
          </button>
        ) : (
          <button type="button" className={actionButton} onClick={() => onOpenVersion(savedVersion)}>001판 보기</button>
        )}
      </div>
      <div className="grid gap-px overflow-hidden rounded-lg border border-(--wn-line) bg-(--wn-line) lg:grid-cols-2">
        <section className="min-w-0 bg-white p-4 sm:p-5">
          <h2 className="font-semibold">000판</h2>
          <p className="mb-3 text-sm text-(--wn-muted)">입력 {originalCount}건 · 인용 근거 {evidenceCount}건</p>
          {renderDocument(originalBody, new Set())}
        </section>
        <section className="min-w-0 bg-white p-4 sm:p-5">
          <h2 className="font-semibold">재분석 후보</h2>
          <p className="mb-3 text-sm text-(--wn-muted)">입력 {candidate.log_count}건 · 추가 근거 {added.length}건</p>
          {renderDocument(candidate.body_markdown, new Set(added.map(item => item.ref_label)))}
        </section>
      </div>
      <section className={panel}>
        <h2 className="font-semibold">추가된 근거</h2>
        <ul className="mt-2 space-y-2 text-sm">
          {added.map(item => (
            <li key={item.id} id={item.ref_label} className="scroll-mt-4">
              <p className="font-medium">{item.ref_label} · {item.summary}</p>
              <p className="text-xs text-(--wn-muted)">
                발생 {kst.format(new Date(item.occurred_at))} · 수신 {kst.format(new Date(item.received_at))} KST
              </p>
              <p className="break-all text-xs text-(--wn-muted)">{item.id}</p>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

function VersionHistory({ reportNo, versions, selected, onSelect, editableRevision, onEdit, renderDocument, renderEvidence }: {
  reportNo: string; versions: SavedVersion[]; selected: string | null;
  onSelect: (revision: number) => void; editableRevision: number | null; onEdit: () => void;
  renderDocument: RenderDocument;
  renderEvidence: (item: ReportEvidence) => ReactNode;
}) {
  const active = versions.find(version => String(version.revision_no).padStart(3, "0") === selected) ?? versions[0];
  if (!active) return <p className={panel}>저장된 보고서 판이 없습니다.</p>;
  const refs = new Set(active.evidence.map(item => item.ref_label));
  const status: Record<string, string> = {
    draft: "초안", completed: "작성 완료", approval_pending: "결재 대기", approved: "결재 완료", rejected: "반려",
  };
  return (
    <div className="space-y-4">
      <section className={panel}>
        <h2 className="font-semibold">버전 이력</h2>
        <ul className="mt-2 divide-y divide-(--wn-line)">
          {versions.map(version => (
            <li key={version.revision_no} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2 text-sm">
              <button type="button" className={`${actionButton} aria-pressed:bg-(--wn-cream)`} aria-pressed={active.revision_no === version.revision_no}
                onClick={() => onSelect(version.revision_no)}>
                {String(version.revision_no).padStart(3, "0")}판
              </button>
              <span>{status[version.status] ?? version.status}</span>
              <span>인용 근거 {version.evidence.length}건</span>
              <time className="text-(--wn-muted)" dateTime={version.created_at}>{kst.format(new Date(version.created_at))} KST</time>
            </li>
          ))}
        </ul>
      </section>
      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1.5fr)_minmax(18rem,1fr)]">
        <section className={panel}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-semibold">{reportNo}-{String(active.revision_no).padStart(3, "0")}</h2>
            {active.revision_no === editableRevision ? <button type="button" className={actionButton} onClick={onEdit}>
              {active.status === "rejected" ? "반려 사유 반영" : "상신 전 수정"}
            </button> : null}
          </div>
          {active.status === "rejected" && active.rejection_reason ? <p className="my-3 whitespace-pre-wrap wrap-anywhere text-sm text-(--wn-danger)">
            <strong>반려 사유</strong> · {active.rejection_reason}
          </p> : null}
          {renderDocument(active.body_markdown, refs)}
          {active.appendix_markdown ? <div className="mt-4 border-t border-(--wn-line) pt-3">
            <h3 className="font-semibold">별첨</h3>
            {renderDocument(active.appendix_markdown, refs)}
          </div> : null}
        </section>
        <aside>
          <h2 className="mb-2 font-semibold">이 판의 인용 근거 {active.evidence.length}건</h2>
          <ul className="space-y-2">{active.evidence.map(renderEvidence)}</ul>
        </aside>
      </div>
    </div>
  );
}

function InitialReview({ originalBody, pending = false, error, onSave, children }: {
  originalBody: string;
  pending?: boolean;
  error?: string;
  onSave?: (body?: string) => void;
  children: ReactNode;
}) {
  const [body, setBody] = useState(originalBody);
  const [confirmed, setConfirmed] = useState(false);
  return <div className="space-y-4">
    <form className={`${panel} space-y-3`} onSubmit={event => {
      event.preventDefault();
      if (confirmed && !pending && body.trim()) onSave?.(body === originalBody ? undefined : body);
    }}>
      <h2 className="font-semibold">000판 검토</h2>
      {!onSave ? <p className="text-sm text-(--wn-muted)">001판이 저장된 보고서의 000판을 읽기 전용으로 표시합니다.</p> : null}
      <details>
        <summary className="cursor-pointer text-sm font-medium text-(--wn-navy)">본문 수정</summary>
        <label className="mt-2 block text-sm">
          보고서 본문
          <textarea className="mt-1 block w-full rounded-md border border-(--wn-line) px-3 py-2 leading-6"
            rows={12} maxLength={20000} value={body} disabled={pending} readOnly={!onSave}
            onChange={event => { setBody(event.target.value); setConfirmed(false); }} />
        </label>
      </details>
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={confirmed} disabled={pending || !onSave} onChange={event => setConfirmed(event.target.checked)} />
          본문과 인용 근거를 확인했습니다
        </label>
        <button type="submit" className={actionButton} disabled={!confirmed || pending || !onSave || !body.trim()}>
          {pending ? "저장 중…" : "001판 저장"}
        </button>
      </div>
      {error ? <p role="alert" className="text-sm text-(--wn-danger)">{error}</p> : null}
    </form>
    {children}
  </div>;
}

function WorkingVersionReview({ revisionNo, originalBody, pending, error, onSave, onOpenOriginal, onOpenApproval,
  correction, daily, evidencePath, evidence, children }: {
  daily: boolean;
  correction?: ApprovalState["requests"][number];
  revisionNo: number;
  originalBody: string;
  pending: boolean;
  error?: string;
  onSave: (action: WorkingVersionSave) => void;
  onOpenOriginal: () => void;
  onOpenApproval: () => void;
  evidencePath?: string;
  evidence: ReportEvidence[];
  children: ReactNode;
}) {
  const [expectedBody] = useState(originalBody);
  const [body, setBody] = useState(originalBody);
  const editor = useRef<HTMLTextAreaElement>(null);
  const pickerId = useId();
  const [pickerOpen, setPickerOpen] = useState(false);
  const [selectionError, setSelectionError] = useState("");
  const [added, setAdded] = useState<(EvidenceOption & { ref_label: string })[]>([]);
  const { scope } = useWatchReadAccess();
  const options = useQuery<{ events: EvidenceOption[] }>({
    queryKey: ["watch", "report-evidence-options", evidencePath, revisionNo, scope],
    enabled: Boolean(evidencePath) && pickerOpen,
    queryFn: ({ signal }) => readWatch(`${evidencePath}/evidence-options`, { signal, params: { revision_no: revisionNo } }),
    retry: false,
  });
  const activeAdditions = added.filter(item => body.includes(`[${item.ref_label}]`));
  const registered = new Map(evidence.filter(item => (item.source_type === "event" || item.source_type === "security_event") && item.source_system === "local_demo")
    .map(item => [item.source_id, item.ref_label]));
  for (const item of added) registered.set(item.event_id, item.ref_label);
  const label = `${String(revisionNo).padStart(3, "0")}판`;
  function save(mode: WorkingVersionSave["mode"]) {
    onSave({ mode, revision_no: revisionNo, expected_body: expectedBody, body,
      previous_request_id: correction?.id,
      evidence_additions: activeAdditions.map(({ event_id, ref_label }) => ({ event_id, ref_label })),
    });
  }
  function insertEvidence(event: EvidenceOption) {
    const existingLabel = registered.get(event.event_id);
    const lastRef = Math.max(0, ...[...evidence, ...added].map(item => Number(/^근거-(\d+)$/.exec(item.ref_label)?.[1] ?? 0)));
    const refLabel = existingLabel ?? `근거-${lastRef + 1}`;
    const cursor = editor.current?.selectionEnd ?? body.length;
    const before = body.slice(0, cursor);
    const after = body.slice(cursor);
    const token = `${before && !/\s$/.test(before) ? " " : ""}[${refLabel}]${after && !/^\s|^[.,!?)]/.test(after) ? " " : ""}`;
    const nextBody = before + token + after;
    if (nextBody.length > 20000) {
      setSelectionError("본문이 20,000자를 넘습니다. 본문을 줄인 뒤 근거를 추가해 주세요.");
      return;
    }
    if (!existingLabel) setAdded(items => [...items, { ...event, ref_label: refLabel }]);
    setBody(nextBody);
    setSelectionError("");
    setPickerOpen(false);
    requestAnimationFrame(() => {
      editor.current?.focus();
      editor.current?.setSelectionRange(cursor + token.length, cursor + token.length);
    });
  }

  return <div className="space-y-4">
    <section className={`${panel} space-y-3`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-semibold">{label} · {correction ? "반려 사유 반영" : "상신 전 수정"}</h2>
        <div className="flex flex-wrap gap-2">
          <button type="button" className={actionButton} disabled={pending} onClick={onOpenOriginal}>000판 검토 화면 보기</button>
          <button type="button" className={actionButton} disabled={pending} onClick={onOpenApproval}>결재 보기</button>
        </div>
      </div>
      {correction ? <div className="space-y-1 text-sm">
        <p className="whitespace-pre-wrap wrap-anywhere text-(--wn-danger)"><strong>반려 사유</strong> · {correction.steps.find(step => step.decision === "rejected")?.reason_text}</p>
        <p>{label}은 그대로 보존됩니다. 수정한 내용은 {String(revisionNo + 1).padStart(3, "0")}판으로 저장한 뒤 1차부터 다시 상신해 주세요.</p>
      </div> : null}
      <label className="block text-sm">
        보고서 본문
        <textarea ref={editor} className="mt-1 block w-full rounded-md border border-(--wn-line) px-3 py-2 leading-6"
          rows={12} maxLength={20000} value={body} disabled={pending} onChange={event => setBody(event.target.value)} />
      </label>
      <div className="flex flex-wrap gap-2">
        {evidencePath ? <button type="button" className={actionButton} disabled={pending}
          aria-controls={pickerId} aria-expanded={pickerOpen} onClick={() => {
            setPickerOpen(open => !open);
            setSelectionError("");
          }}>근거 추가</button> : null}
        {!correction ? <button type="button" className={actionButton} disabled={pending || !body.trim() || body === expectedBody}
          onClick={() => save("current")}>현재 판에 저장</button> : null}
        <button type="button" className={actionButton} disabled={pending || !body.trim() || revisionNo >= 999
          || Boolean(correction && body.trim() === expectedBody.trim())}
          onClick={() => save("new")}>새 버전 저장</button>
      </div>
      {evidencePath ? <section id={pickerId} hidden={!pickerOpen} className="border-t border-(--wn-line) pt-3"
        aria-label={daily ? "기준일 로그에서 근거 선택" : "사건 로그에서 근거 선택"}>
        <h3 className="text-sm font-semibold">{daily ? "기준일 로그" : "이 사건의 로그"}</h3>
        {pickerOpen && options.isPending ? <p role="status" className="mt-2 text-sm">로그를 불러오고 있습니다.</p> : null}
        {options.isError ? <div className="mt-2 flex items-center gap-2 text-sm" role="alert">
          <span>로그를 불러오지 못했습니다.</span>
          <button type="button" className="underline" onClick={() => { void options.refetch(); }}>다시 불러오기</button>
        </div> : null}
        {options.data?.events.length === 0 ? <p className="mt-2 text-sm">선택할 로그가 없습니다.</p> : null}
        <ul className="mt-2 divide-y divide-(--wn-line)">
          {options.data?.events.map(event => (
            <li key={event.event_id}>
              <button type="button" disabled={pending} onClick={() => insertEvidence(event)}
                className="flex w-full flex-wrap items-center gap-x-3 gap-y-1 px-2 py-2 text-left text-sm hover:bg-(--wn-cream)">
                <time className="shrink-0 tabular-nums text-(--wn-muted)" dateTime={event.occurred_at}>{kst.format(new Date(event.occurred_at))}</time>
                <span className="min-w-44 flex-1">{event.summary ?? event.event_name}</span>
                {registered.get(event.event_id) ? <span className="text-xs text-(--wn-muted)">{registered.get(event.event_id)}</span> : null}
                {event.arrived_after_analysis ? <span className="rounded bg-(--wn-cream) px-2 py-1 text-xs text-(--wn-navy)">담당자 추가</span> : null}
              </button>
            </li>
          ))}
        </ul>
      </section> : null}
      {selectionError ? <p role="alert" className="text-sm text-(--wn-danger)">{selectionError}</p> : null}
      {activeAdditions.length > 0 ? <section className="border-t border-(--wn-line) pt-3 text-sm" aria-label="저장할 근거">
        <h3 className="font-medium">저장할 근거</h3>
        <ul className="mt-2 space-y-1">
          {activeAdditions.map(item => <li key={item.event_id} className="flex flex-wrap gap-x-2">
            <span className="font-medium text-(--wn-navy)">{item.ref_label}</span><span>{item.summary ?? item.event_name}</span>
            <span className="text-xs text-(--wn-muted)">담당자 추가</span>
          </li>)}
        </ul>
      </section> : null}
      {pending ? <p role="status" className="text-sm text-(--wn-muted)">저장 중입니다.</p> : null}
      {error ? <p role="alert" className="text-sm text-(--wn-danger)">{error}</p> : null}
    </section>
    {children}
  </div>;
}

export function ReportAnalysis({ enabled, analysisEnabled, initialReviewEnabled, reportNo, revisionNo, loginActor,
  originalBody, evidence, renderDocument, renderEvidence, renderSavedReport, children }: {
  enabled: boolean; analysisEnabled: boolean; initialReviewEnabled: boolean; reportNo: string; revisionNo: number;
  loginActor?: Actor;
  originalBody: string; evidence: ReportEvidence[];
  renderDocument: RenderDocument; renderEvidence: (item: ReportEvidence) => ReactNode;
  renderSavedReport: (version: SavedVersion) => ReactNode;
  children: ReactNode;
}) {
  const [previewActor, setApprovalActor] = useState<Actor>("author");
  const approvalActor = loginActor ?? previewActor;
  const { scope } = useWatchReadAccess();
  const search = useSearchParams();
  const view = search.get("view");
  const availableTabs = TABS.filter(item => {
    if (item.id === "analysis") return analysisEnabled;
    if (item.id === "review") return (analysisEnabled || initialReviewEnabled) && (!loginActor || loginActor === "author");
    return true;
  });
  const tab = availableTabs.find(item => item.id === view)?.id ?? "report";
  const reviewOriginal = initialReviewEnabled && tab === "review" && revisionNo > 0 && search.get("revision") === "000";
  const base = `/reports/${encodeURIComponent(reportNo)}`;
  const client = useQueryClient();
  const queryKey = ["watch", "report-analysis", reportNo, scope];
  const state = useQuery<AnalysisState>({
    queryKey,
    enabled: enabled && analysisEnabled && (tab === "analysis" || (tab === "review" && revisionNo === 0)),
    queryFn: ({ signal }) => readWatch<AnalysisState>(`${base}/analysis`, { signal }),
    retry: false,
  });
  const versionsKey = ["watch", "report-versions", reportNo, scope];
  const versions = useQuery<{ versions: SavedVersion[] }>({
    queryKey: versionsKey,
    enabled: enabled && (tab === "versions" || reviewOriginal),
    queryFn: ({ signal }) => readWatch(`${base}/versions`, { signal }),
    retry: false,
  });
  const originalVersion = reviewOriginal ? versions.data?.versions.find(version => version.revision_no === 0) : undefined;
  const approvalKey = ["watch", "report-approval", reportNo, scope];
  const workingState = useQuery<ApprovalState>({
    queryKey: approvalKey,
    enabled: enabled && initialReviewEnabled && revisionNo > 0 && !reviewOriginal && (tab === "review" || tab === "versions"),
    queryFn: ({ signal }) => readWatch(`${base}/approval`, { signal }),
    retry: false,
  });
  const correction = workingState.data?.requests.find(item => item.id === workingState.data?.correction_request_id
    && item.revision_no === revisionNo && item.status === "rejected");
  const editableRevision = approvalActor === "author" && (workingState.data?.working_version_editable || correction)
    && workingState.data?.latest_revision?.revision_no === revisionNo ? revisionNo : null;
  function selectTab(next: ReportTab, revision?: number) {
    const url = new URL(window.location.href);
    if (next === "report") url.searchParams.delete("view");
    else url.searchParams.set("view", next);
    if (revision === undefined) url.searchParams.delete("revision");
    else url.searchParams.set("revision", String(revision).padStart(3, "0"));
    url.hash = "";
    window.history.pushState(null, "", url);
  }
  const run = useMutation({
    mutationFn: (action: AnalysisAction) => writeWatch<AnalysisState>(`${base}/analysis`, action),
    onSuccess: (data, action) => {
      client.setQueryData(queryKey, data);
      if (action.mode === "latest") selectTab("review");
    },
  });
  const save = useMutation({
    mutationFn: (attempt_id: string) => writeWatch<{ revision_no: number }>(`${base}/versions`, { attempt_id }),
    onSuccess: ({ revision_no }) => {
      client.setQueryData<AnalysisState>(queryKey, data => data && { ...data, saved_revision_no: revision_no });
      void client.invalidateQueries({ queryKey: ["watch", "local-report"] });
      void client.invalidateQueries({ queryKey: ["watch", "report-menu"] });
      void client.invalidateQueries({ queryKey: versionsKey });
      selectTab("versions", revision_no);
    },
    onError: () => { void client.invalidateQueries({ queryKey }); },
  });
  const confirm = useMutation({
    mutationFn: (body?: string) => writeWatch<ApprovalState>(`${base}/approval`, {
      kind: "confirm", actor: "author", confirmed: true, body,
    }),
    onSuccess: data => {
      client.setQueryData(approvalKey, data);
      void client.invalidateQueries({ queryKey: versionsKey });
      void client.invalidateQueries({ queryKey: ["watch", "local-report"] });
      void client.invalidateQueries({ queryKey: ["watch", "report-menu"] });
      void client.invalidateQueries({ queryKey: ["watch", "home3", "reports"] });
      selectTab("approval");
    },
    onError: () => { void client.invalidateQueries({ queryKey: ["watch", "local-report"] }); },
  });
  const saveWorkingVersion = useMutation({
    mutationFn: (action: WorkingVersionSave) => writeWatch<ApprovalState>(`${base}/approval`, {
      kind: "save_working_version", actor: "author", ...action,
    }),
    onSuccess: data => {
      client.setQueryData(approvalKey, data);
      void client.invalidateQueries({ queryKey: versionsKey });
      void client.invalidateQueries({ queryKey: ["watch", "local-report"] });
      void client.invalidateQueries({ queryKey: ["watch", "report-menu"] });
      void client.invalidateQueries({ queryKey: ["watch", "home3", "reports"] });
      selectTab("versions", data.latest_revision?.revision_no);
    },
  });
  function start(mode: AnalysisAction["mode"]) {
    if (run.isError && run.variables?.mode === mode) run.mutate(run.variables);
    else run.mutate({ mode, request_id: crypto.randomUUID() });
  }
  if (!enabled) return children;

  const failure = axios.isAxiosError<{ detail?: string }>(run.error) ? run.error.response?.data?.detail : null;
  const saveFailure = axios.isAxiosError<{ detail?: string }>(save.error) ? save.error.response?.data?.detail : null;
  const confirmFailure = axios.isAxiosError<{ detail?: string }>(confirm.error) ? confirm.error.response?.data?.detail : null;
  const workingFailure = axios.isAxiosError<{ detail?: string }>(saveWorkingVersion.error)
    ? saveWorkingVersion.error.response?.data?.detail : null;
  return (
    <>
      <nav aria-label="보고서 상세 메뉴" className="mb-4 flex flex-wrap gap-1 border-b border-(--wn-line)">
        {availableTabs.map(item => (
          <button key={item.id} type="button" aria-pressed={tab === item.id} onClick={() => selectTab(item.id)}
            className={`border-b-2 px-3 py-2 text-sm ${tab === item.id ? "border-(--wn-navy) font-semibold text-(--wn-navy)" : "border-transparent text-(--wn-muted)"}`}>
            {item.label}
          </button>
        ))}
      </nav>
      {tab === "report" ? children : null}
      {tab === "approval" ? <LocalApproval reportNo={reportNo} actor={approvalActor}
        onActorChange={loginActor ? undefined : setApprovalActor}
        onOpenVersion={revision => selectTab("versions", revision)}
        onOpenInitialReview={initialReviewEnabled ? () => selectTab("review") : undefined} /> : null}
      {tab === "versions" ? (
        <>
          {save.isSuccess ? <p role="status" className="mb-3 text-sm text-(--wn-ok)">001판을 저장했습니다.</p> : null}
          {saveWorkingVersion.isSuccess && saveWorkingVersion.data.latest_revision ? <p role="status" className="mb-3 text-sm text-(--wn-ok)">
            {String(saveWorkingVersion.data.latest_revision.revision_no).padStart(3, "0")}판을 저장했습니다.
          </p> : null}
          {versions.isPending ? <p role="status" className={panel}>버전 이력을 불러오고 있습니다.</p> : null}
          {versions.isError ? <div role="alert" className={panel}>
            <p>버전 이력을 불러오지 못했습니다.</p>
            <button type="button" className="mt-2 text-sm underline" onClick={() => { void versions.refetch(); }}>다시 불러오기</button>
          </div> : null}
          {versions.data ? <VersionHistory reportNo={reportNo} versions={versions.data.versions}
            selected={search.get("revision")} onSelect={revision => selectTab("versions", revision)}
            editableRevision={editableRevision} onEdit={() => { saveWorkingVersion.reset(); selectTab("review"); }}
            renderDocument={renderDocument} renderEvidence={renderEvidence} /> : null}
        </>
      ) : null}
      {tab === "review" && initialReviewEnabled && !(revisionNo === 0 && state.data?.candidate) ? (
        revisionNo === 0 ? <InitialReview originalBody={originalBody} pending={confirm.isPending}
          error={confirm.isError ? confirmFailure ?? "001판을 저장하지 못했습니다." : undefined}
          onSave={body => confirm.mutate(body)}>{children}</InitialReview> : reviewOriginal ? (
          originalVersion ? <InitialReview originalBody={originalVersion.body_markdown}>
            {renderSavedReport(originalVersion)}
          </InitialReview> : <section className={panel} role={versions.isPending ? "status" : "alert"}>
            <p>{versions.isPending ? "000판을 불러오고 있습니다." : "000판을 불러오지 못했습니다."}</p>
            {versions.isError ? <button type="button" className="mt-2 text-sm underline"
              onClick={() => { void versions.refetch(); }}>다시 불러오기</button> : null}
          </section>
        ) : editableRevision !== null ? (
          <WorkingVersionReview key={editableRevision} revisionNo={editableRevision} originalBody={originalBody}
            correction={correction}
            daily={workingState.data?.report_kind === "daily"}
            evidencePath={workingState.data?.working_evidence_addable ? base : undefined} evidence={evidence}
            pending={saveWorkingVersion.isPending} error={saveWorkingVersion.isError ? workingFailure ?? "본문을 저장하지 못했습니다." : undefined}
            onSave={action => saveWorkingVersion.mutate(action)} onOpenOriginal={() => selectTab("review", 0)}
            onOpenApproval={() => selectTab("approval")}>{children}</WorkingVersionReview>
        ) : (
          <section className={`${panel} flex flex-wrap items-center gap-3`}>
            <p className="text-sm">{String(revisionNo).padStart(3, "0")}판이 저장됐습니다.</p>
            <button type="button" className={actionButton} onClick={() => selectTab("review", 0)}>000판 검토 화면 보기</button>
            <button type="button" className={actionButton} onClick={() => selectTab("versions", revisionNo)}>
              {String(revisionNo).padStart(3, "0")}판 본문·근거 보기
            </button>
            <button type="button" className={actionButton} onClick={() => selectTab("approval")}>결재 보기</button>
          </section>
        )
      ) : null}
      {analysisEnabled && (tab === "analysis" || (tab === "review" && revisionNo === 0 && state.data?.candidate)) ? (
        <>
          <p className="mb-3 text-xs text-(--wn-muted)">샘플 분석</p>
          {run.isPending ? <p role="status" className="mb-3 text-sm">분석을 실행하고 있습니다.</p> : null}
          {run.isError ? <p role="alert" className="mb-3 text-sm text-(--wn-danger)">{failure ?? "분석 기록을 저장하지 못했습니다."}</p> : null}
          {tab === "review" && save.isError
            ? <p role="alert" className="mb-3 text-sm text-(--wn-danger)">{saveFailure ?? "새 버전을 저장하지 못했습니다."}</p> : null}
          {run.isSuccess && tab === "analysis" && run.variables.mode === "retry"
            ? <p role="status" className="mb-3 text-sm text-(--wn-ok)">저장된 입력으로 재시도했습니다.</p> : null}
          {state.isPending ? <p role="status" className={panel}>분석 기록을 불러오고 있습니다.</p> : null}
          {state.isError ? <div role="alert" className={panel}>
            <p>분석 기록을 불러오지 못했습니다.</p>
            <button type="button" className="mt-2 text-sm underline" onClick={() => { void state.refetch(); }}>다시 불러오기</button>
          </div> : null}
          {state.data && tab === "analysis"
            ? <AnalysisHistory data={state.data} evidence={evidence} pending={run.isPending} onRun={start} /> : null}
          {state.data && tab === "review"
            ? <CandidateReview originalBody={originalBody} originalCount={state.data.original.logs.length}
                evidenceCount={evidence.length} candidate={state.data.candidate} savedVersion={state.data.saved_revision_no}
                pending={save.isPending} onSave={attemptId => save.mutate(attemptId)}
                onOpenVersion={revision => selectTab("versions", revision)} renderDocument={renderDocument} /> : null}
        </>
      ) : null}
    </>
  );
}

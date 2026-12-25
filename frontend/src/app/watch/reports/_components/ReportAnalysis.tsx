"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import axios from "axios";
import { useSearchParams } from "next/navigation";
import { useId, useRef, useState, type ReactNode } from "react";

import { readReport, useWatchReadAccess, writeReport } from "../../_components/readAccess";
import { AnalysisAttempts, type AnalysisAttempt } from "./AnalysisAttempts";
import { ReportApproval } from "./ReportApproval";
import type { ReportDocumentData } from "./ReportDocument";

type AnalysisLog = {
  id: string;
  name: string;
  summary: string;
  occurred_at: string | null;
};
type Citation = Pick<ReportEvidence, "ref_label" | "source_id" | "masked_excerpt">;
type AnalysisState = {
  original: { logs: AnalysisLog[] };
  evidence?: Citation[];
  attempts: AnalysisAttempt[];
};
type ReportTab = "report" | "analysis" | "review" | "approval" | "versions";
type Editing = {
  report_kind: "daily" | "incident";
  revision_no: number;
  next_revision_no: number;
  editable: boolean;
  correction: { id: string; reason: string } | null;
};
export type Workflow = { actor: "author" | "first" | "second"; analysis: boolean; editing: Editing | null };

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
  deleted: false;
  can_delete: boolean;
  rejection_reason?: string | null;
  created_at: string;
  evidence: ReportEvidence[];
};
type HistoryEntry = SavedVersion | {
  deleted: true; can_delete: false; revision_no: number; created_at: string; deleted_at: string;
};
const versionLabel = (number: number) => String(number).padStart(3, "0") + "판";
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
const panel = "wn-card-surface border border-(--wn-line) bg-white p-4 sm:p-5";
const actionButton = "rounded-md border border-(--wn-line) px-3 py-2 text-sm font-medium text-(--wn-navy) hover:bg-(--wn-cream) disabled:opacity-50";
const kst = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
});

type SavedAnalysis = {
  attempts: {
    attempt_no: number; status: "running" | "failed" | "succeeded";
    started_at: string; source_count: number; error_code: string | null;
    citation_errors: AnalysisAttempt["citation_errors"];
  }[];
  original: AnalysisState["original"];
  evidence: Citation[];
};

async function loadAnalysis(base: string, signal: AbortSignal): Promise<AnalysisState> {
  const path = `${base}/analysis`;
  const history = await readReport<SavedAnalysis>(path, { signal });
  return {
    original: history.original,
    evidence: history.evidence,
    attempts: history.attempts.map(item => ({
      id: String(item.attempt_no), mode: item.attempt_no === 1 ? "original" : "retry",
      attempted_at: item.started_at, input_no: 1, log_count: item.source_count, status: item.status,
      error_code: item.error_code, citation_errors: item.citation_errors,
    })),
  };
}

function AnalysisHistory({ data, evidence }: { data: AnalysisState; evidence: Citation[] }) {
  return (
    <div className="space-y-4">
      <section className={panel}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="font-semibold">분석 시도</h2>
        </div>
        <AnalysisAttempts attempts={data.attempts} />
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
                {data.original.logs.length === 0 ? (
                  <tr><td colSpan={2} className="py-3 text-(--wn-muted)">
                    입력된 개별 로그가 없습니다. {evidence.length > 0 ? "보고서에 사용한 근거는 ‘000판 인용 근거’에서 확인하세요." : null}
                  </td></tr>
                ) : null}
                {data.original.logs.map(log => (
                  <tr key={log.id}>
                    <td className="py-2 pr-2 align-top tabular-nums">
                      {log.occurred_at && Number.isFinite(Date.parse(log.occurred_at))
                        ? <time dateTime={log.occurred_at}>{kst.format(new Date(log.occurred_at))}</time> : "—"}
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

function VersionHistory({ reportNo, versions, selected, onSelect, editableRevision, onEdit, onDelete, deleting, renderDocument, renderEvidence }: {
  reportNo: string; versions: HistoryEntry[]; selected: string | null;
  onDelete?: (revision: number) => void; deleting: boolean;
  onSelect: (revision: number) => void; editableRevision: number | null; onEdit: () => void;
  renderDocument: RenderDocument;
  renderEvidence: (item: ReportEvidence) => ReactNode;
}) {
  const [confirming, setConfirming] = useState<number | null>(null);
  const available = versions.filter((item): item is SavedVersion => !item.deleted);
  const active = available.find(version => String(version.revision_no).padStart(3, "0") === selected) ?? available[0];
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
          {versions.map(version => version.deleted ? (
            <li key={version.revision_no} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2 text-sm text-(--wn-muted)">
              <span className="px-3 py-1.5 line-through">{versionLabel(version.revision_no)}</span>
              <span className="font-medium">삭제됨</span>
              <time dateTime={version.deleted_at}>{kst.format(new Date(version.deleted_at))} KST 삭제</time>
            </li>
          ) : (
            <li key={version.revision_no} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2 text-sm">
              <button type="button" className={`${actionButton} aria-pressed:bg-(--wn-cream)`} aria-pressed={active.revision_no === version.revision_no}
                disabled={deleting} onClick={() => { setConfirming(null); onSelect(version.revision_no); }}>
                {String(version.revision_no).padStart(3, "0")}판
              </button>
              <span>{status[version.status] ?? version.status}</span>
              <span>인용 근거 {version.evidence.length}건</span>
              <time className="text-(--wn-muted)" dateTime={version.created_at}>{kst.format(new Date(version.created_at))} KST</time>
              {onDelete && version.can_delete ? (
                <button type="button" className="ml-auto px-2 py-1 font-medium text-(--wn-danger) underline-offset-4 hover:underline"
                  disabled={deleting} aria-label={`${versionLabel(version.revision_no)} 삭제`}
                  aria-expanded={confirming === version.revision_no}
                  onClick={() => { onSelect(version.revision_no); setConfirming(version.revision_no); }}>삭제</button>
              ) : null}
              {onDelete && version.can_delete && confirming === version.revision_no ? (
                <div role="group" aria-label="버전 삭제 확인" className="my-1 w-full rounded-md bg-(--wn-cream) p-3">
                  <p className="font-semibold">{versionLabel(version.revision_no)}을 삭제하시겠습니까?</p>
                  <p className="mt-1 text-(--wn-muted)">이력에는 ‘삭제됨’으로 남습니다. 이 판은 다시 열거나 상신할 수 없습니다.</p>
                  <div className="mt-2 flex justify-end gap-2">
                    <button type="button" className={actionButton} disabled={deleting} onClick={() => setConfirming(null)}>취소</button>
                    <button type="button" className={`${actionButton} text-(--wn-danger)`} disabled={deleting}
                      onClick={() => onDelete(version.revision_no)}>{deleting ? "삭제 중…" : "삭제 확인"}</button>
                  </div>
                </div>
              ) : null}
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
      {!onSave ? <p className="text-sm text-(--wn-muted)">최초 분석본인 000판은 그대로 보존됩니다.</p> : null}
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
          {pending ? "저장 중…" : "새 버전 저장"}
        </button>
      </div>
      {error ? <p role="alert" className="text-sm text-(--wn-danger)">{error}</p> : null}
    </form>
    {children}
  </div>;
}

function WorkingVersionReview({ revisionNo, nextNumber, originalBody, pending, error, onSave, onOpenOriginal,
  correction, daily, evidencePath, evidence, children }: {
  daily: boolean;
  nextNumber: number;
  correction: Editing["correction"];
  revisionNo: number;
  originalBody: string;
  pending: boolean;
  error?: string;
  onSave: (action: WorkingVersionSave) => void;
  onOpenOriginal: () => void;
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
    queryFn: ({ signal }) => readReport(`${evidencePath}/evidence-options`, { signal, params: { revision_no: revisionNo } }),
    retry: false,
  });
  const activeAdditions = added.filter(item => body.includes(`[${item.ref_label}]`));
  const registered = new Map(evidence.filter(item =>
    (item.source_type === "event" || item.source_type === "security_event") &&
    (item.source_system === "local_demo" || item.source_system === "wn_log"))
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
        </div>
      </div>
      {correction ? <div className="space-y-1 text-sm">
        <p className="whitespace-pre-wrap wrap-anywhere text-(--wn-danger)"><strong>반려 사유</strong> · {correction.reason}</p>
        <p>{label}은 그대로 보존됩니다. {nextNumber > 999 ? "저장 가능한 판 번호를 모두 사용했습니다." :
          `수정한 내용은 ${versionLabel(nextNumber)}으로 저장한 뒤 1차부터 다시 상신해 주세요.`}</p>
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
        <button type="button" className={actionButton} disabled={pending || !body.trim() || nextNumber > 999
          || Boolean(correction && body.trim() === expectedBody.trim())}
          onClick={() => save("new")}>새 버전 저장</button>
      </div>
      {evidencePath ? <section id={pickerId} hidden={!pickerOpen} className="border-t border-(--wn-line) pt-3"
        aria-label={daily ? "기준일 로그에서 근거 선택" : "사건 로그에서 근거 선택"}>
        <h3 className="text-sm font-semibold">{daily ? "기준일 로그" : "이 사건의 로그"}</h3>
        {pickerOpen && options.isPending ? <p role="status" className="mt-2 text-sm">로그를 불러오고 있습니다.</p> : null}
        {options.isError ? <div className="mt-2 flex items-center gap-2 text-sm" role="alert">
          <span>{axios.isAxiosError(options.error) && options.error.response?.headers["x-watch-error"] === "SOURCE_NOT_CONFIGURED"
            ? "로그 조회 연동 전에는 근거를 추가할 수 없습니다." : "로그를 불러오지 못했습니다."}</span>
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


type Command =
  | { kind: "confirm"; confirmed: true; body?: string }
  | ({ kind: "save_working_version" } & WorkingVersionSave)
  | { kind: "delete_version"; revision_no: number };

export function ReportAnalysis({ workflow, reportNo, revisionNo, originalBody, evidence,
  renderDocument, renderEvidence, renderSavedReport, children }: {
  workflow?: Workflow | null;
  reportNo: string;
  revisionNo: number;
  originalBody: string;
  evidence: ReportEvidence[];
  renderDocument: RenderDocument;
  renderEvidence: (item: ReportEvidence) => ReactNode;
  renderSavedReport: (version: SavedVersion) => ReactNode;
  children: ReactNode;
}) {
  const { scope } = useWatchReadAccess();
  const search = useSearchParams();
  const client = useQueryClient();
  const editing = workflow?.editing;
  const availableTabs = TABS.filter(item => {
    if (item.id === "analysis") return workflow?.analysis;
    if (item.id === "review") return editing && (editing.editable || revisionNo === 0);
    return true;
  });
  const tab = availableTabs.find(item => item.id === search.get("view"))?.id ?? "report";
  const reviewOriginal = tab === "review" && revisionNo > 0 && search.get("revision") === "000";
  const base = "/reports/" + encodeURIComponent(reportNo);
  const state = useQuery({
    queryKey: ["watch", "report-analysis", reportNo, scope],
    enabled: Boolean(workflow?.analysis) && tab === "analysis",
    queryFn: ({ signal }) => loadAnalysis(base, signal),
    retry: false,
    gcTime: 0,
  });
  const versionsKey = ["watch", "report-versions", reportNo, scope];
  const versions = useQuery<{ versions: HistoryEntry[] }>({
    queryKey: versionsKey,
    enabled: Boolean(workflow) && (tab === "versions" || reviewOriginal),
    queryFn: ({ signal }) => readReport(`${base}/versions`, { signal }),
    retry: false,
    gcTime: 0,
  });
  const originalVersion = versions.data?.versions.find((v): v is SavedVersion => !v.deleted && v.revision_no === 0);
  const editableRevision = editing?.editable && editing.revision_no === revisionNo ? revisionNo : null;
  function selectTab(next: ReportTab, revision?: number) {
    const url = new URL(window.location.href);
    if (next === "report") url.searchParams.delete("view");
    else url.searchParams.set("view", next);
    if (revision === undefined) url.searchParams.delete("revision");
    else url.searchParams.set("revision", String(revision).padStart(3, "0"));
    url.hash = "";
    window.history.pushState(null, "", url);
  }
  const change = useMutation({
    mutationFn: (command: Command) => writeReport<Editing>(`${base}/approval`, command),
    retry: false,
    onSuccess: async data => {
      await Promise.all([versionsKey, ["watch", "report-approval", reportNo, scope], ["watch", "report-detail", scope, reportNo], ["watch", "report-menu"],
        ["watch", "home3", "reports"], ["watch", "report-evidence-options", base]]
        .map(key => client.invalidateQueries({ queryKey: key })));
      selectTab("versions", data.revision_no);
    },
  });
  if (!workflow) return children;
  const detail = axios.isAxiosError(change.error) ? change.error.response?.data?.detail : null;
  const error = change.isError ? (typeof detail === "string" ? detail : "저장하지 못했습니다. 최신 판과 근거 번호를 확인해 주세요.") : undefined;

  return (
    <>
      <nav aria-label="보고서 상세 메뉴" className="mb-4 flex flex-wrap gap-1 border-b border-(--wn-line)">
        {availableTabs.map(item => (
          <button key={item.id} type="button" aria-pressed={tab === item.id} disabled={change.isPending}
            onClick={() => { change.reset(); selectTab(item.id); }}
            className={`border-b-2 px-3 py-2 text-sm ${tab === item.id ? "border-(--wn-navy) font-semibold text-(--wn-navy)" : "border-transparent text-(--wn-muted)"}`}>
            {item.label}
          </button>
        ))}
      </nav>
      {tab === "report" ? children : null}
      {tab === "approval" && (
        <ReportApproval reportNo={reportNo} onOpenVersion={revision => selectTab("versions", revision)}
          onOpenInitialReview={() => selectTab("review")} />
      )}
      {tab === "versions" && <>
        {change.isSuccess && <p role="status" className="mb-3 text-sm text-(--wn-ok)">
          {change.variables.kind === "delete_version"
            ? `${versionLabel(change.variables.revision_no)}을 삭제했습니다.`
            : `${versionLabel(change.data.revision_no)}을 저장했습니다.`}
        </p>}
        {error && <p role="alert" className="mb-3 text-sm text-(--wn-danger)">{error}</p>}
        {versions.isPending ? <p role="status" className={panel}>버전 이력을 불러오고 있습니다.</p>
          : versions.isError ? <div role="alert" className={panel}>
            버전 이력을 불러오지 못했습니다.
            <button type="button" className="ml-2 underline" onClick={() => void versions.refetch()}>다시 불러오기</button>
          </div>
          : <VersionHistory reportNo={reportNo} versions={versions.data.versions}
              onDelete={editing ? revision_no => change.mutate({ kind: "delete_version", revision_no }) : undefined}
              deleting={change.isPending} selected={search.get("revision")}
              onSelect={revision => { change.reset(); selectTab("versions", revision); }}
              editableRevision={editableRevision} onEdit={() => { change.reset(); selectTab("review"); }}
              renderDocument={renderDocument} renderEvidence={renderEvidence} />}
      </>}
      {tab === "review" && editing && (
        revisionNo === 0 ? <InitialReview originalBody={originalBody} pending={change.isPending} error={error}
          onSave={body => change.mutate({ kind: "confirm", confirmed: true, body })}>{children}</InitialReview>
        : reviewOriginal ? (
          originalVersion && !versions.isError ? <InitialReview originalBody={originalVersion.body_markdown}>
            {renderSavedReport(originalVersion)}
          </InitialReview> : <section className={panel} role={versions.isPending ? "status" : "alert"}>
            {versions.isPending ? "000판을 불러오고 있습니다." : "000판을 불러오지 못했습니다."}
          </section>
        ) : editableRevision !== null ? (
          <WorkingVersionReview key={editableRevision} revisionNo={editableRevision} originalBody={originalBody}
            nextNumber={editing.next_revision_no} correction={editing.correction}
            daily={editing.report_kind === "daily"} evidencePath={base} evidence={evidence}
            pending={change.isPending} error={error} onOpenOriginal={() => selectTab("review", 0)}
            onSave={action => change.mutate({ kind: "save_working_version", ...action })}>{children}</WorkingVersionReview>
        ) : <p role="alert" className={panel}>최신 판을 다시 열어 주세요.</p>
      )}
      {tab === "analysis" && (
        state.isPending ? <p role="status" className={panel}>분석 기록을 불러오고 있습니다.</p>
        : state.isError ? <p role="alert" className={panel}>분석 기록을 불러오지 못했습니다.</p>
        : <AnalysisHistory data={state.data} evidence={state.data.evidence ?? evidence} />
      )}
    </>
  );
}

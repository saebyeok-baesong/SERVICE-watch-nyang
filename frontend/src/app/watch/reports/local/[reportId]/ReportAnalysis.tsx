"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import axios from "axios";
import { useSearchParams } from "next/navigation";
import type { ReactNode } from "react";

import { readWatch } from "../../../_components/readAccess";
import { LocalApproval } from "./LocalApproval";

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
  retrieved_at: string;
  source_status: "available" | "not_found" | "unavailable" | "not_supported";
  detail: Record<string, string | number | null> | null;
};
type SavedVersion = {
  revision_no: number;
  status: string;
  created_at: string;
  body_markdown: string;
  appendix_markdown: string | null;
  evidence: ReportEvidence[];
};
type RenderDocument = (body: string, refs: Set<string>) => ReactNode;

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

function VersionHistory({ reportNo, versions, selected, onSelect, renderDocument, renderEvidence }: {
  reportNo: string; versions: SavedVersion[]; selected: string | null;
  onSelect: (revision: number) => void; renderDocument: RenderDocument;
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
          <h2 className="font-semibold">{reportNo}-{String(active.revision_no).padStart(3, "0")}</h2>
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

export function ReportAnalysis({ enabled, analysisEnabled, reportNo, originalBody, evidence, renderDocument, renderEvidence, children }: {
  enabled: boolean; analysisEnabled: boolean; reportNo: string; originalBody: string; evidence: ReportEvidence[];
  renderDocument: RenderDocument; renderEvidence: (item: ReportEvidence) => ReactNode; children: ReactNode;
}) {
  const search = useSearchParams();
  const view = search.get("view");
  const availableTabs = TABS.filter(item => analysisEnabled || (item.id !== "analysis" && item.id !== "review"));
  const tab = availableTabs.find(item => item.id === view)?.id ?? "report";
  const base = `/reports/${encodeURIComponent(reportNo)}`;
  const client = useQueryClient();
  const queryKey = ["watch", "report-analysis", reportNo];
  const state = useQuery<AnalysisState>({
    queryKey,
    enabled: enabled && (tab === "analysis" || tab === "review"),
    queryFn: ({ signal }) => readWatch<AnalysisState>(`${base}/analysis`, { signal }),
    retry: false,
  });
  const versionsKey = ["watch", "report-versions", reportNo];
  const versions = useQuery<{ versions: SavedVersion[] }>({
    queryKey: versionsKey,
    enabled: enabled && tab === "versions",
    queryFn: ({ signal }) => readWatch(`${base}/versions`, { signal }),
    retry: false,
  });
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
    mutationFn: async (action: AnalysisAction) => (await axios.post<AnalysisState>(`/api/watch-demo${base}/analysis`, action)).data,
    onSuccess: (data, action) => {
      client.setQueryData(queryKey, data);
      if (action.mode === "latest") selectTab("review");
    },
  });
  const save = useMutation({
    mutationFn: async (attempt_id: string) => (
      await axios.post<{ revision_no: number }>(`/api/watch-demo${base}/versions`, { attempt_id })
    ).data,
    onSuccess: ({ revision_no }) => {
      client.setQueryData<AnalysisState>(queryKey, data => data && { ...data, saved_revision_no: revision_no });
      void client.invalidateQueries({ queryKey: versionsKey });
      selectTab("versions", revision_no);
    },
    onError: () => { void client.invalidateQueries({ queryKey }); },
  });
  function start(mode: AnalysisAction["mode"]) {
    if (run.isError && run.variables?.mode === mode) run.mutate(run.variables);
    else run.mutate({ mode, request_id: crypto.randomUUID() });
  }
  if (!enabled) return children;

  const failure = axios.isAxiosError<{ detail?: string }>(run.error) ? run.error.response?.data?.detail : null;
  const saveFailure = axios.isAxiosError<{ detail?: string }>(save.error) ? save.error.response?.data?.detail : null;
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
      {tab === "approval" ? <LocalApproval reportNo={reportNo} onOpenVersion={revision => selectTab("versions", revision)} /> : null}
      {tab === "versions" ? (
        <>
          {save.isSuccess ? <p role="status" className="mb-3 text-sm text-(--wn-ok)">001판을 저장했습니다.</p> : null}
          {versions.isPending ? <p role="status" className={panel}>버전 이력을 불러오고 있습니다.</p> : null}
          {versions.isError ? <div role="alert" className={panel}>
            <p>버전 이력을 불러오지 못했습니다.</p>
            <button type="button" className="mt-2 text-sm underline" onClick={() => { void versions.refetch(); }}>다시 불러오기</button>
          </div> : null}
          {versions.data ? <VersionHistory reportNo={reportNo} versions={versions.data.versions}
            selected={search.get("revision")} onSelect={revision => selectTab("versions", revision)}
            renderDocument={renderDocument} renderEvidence={renderEvidence} /> : null}
        </>
      ) : null}
      {tab === "review" || tab === "analysis" ? (
        <>
          <p className="mb-3 text-xs text-(--wn-muted)">로컬 샘플 분석</p>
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

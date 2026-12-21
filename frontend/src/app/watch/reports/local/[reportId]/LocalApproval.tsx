"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import axios from "axios";
import { useState } from "react";

import { readWatch } from "../../../_components/readAccess";

type Actor = "author" | "first" | "second";
type Step = {
  step_no: 1 | 2;
  approver: Actor | null;
  decision: "pending" | "approved" | "rejected";
  action: "next" | "final" | "reject" | null;
  reason_text: string | null;
  decided_at: string | null;
};
type Approval = {
  id: string;
  revision_no: 1 | 2;
  status: "pending" | "rejected" | "approved";
  previous_request_id: string | null;
  requested_at: string;
  steps: Step[];
};
type ApprovalState = {
  report_kind: "daily" | "incident";
  latest_revision: {
    revision_no: 1 | 2;
    status: "completed" | "approval_pending" | "rejected" | "approved";
    body_markdown: string;
  } | null;
  actors: Record<Actor, string>;
  requests: Approval[];
};
type Action =
  | { kind: "confirm"; actor: Actor; confirmed: true }
  | { kind: "submit"; actor: Actor; revision_no: 1 | 2; approver: "first"; previous_request_id: string | null }
  | { kind: "decision"; actor: Actor; request_id: string; step_no: 1 | 2;
      action: "forward" | "reject" | "approve"; next_approver?: "second"; reason?: string }
  | { kind: "edit"; actor: Actor; previous_request_id: string; body: string };

const panel = "wn-card-surface border border-(--wn-line) bg-white p-4 sm:p-5";
const button = "rounded-md border border-(--wn-line) px-3 py-2 text-sm font-medium text-(--wn-navy) hover:bg-(--wn-cream) disabled:opacity-50";
const field = "w-full rounded-md border border-(--wn-line) bg-white px-3 py-2 text-sm";
const kst = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
});

const versionLabel = (revision: number) => String(revision).padStart(3, "0") + "판";
const pendingStep = (request: Approval) => request.steps.find(step => step.decision === "pending");
function approvalStatus(request: Approval) {
  if (request.status === "approved") return "결재 완료";
  if (request.status === "rejected") return `${request.steps.find(step => step.decision === "rejected")?.step_no ?? ""}차 반려`;
  const step = pendingStep(request);
  return `${request.previous_request_id ? "재상신 · " : ""}${step?.step_no ?? 1}차 결재 대기`;
}

function ApprovalHistory({ data, onOpenVersion }: { data: ApprovalState; onOpenVersion: (revision: number) => void }) {
  return (
    <section className={panel}>
      <h2 className="mb-3 font-semibold">결재 이력</h2>
      {data.requests.length === 0 ? <p className="text-sm text-(--wn-muted)">상신한 보고서가 없습니다.</p> : null}
      <div className="divide-y divide-(--wn-line)">
        {data.requests.map(request => {
          const previous = data.requests.find(item => item.id === request.previous_request_id);
          return (
            <section key={request.id} aria-label={`${versionLabel(request.revision_no)} 결재 이력`} className="py-3">
              <div className="flex flex-wrap items-center gap-3 text-sm">
                <button type="button" className="font-semibold text-(--wn-navy) underline underline-offset-4"
                  onClick={() => onOpenVersion(request.revision_no)}>{versionLabel(request.revision_no)} 본문·근거</button>
                <span className={request.status === "rejected" ? "text-(--wn-danger)" : ""}>{approvalStatus(request)}</span>
                {previous ? <span className="text-(--wn-muted)">{versionLabel(previous.revision_no)} 반려 후 재상신</span> : null}
                <time className="text-(--wn-muted)" dateTime={request.requested_at}>
                  {kst.format(new Date(request.requested_at))} KST 상신
                </time>
              </div>
              <ol className="mt-2 space-y-1.5 text-sm">
                {request.steps.map(step => (
                  <li key={step.step_no}>
                    <span className="font-medium">{step.approver ? data.actors[step.approver] : `${step.step_no}차 결재자`}</span>
                    {" · "}{step.action === "next" ? "2차로 올림" : step.action === "final"
                      ? (step.step_no === 1 ? "전결 승인" : "최종 승인") : step.decision === "rejected" ? "반려" : "대기"}
                    {step.decided_at ? <time className="ml-2 text-xs text-(--wn-muted)" dateTime={step.decided_at}>
                      {kst.format(new Date(step.decided_at))} KST
                    </time> : null}
                    {step.reason_text ? <p className="mt-1 whitespace-pre-wrap break-words">
                      <span className="font-medium">{step.decision === "rejected" ? "반려 사유" : "승인 의견"}</span> · {step.reason_text}
                    </p> : null}
                  </li>
                ))}
              </ol>
            </section>
          );
        })}
      </div>
    </section>
  );
}

export function LocalApproval({ reportNo, onOpenVersion }: { reportNo: string; onOpenVersion: (revision: number) => void }) {
  const [actor, setActor] = useState<Actor>("author");
  const [reason, setReason] = useState("");
  const [draft, setDraft] = useState<string | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const client = useQueryClient();
  const key = ["watch", "report-approval", reportNo];
  const endpoint = `/reports/${encodeURIComponent(reportNo)}/approval`;
  const state = useQuery({
    queryKey: key, queryFn: ({ signal }) => readWatch<ApprovalState>(endpoint, { signal }), retry: false,
  });
  const change = useMutation({
    mutationFn: async (action: Action) => (await axios.post<ApprovalState>(`/api/watch-demo${endpoint}`, action)).data,
    onSuccess: (data, action) => {
      client.setQueryData(key, data);
      void client.invalidateQueries({ queryKey: ["watch", "report-versions", reportNo] });
      void client.invalidateQueries({ queryKey: ["watch", "local-report"] });
      void client.invalidateQueries({ queryKey: ["watch", "home3", "reports"] });
      if (action.kind === "confirm") setConfirmed(false);
      if (action.kind === "decision") setReason("");
      if (action.kind === "edit") setDraft(null);
    },
    onError: () => { void client.invalidateQueries({ queryKey: key }); },
  });
  if (state.isPending) return <p role="status" className={panel}>결재 이력을 불러오고 있습니다.</p>;
  if (!state.data || state.isError) return (
    <section role="alert" className={panel}>
      <p>결재 이력을 불러오지 못했습니다.</p>
      <button type="button" className={button} onClick={() => { void state.refetch(); }}>다시 불러오기</button>
    </section>
  );

  const data = state.data;
  const daily = data.report_kind === "daily";
  const latest = data.latest_revision;
  const request = data.requests.find(item => item.revision_no === latest?.revision_no);
  const previous = data.requests.find(item => item.revision_no === 1 && item.status === "rejected");
  const current = request ? pendingStep(request) : undefined;
  const disabled = change.isPending;
  const failure = axios.isAxiosError<{ detail?: string }>(change.error) ? change.error.response?.data?.detail : null;

  function decide(action: "forward" | "approve" | "reject") {
    if (!request || !current) return;
    change.mutate({ kind: "decision", actor, request_id: request.id, step_no: current.step_no, action,
      ...(action === "forward" ? { next_approver: "second" } : { reason }) });
  }

  return (
    <div className="space-y-4">
      <section className={panel}>
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="font-semibold">{latest ? `${versionLabel(latest.revision_no)} 결재` : "결재"}</h2>
          {latest ? <p role="status" className="text-sm font-medium">{request ? approvalStatus(request) : "작성 완료 · 상신 전"}</p> : null}
        </div>
        <div className="my-3 flex flex-wrap items-center gap-2" role="group" aria-label="로컬 결재 역할">
          <span className="mr-1 text-xs text-(--wn-muted)">로컬 역할 미리보기</span>
          {(daily ? (["author", "first"] as const) : Object.keys(data.actors) as Actor[]).map(item => (
            <button key={item} type="button" className={`${button} aria-pressed:bg-(--wn-cream)`}
              aria-pressed={actor === item} disabled={disabled} onClick={() => { setActor(item); setReason(""); change.reset(); }}>
              {data.actors[item]}
            </button>
          ))}
        </div>
        {!latest && daily ? (
          <div className="space-y-3">
            <button type="button" className={button} onClick={() => onOpenVersion(0)}>000판 본문·근거 보기</button>
            {actor === "author" ? (
              <div className="flex flex-wrap items-center gap-3">
                <label className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={confirmed} disabled={disabled}
                    onChange={event => setConfirmed(event.target.checked)} />
                  000판의 본문과 근거를 확인했습니다
                </label>
                <button type="button" className={button} disabled={disabled || !confirmed}
                  onClick={() => change.mutate({ kind: "confirm", actor, confirmed: true })}>001판 저장</button>
              </div>
            ) : <p className="text-sm text-(--wn-muted)">작성 담당자가 001판을 저장한 뒤 상신할 수 있습니다.</p>}
          </div>
        ) : null}
        {!latest && !daily ? <p className="text-sm text-(--wn-muted)">문서 검토에서 001판을 저장한 뒤 상신할 수 있습니다.</p> : null}
        {latest?.status === "completed" && !request && actor === "author" ? (
          <div className="flex flex-wrap items-end gap-2">
            <label className="text-sm">1차 결재자
              <select aria-label="1차 결재자 선택" className={`mt-1 ${field}`} defaultValue="first" disabled={disabled}>
                <option value="first">{data.actors.first}</option>
              </select>
            </label>
            <button type="button" className={button} disabled={disabled}
              onClick={() => change.mutate({ kind: "submit", actor, revision_no: latest.revision_no,
                approver: "first", previous_request_id: latest.revision_no === 2 ? previous?.id ?? null : null })}>
              {latest.revision_no === 2 ? "1차로 재상신" : "1차로 상신"}
            </button>
          </div>
        ) : null}
        {current && current.approver !== actor ? <p className="text-sm text-(--wn-muted)">
          {current.approver ? `${data.actors[current.approver]}의 처리 차례입니다.` : "결재자 배정이 필요합니다."}
        </p> : null}
        {current && current.approver === actor ? (
          <div className="max-w-2xl space-y-3">
            {current.step_no === 1 && !daily ? (
              <div className="flex flex-wrap items-end gap-2">
                <label className="text-sm">다음 결재자
                  <select aria-label="2차 결재자 선택" className={`mt-1 ${field}`} defaultValue="second" disabled={disabled}>
                    <option value="second">{data.actors.second}</option>
                  </select>
                </label>
                <button type="button" className={button} disabled={disabled} onClick={() => decide("forward")}>2차로 올리기</button>
              </div>
            ) : null}
            <label className="block text-sm">
              {daily ? "승인 의견 (선택)" : "반려 사유 또는 승인 의견"}
              <textarea className={`mt-1 ${field}`} value={reason} onChange={event => setReason(event.target.value)}
                maxLength={1000} rows={2} placeholder={daily ? undefined : "반려할 때는 사유를 입력해 주세요."} />
            </label>
            <div className="flex flex-wrap gap-2">
              {daily ? <button type="button" className={button} disabled={disabled} onClick={() => decide("approve")}>전결 승인</button> : <>
                <button type="button" className={button} disabled={disabled || !reason.trim()} onClick={() => decide("reject")}>반려</button>
                {current.step_no === 2 ? <button type="button" className={button} disabled={disabled} onClick={() => decide("approve")}>최종 승인</button> : null}
              </>}
            </div>
          </div>
        ) : null}
        {latest?.revision_no === 1 && latest.status === "rejected" && previous && actor === "author" ? (
          draft === null ? <button type="button" className={button} onClick={() => setDraft(latest.body_markdown)}>반려본 수정</button> : (
            <form className="space-y-2" onSubmit={event => {
              event.preventDefault();
              change.mutate({ kind: "edit", actor, previous_request_id: previous.id, body: draft });
            }}>
              <label className="block text-sm">보고서 본문 수정
                <textarea className={`mt-1 font-mono ${field}`} value={draft} rows={14} maxLength={20000}
                  onChange={event => setDraft(event.target.value)} />
              </label>
              <div className="flex gap-2">
                <button type="submit" className={button} disabled={disabled || !draft.trim() || draft.trim() === latest.body_markdown.trim()}>
                  새 버전 저장
                </button>
                <button type="button" className={button} disabled={disabled} onClick={() => setDraft(null)}>편집 취소</button>
              </div>
            </form>
          )
        ) : null}
        {disabled ? <p role="status" className="mt-3 text-sm">결재 내용을 저장 중입니다.</p> : null}
        {change.isError ? <p role="alert" className="mt-3 text-sm text-(--wn-danger)">{typeof failure === "string" ? failure : "결재 내용을 저장하지 못했습니다."}</p> : null}
      </section>
      <ApprovalHistory data={data} onOpenVersion={onOpenVersion} />
    </div>
  );
}

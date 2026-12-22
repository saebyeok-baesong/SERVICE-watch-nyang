"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import axios from "axios";
import { useState } from "react";

import { readWatch, useWatchReadAccess, writeWatch } from "../../../_components/readAccess";

export type Actor = "author" | "first" | "second";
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
  revision_no: number;
  status: "pending" | "rejected" | "approved";
  previous_request_id: string | null;
  requested_at: string;
  steps: Step[];
};
export type ApprovalState = {
  actor?: Actor;
  candidates?: { id: number; name: string }[];
  report_kind: "daily" | "incident";
  latest_revision: {
    revision_no: number;
    status: "completed" | "approval_pending" | "rejected" | "approved";
    body_markdown?: string;
  } | null;
  actors: Record<Actor, string>;
  requests: Approval[];
  first_stage_review: { can_finalize: boolean; second_approvers: "second"[] } | null;
  second_stage_review: boolean;
  second_stage_rejectable: boolean;
  correction_request_id: string | null;
  working_version_editable: boolean;
  working_evidence_addable: boolean;
};
type Action =
  | { kind: "confirm"; actor: Actor; confirmed: true }
  | { kind: "submit"; actor: Actor; revision_no: number; approver: "first"; approver_id?: number; previous_request_id: string | null }
  | { kind: "decision"; actor: Actor; request_id: string; step_no: 1 | 2;
      action: "forward" | "reject" | "approve"; next_approver?: "second"; next_approver_id?: number; reason?: string; reviewed: boolean };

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

function ApprovalHistory({ data, onOpenVersion }: { data: ApprovalState; onOpenVersion?: (revision: number) => void }) {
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
                {onOpenVersion ? <button type="button" className="font-semibold text-(--wn-navy) underline underline-offset-4"
                  onClick={() => onOpenVersion(request.revision_no)}>{versionLabel(request.revision_no)} 본문·근거</button>
                  : <span className="font-semibold">{versionLabel(request.revision_no)}</span>}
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

export function LocalApproval({ reportNo, actor = "author", onActorChange, onOpenVersion, onOpenInitialReview }: {
  reportNo: string;
  actor?: Actor;
  onActorChange?: (actor: Actor) => void;
  onOpenVersion?: (revision: number) => void;
  onOpenInitialReview?: () => void;
}) {
  const [reason, setReason] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [selectedFirstApprover, setSelectedFirstApprover] = useState("");
  const [selectedSecondApprover, setSelectedSecondApprover] = useState("");
  const [reviewedRequest, setReviewedRequest] = useState<string | null>(null);
  const client = useQueryClient();
  const { scope } = useWatchReadAccess();
  const key = ["watch", "report-approval", reportNo, scope];
  const endpoint = `/reports/${encodeURIComponent(reportNo)}/approval`;
  const state = useQuery({
    queryKey: key, queryFn: ({ signal }) => readWatch<ApprovalState>(endpoint, { signal }), retry: false,
  });
  const change = useMutation({
    mutationFn: (action: Action) => writeWatch<ApprovalState>(endpoint, action),
    onSuccess: (data, action) => {
      client.setQueryData(key, data);
      void client.invalidateQueries({ queryKey: ["watch", "report-versions", reportNo] });
      void client.invalidateQueries({ queryKey: ["watch", "local-report"] });
      void client.invalidateQueries({ queryKey: ["watch", "report-menu"] });
      void client.invalidateQueries({ queryKey: ["watch", "approved-reports"] });
      void client.invalidateQueries({ queryKey: ["watch", "home3", "reports"] });
      if (action.kind === "confirm") setConfirmed(false);
      if (action.kind === "decision") setReason("");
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
  const candidates = data.candidates?.map(person => ({ value: String(person.id), label: person.name }));
  const firstOptions = candidates ?? [{ value: "first", label: data.actors.first }];
  const secondOptions = candidates ?? (data.first_stage_review?.second_approvers ?? ["second"] as const)
    .map(item => ({ value: item, label: data.actors[item] }));
  function selection(options: { value: string }[], selected: string) {
    if (options.length === 1) return options[0].value;
    return options.some(item => item.value === selected) ? selected : "";
  }
  const firstApprover = selection(firstOptions, selectedFirstApprover);
  const nextApprover = selection(secondOptions, selectedSecondApprover);
  const latest = data.latest_revision;
  const request = data.requests.find(item => item.revision_no === latest?.revision_no);
  const previous = data.requests.find(item => item.status === "rejected");
  const current = request ? pendingStep(request) : undefined;
  const firstStageReview = actor === "first" && current?.approver === actor && current.step_no === 1
    ? data.first_stage_review : null;
  const secondStageReview = data.second_stage_review && actor === "second" && current?.approver === actor && current.step_no === 2;
  const reviewed = request?.id === reviewedRequest;
  const disabled = change.isPending;
  const failure = axios.isAxiosError<{ detail?: string }>(change.error) ? change.error.response?.data?.detail : null;

  function decide(action: "forward" | "approve" | "reject") {
    if (!request || !current) return;
    if (action === "forward" && !nextApprover) return;
    change.mutate({ kind: "decision", actor, request_id: request.id, step_no: current.step_no, action,
      ...(action === "forward" ? {
        next_approver: "second" as const, next_approver_id: candidates ? Number(nextApprover) : undefined,
      } : { reason }),
      reviewed });
  }

  const secondSelector = (
    <label className="text-sm">2차 결재자
      <select aria-label="2차 결재자 선택" className={`mt-1 ${field}`} value={nextApprover}
        disabled={disabled || !secondOptions.length} onChange={event => setSelectedSecondApprover(event.target.value)}>
        <option value="" disabled>{secondOptions.length ? "선택해 주세요" : "결재자 배정 필요"}</option>
        {secondOptions.map(item => <option key={item.value} value={item.value}>{item.label}</option>)}
      </select>
    </label>
  );

  return (
    <div className="space-y-4">
      <section className={panel}>
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="font-semibold">{latest ? `${versionLabel(latest.revision_no)} 결재` : "결재"}</h2>
          {latest ? <p role="status" className="text-sm font-medium">{request ? approvalStatus(request) : "작성 완료 · 상신 전"}</p> : null}
        </div>
        {onActorChange ? <div className="my-3 flex flex-wrap items-center gap-2" role="group" aria-label="결재 역할 미리보기">
          <span className="mr-1 text-xs text-(--wn-muted)">역할 미리보기</span>
          {(current?.step_no !== 2 ? (["author", "first"] as const) : Object.keys(data.actors) as Actor[]).map(item => (
            <button key={item} type="button" className={`${button} aria-pressed:bg-(--wn-cream)`}
              aria-pressed={actor === item} disabled={disabled}
              onClick={() => { onActorChange(item); setReviewedRequest(null); setSelectedSecondApprover(""); setReason(""); change.reset(); }}>
              {data.actors[item]}
            </button>
          ))}
        </div> : null}
        {!latest && daily ? (
          <div className="space-y-3">
            {actor === "author" && onOpenInitialReview ? <button type="button" className={button} onClick={onOpenInitialReview}>문서 검토</button> : null}
            {onOpenVersion ? <button type="button" className={button} onClick={() => onOpenVersion(0)}>000판 본문·근거 보기</button> : null}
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
        {!latest && !daily ? (
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <p className="text-(--wn-muted)">문서 검토에서 001판을 저장한 뒤 상신할 수 있습니다.</p>
            {onOpenInitialReview ? <button type="button" className={button} onClick={onOpenInitialReview}>000판 검토</button> : null}
          </div>
        ) : null}
        {latest?.status === "completed" && !request && actor === "author" ? (
          <div className="flex flex-wrap items-end gap-2">
            <label className="text-sm">1차 결재자
              <select aria-label="1차 결재자 선택" className={`mt-1 ${field}`} value={firstApprover}
                disabled={disabled || !firstOptions.length} onChange={event => setSelectedFirstApprover(event.target.value)}>
                <option value="" disabled>{firstOptions.length ? "선택해 주세요" : "결재자 배정 필요"}</option>
                {firstOptions.map(item => <option key={item.value} value={item.value}>{item.label}</option>)}
              </select>
            </label>
            <button type="button" className={button} disabled={disabled || !firstApprover}
              onClick={() => {
                if (firstApprover) change.mutate({ kind: "submit", actor, revision_no: latest.revision_no,
                  approver: "first", approver_id: candidates ? Number(firstApprover) : undefined, previous_request_id: previous?.id ?? null });
              }}>
              {previous ? "1차로 재상신" : "1차로 상신"}
            </button>
            {data.working_version_editable && onOpenInitialReview ? <button type="button" className={button}
              onClick={onOpenInitialReview}>상신 전 수정</button> : null}
          </div>
        ) : null}
        {current && current.approver !== actor ? <p className="text-sm text-(--wn-muted)">
          {current.approver ? `${data.actors[current.approver]}의 처리 차례입니다.` : "결재자 배정이 필요합니다."}
        </p> : null}
        {(firstStageReview || secondStageReview) && request ? (
          <div className="max-w-2xl space-y-3">
            {onOpenVersion ? <button type="button" className={button} onClick={() => onOpenVersion(request.revision_no)}>
              {versionLabel(request.revision_no)} 검토
            </button> : null}
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={reviewed} disabled={disabled}
                onChange={event => setReviewedRequest(event.target.checked ? request.id : null)} />
              상신된 본문과 인용 근거를 확인했습니다
            </label>
            <label className="block text-sm">
              {firstStageReview?.can_finalize || secondStageReview ? "반려 사유 (필수) 또는 승인 의견 (선택)" : "반려 사유 (반려 시 필수)"}
              <textarea className={`mt-1 ${field}`} rows={2} maxLength={1000} value={reason} disabled={disabled}
                onChange={event => setReason(event.target.value)} />
            </label>
            <div className="flex flex-wrap gap-2">
              {firstStageReview || data.second_stage_rejectable ? <button type="button" className={`${button} text-(--wn-danger)`}
                disabled={disabled || !reviewed || !reason.trim()} onClick={() => decide("reject")}>반려</button> : null}
              {firstStageReview?.can_finalize || secondStageReview ? <button type="button" className={button}
                disabled={disabled || !reviewed} onClick={() => decide("approve")}>
                {secondStageReview ? "최종 승인" : "전결 승인"}
              </button> : null}
            </div>
            {firstStageReview ? <div className="flex flex-wrap items-end gap-2">
              {secondSelector}
              <button type="button" className={button} disabled={disabled || !reviewed || !nextApprover}
                onClick={() => decide("forward")}>2차로 올리기</button>
            </div> : null}
          </div>
        ) : null}
        {onOpenInitialReview && data.correction_request_id && actor === "author" ? (
          <button type="button" className={button} onClick={onOpenInitialReview}>반려 사유 반영</button>
        ) : null}
        {disabled ? <p role="status" className="mt-3 text-sm">결재 내용을 저장 중입니다.</p> : null}
        {change.isError ? <p role="alert" className="mt-3 text-sm text-(--wn-danger)">{typeof failure === "string" ? failure : "결재 내용을 저장하지 못했습니다."}</p> : null}
      </section>
      <ApprovalHistory data={data} onOpenVersion={onOpenVersion} />
    </div>
  );
}

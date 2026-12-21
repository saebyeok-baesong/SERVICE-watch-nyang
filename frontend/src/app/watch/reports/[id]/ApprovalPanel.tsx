"use client";

import { useState } from "react";

import { Card } from "../../_components/Shell";
import { OWNER_ROLES, PEOPLE, REJECT_REASONS, kst, pad3, personById, type Person, type ReportKindKey } from "../../_data";

// 승인 흐름 (2026-12-14 결정)
// 담당자: 수정 → 승인 요청(승인자 선택, 보고서 종류별 목록, 본인 제외)
// 승인자: ① 승인 + 다음 승인자 선택  ② 최종 승인(발송 안 함)  ③ 최종 승인 + 수신자 골라 발송  또는 반려
// 승인은 '본문 + 수신자' 지문(report_hash)에 걸린다. 반려되면 앞 단계 승인은 무효, 판을 올려 처음부터.
export type Step = { approverId: number; decision: "pending" | "approved" | "rejected"; at?: string; reason?: string };
export type Flow = {
  stage: "draft" | "done" | "pending" | "final" | "sent" | "rejected"; // done = 작성 완료(승인 요청 전)
  requestedBy?: number;
  steps: Step[];
  recipients?: number[];
  hash?: string;
};

async function sha256(text: string): Promise<string> {
  try {
    const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
    return Array.from(new Uint8Array(buf)).map((b) => b.toString(16).padStart(2, "0")).join("");
  } catch {
    return "(이 브라우저에서는 지문을 만들 수 없음)";
  }
}

const isOwner = (p: Person) => p.roles.some((r) => OWNER_ROLES.includes(r));
// 이 보고서 종류를 승인할 수 있는 사람. 본인은 아예 목록에서 뺀다
// 이미 이 보고서에 관여한 사람(승인 요청한 담당자, 앞 단계 승인자)도 빼서 자기 보고서를 자기가 승인하는 일을 막는다
const approversFor = (kind: ReportKindKey, me: Person, exclude: number[] = []) =>
  PEOPLE.filter((p) => p.active && p.roles.includes("approver") && p.approverFor.includes(kind) && p.id !== me.id && !exclude.includes(p.id));

const btn = "rounded px-3 py-1.5 text-xs font-medium";
const select = "mt-1 block w-full rounded border border-(--wn-line) bg-white px-2 py-1.5 text-sm text-(--wn-ink)";

export function ApprovalPanel({
  kind,
  version,
  bodyForHash,
  me,
  flow,
  setFlow,
  previewSeen,
  openPreview,
  lowPending,
  onActAs,
}: {
  kind: ReportKindKey;
  version: number;
  bodyForHash: string;
  me: Person;
  flow: Flow;
  setFlow: (f: Flow) => void;
  previewSeen: boolean;
  openPreview: () => void;
  lowPending: boolean;
  onActAs: (id: number | null) => void;
}) {
  const current = flow.steps.find((s) => s.decision === "pending");
  const myTurn = flow.stage === "pending" && current?.approverId === me.id;
  const involved = [flow.requestedBy, ...flow.steps.map((st) => st.approverId)].filter((x): x is number => x !== undefined);
  const candidates = approversFor(kind, me, flow.stage === "pending" ? involved : []);
  const [target, setTarget] = useState<number | "">("");
  const [action, setAction] = useState<"next" | "final" | "send" | "reject">("send");
  const [recipients, setRecipients] = useState<number[]>([]);
  const [reason, setReason] = useState(REJECT_REASONS[0].code);
  const [other, setOther] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [error, setError] = useState("");
  const [askRequest, setAskRequest] = useState(false); // 작성 완료 직후 "지금 승인 요청할까요?"

  const now = () => new Date().toISOString();
  const request = () => {
    if (!target) return setError("승인자를 고르세요.");
    setError("");
    setFlow({ stage: "pending", requestedBy: me.id, steps: [{ approverId: Number(target), decision: "pending" }] });
    setTarget("");
  };

  const decide = async () => {
    if (!current) return;
    const done = (d: Step["decision"], extra: Partial<Step> = {}) =>
      flow.steps.map((s) => (s === current ? { ...s, decision: d, at: now(), ...extra } : s));
    if (action === "reject") {
      const label = REJECT_REASONS.find((r) => r.code === reason)?.label ?? reason;
      setFlow({ ...flow, stage: "rejected", steps: done("rejected", { reason: reason === "OTHER" ? `기타: ${other || "(내용 없음)"}` : label }) });
      return;
    }
    if (!confirmed || lowPending) return setError("미리보기 확인과 '사람 판단 필요' 항목 확인을 먼저 해 주세요.");
    if (action === "next") {
      if (!target) return setError("다음 승인자를 고르세요.");
      setFlow({ ...flow, steps: [...done("approved"), { approverId: Number(target), decision: "pending" }] });
    } else if (action === "final") {
      setFlow({ ...flow, stage: "final", steps: done("approved"), hash: await sha256(`${bodyForHash}|수신자:없음`) });
    } else {
      if (recipients.length === 0) return setError("수신자를 한 명 이상 고르세요.");
      const names = recipients.map((id) => personById(id).email).sort().join(",");
      setFlow({ ...flow, stage: "sent", steps: done("approved"), recipients, hash: await sha256(`${bodyForHash}|수신자:${names}|채널:메일·Discord`) });
    }
    setError("");
    setTarget("");
    setConfirmed(false);
  };

  return (
    <Card>
      <h2 className="text-base font-semibold">결재</h2>
      <p className="mt-1 text-xs text-(--wn-muted)">판 {pad3(version)} · 나: {me.name}({me.roles.length} 역할)</p>

      {/* 결재 진행 */}
      <ol className="mt-3 space-y-1 border-l-2 border-(--wn-line) pl-3 text-xs">
        {flow.requestedBy ? <li>승인 요청 · {personById(flow.requestedBy).name}</li> : <li className="text-(--wn-muted)">아직 승인 요청 전</li>}
        {flow.steps.map((s, i) => (
          <li key={i} className={s.decision === "rejected" ? "text-(--wn-danger)" : s.decision === "pending" ? "font-semibold text-(--wn-navy)" : ""}>
            {i + 1}차 {personById(s.approverId).name}
            {personById(s.approverId).external ? "(팀 밖)" : ""} ·{" "}
            {s.decision === "pending" ? "승인 대기" : s.decision === "approved" ? `승인 ${kst(s.at!, false)}` : `반려 ${kst(s.at!, false)} — ${s.reason}`}
          </li>
        ))}
        {flow.stage === "final" ? <li className="text-(--wn-ok)">최종 승인 · 발송 안 함</li> : null}
        {flow.stage === "sent" ? <li className="text-(--wn-ok)">최종 승인 · {flow.recipients!.length}명에게 발송(메일·Discord 알림 + 링크)</li> : null}
      </ol>

      {/* 담당자: 작성 완료 → (지금 또는 나중에) 승인 요청 */}
      {flow.stage === "draft" || flow.stage === "rejected" || flow.stage === "done" ? (
        isOwner(me) ? (
          <div className="mt-4 space-y-2">
            {flow.stage === "rejected" ? <p className="text-xs text-(--wn-danger)">반려됨. 본문을 고치면 판이 올라가고 초안으로 돌아갑니다.</p> : null}
            {flow.stage === "draft" ? (
              <>
                <p className="text-xs text-(--wn-muted)">수정을 마쳤으면 작성 완료를 누르세요. 승인 요청은 바로 해도, 나중에 해도 됩니다.</p>
                <button type="button" onClick={() => { setFlow({ ...flow, stage: "done" }); setAskRequest(true); }} className={`${btn} bg-(--wn-navy) text-(--wn-cream)`}>
                  작성 완료
                </button>
              </>
            ) : null}
            {flow.stage === "done" ? (
              <div className="wn-card-surface border border-(--wn-line) p-3">
                <p className="text-sm font-medium">{askRequest ? "작성을 완료했습니다. 지금 승인 요청할까요?" : "작성 완료 · 승인 요청 전"}</p>
                <label className="mt-2 block text-xs text-(--wn-muted)">
                  승인자 선택 ({kind === "daily" ? "일일 종합" : "긴급 장애 조치"} 승인자, 본인 제외)
                  <select value={target} onChange={(e) => setTarget(e.target.value ? Number(e.target.value) : "")} className={select}>
                    <option value="">고르세요</option>
                    {candidates.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                        {p.external ? " (팀 밖)" : ""}
                      </option>
                    ))}
                  </select>
                </label>
                <div className="mt-2 flex flex-wrap gap-2">
                  <button type="button" onClick={request} className={`${btn} bg-(--wn-navy) text-(--wn-cream)`}>
                    승인 요청 보내기
                  </button>
                  {askRequest ? (
                    <button type="button" onClick={() => setAskRequest(false)} className={`${btn} border border-(--wn-line) bg-white`}>
                      나중에 하기
                    </button>
                  ) : null}
                  <button type="button" onClick={() => { setFlow({ ...flow, stage: "draft" }); setAskRequest(false); }} className={`${btn} border border-(--wn-line) bg-white`}>
                    다시 수정하기
                  </button>
                </div>
              </div>
            ) : null}
          </div>
        ) : (
          <p className="mt-4 text-xs text-(--wn-muted)">{flow.stage === "done" ? "작성은 끝났고, 담당자의 승인 요청을 기다리는 중입니다." : "담당자(보안·인프라·서비스)가 작성을 마치고 승인 요청을 보내야 합니다."}</p>
        )
      ) : null}

      {/* 승인자 차례 */}
      {flow.stage === "pending" && current ? (
        myTurn ? (
          <div className="mt-4 space-y-2">
            <button type="button" onClick={openPreview} className={`${btn} border border-(--wn-navy) text-(--wn-navy)`}>
              문서 미리보기 (판 {pad3(version)})
            </button>
            <label className={`flex items-start gap-2 text-xs ${previewSeen ? "" : "opacity-50"}`}>
              <input type="checkbox" disabled={!previewSeen} checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} className="mt-0.5" />
              <span>미리보기를 보고 내용을 확인했습니다.{previewSeen ? "" : " (먼저 미리보기를 열어 주세요)"}</span>
            </label>
            {lowPending ? <p className="text-xs text-(--wn-warn)">‘사람 판단 필요’ 항목을 확인해야 승인할 수 있습니다.</p> : null}
            <fieldset className="space-y-1 text-sm">
              <legend className="mb-1 text-xs text-(--wn-muted)">처리</legend>
              {(
                [
                  ["next", "승인하고 다음 승인자에게"],
                  ["final", "최종 승인 (발송 안 함)"],
                  ["send", "최종 승인 + 수신자에게 발송"],
                  ["reject", "반려"],
                ] as const
              ).map(([v, l]) => (
                <label key={v} className="flex items-center gap-2">
                  <input type="radio" name="action" checked={action === v} onChange={() => setAction(v)} />
                  {l}
                </label>
              ))}
            </fieldset>
            {action === "next" ? (
              <label className="block text-xs text-(--wn-muted)">
                다음 승인자 (본인·요청자·앞 단계 승인자 제외)
                <select value={target} onChange={(e) => setTarget(e.target.value ? Number(e.target.value) : "")} className={select}>
                  <option value="">고르세요</option>
                  {candidates.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                      {p.external ? " (팀 밖)" : ""}
                    </option>
                  ))}
                </select>
              </label>
            ) : null}
            {action === "send" ? (
              <fieldset className="text-xs">
                <legend className="text-(--wn-muted)">수신자 (승인은 이 수신자까지 포함해 걸립니다)</legend>
                <div className="mt-1 space-y-0.5">
                  {PEOPLE.filter((p) => p.active).map((p) => (
                    <label key={p.id} className="flex items-center gap-2">
                      <input type="checkbox" checked={recipients.includes(p.id)} onChange={(e) => setRecipients((r) => (e.target.checked ? [...r, p.id] : r.filter((x) => x !== p.id)))} />
                      {p.name}
                      {p.external ? " (팀 밖)" : ""}
                    </label>
                  ))}
                </div>
              </fieldset>
            ) : null}
            {action === "reject" ? (
              <>
                <label className="block text-xs text-(--wn-muted)">
                  반려 사유
                  <select value={reason} onChange={(e) => setReason(e.target.value)} className={select}>
                    {REJECT_REASONS.map((r) => (
                      <option key={r.code} value={r.code}>
                        {r.label}
                      </option>
                    ))}
                  </select>
                </label>
                {reason === "OTHER" ? <input value={other} onChange={(e) => setOther(e.target.value)} placeholder="사유를 입력하세요" aria-label="기타 반려 사유" className="w-full rounded border border-(--wn-line) px-2 py-1.5 text-sm" /> : null}
              </>
            ) : null}
            <button type="button" onClick={decide} className={`${btn} ${action === "reject" ? "bg-(--wn-danger) text-white" : "bg-(--wn-navy) text-(--wn-cream)"}`}>
              {action === "reject" ? "반려하기" : action === "next" ? "승인하고 넘기기" : action === "final" ? "최종 승인" : "최종 승인하고 발송"}
            </button>
          </div>
        ) : (
          <div className="mt-4 space-y-2 text-xs">
            <p>
              지금 차례: <span className="font-semibold text-(--wn-navy)">{personById(current.approverId).name}</span> (승인자)
            </p>
            <button type="button" onClick={() => onActAs(current.approverId)} className={`${btn} border border-(--wn-line) bg-white`}>
              {personById(current.approverId).name} 입장으로 보기 (화면 확인용)
            </button>
          </div>
        )
      ) : null}

      {flow.stage === "final" ? <p className="mt-4 text-xs text-(--wn-muted)">발송 없이 끝났습니다. 나중에 보내려면 수신자를 정해 다시 승인받아야 합니다.</p> : null}
      {flow.stage === "sent" ? (
        <p className="mt-4 text-xs text-(--wn-muted)">
          수신자: {flow.recipients!.map((id) => personById(id).name).join(", ")}. 알림의 링크로 로그인해 읽습니다.
        </p>
      ) : null}
      {flow.hash ? <p className="mt-2 break-all font-mono text-[11px] text-(--wn-muted)">지문 {flow.hash.slice(0, 16)}…</p> : null}
      {error ? (
        <p role="alert" className="mt-2 text-xs text-(--wn-danger)">
          {error}
        </p>
      ) : null}
    </Card>
  );
}

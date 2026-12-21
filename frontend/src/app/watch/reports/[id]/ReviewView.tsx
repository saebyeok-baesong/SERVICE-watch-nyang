"use client";

import Link from "next/link";
import { useState } from "react";

import { Card, Pill, usePublishReportStatus, useRole } from "../../_components/Shell";
import { KIND_KEY, OWNER_ROLES, docNo, PREVIEW_PERSON, REPORTS, draftFor, kst, personById, type ReportItem, type ReportStatus } from "../../_data";
import { ApprovalPanel, type Flow } from "./ApprovalPanel";
import { Evidence } from "./Evidence";
import { Appendix, ReportDocument } from "./ReportDocument";
import { UrgentAppendix, UrgentDocument } from "./UrgentDocument";

export function ReviewView({ reportId }: { reportId: string }) {
  const row = REPORTS.find((r) => r.report_id === reportId);
  const found = draftFor(reportId);
  const hasBody = found !== null;
  const [items, setItems] = useState<ReportItem[]>(found?.draft.items ?? []);
  const [version, setVersion] = useState(found?.draft.version ?? 1);
  const [editing, setEditing] = useState<number | null>(null);
  const [draft, setDraft] = useState("");
  const [ack, setAck] = useState<Record<number, boolean>>({});
  const [previewOpen, setPreviewOpen] = useState(false);
  const [previewSeen, setPreviewSeen] = useState(false);
  const { role } = useRole();
  // 화면 확인용: 지금 차례인 승인자 입장으로 볼 수 있다. 미리 보기 역할을 바꾸면 풀린다
  const [actAs, setActAs] = useState<{ role: string; id: number } | null>(null);
  const me = personById(actAs && actAs.role === role ? actAs.id : PREVIEW_PERSON[role]);
  const [flow, setFlow] = useState<Flow>(() =>
    row?.status === "승인 대기"
      ? { stage: "pending", requestedBy: row.kind === "긴급" ? 2 : 1, steps: [{ approverId: 5, decision: "pending" }] }
      : { stage: "draft", steps: [] },
  );
  const current = flow.steps.find((s) => s.decision === "pending");
  const isOwner = me.roles.some((r) => OWNER_ROLES.includes(r));
  const canEdit = isOwner && (flow.stage === "draft" || flow.stage === "rejected");
  const STAGE_STATUS: Record<Flow["stage"], ReportStatus> = { draft: "초안", done: "작성 완료", pending: "승인 대기", final: "승인됨", sent: "전달됨", rejected: "반려됨" };
  const note =
    flow.stage === "pending" && current?.approverId === me.id
      ? "내 차례"
      : flow.stage === "pending"
        ? `${current ? personById(current.approverId).name : ""} 차례`
        : flow.stage === "draft" && isOwner
          ? "내 차례"
          : flow.stage === "done" && isOwner
            ? "승인 요청 전"
          : flow.stage === "rejected" && isOwner
            ? "다시 작성 필요"
            : undefined;
  // 헤더 상태값: 승인 요청·승인·반려·발송하면 바로 바뀐다
  usePublishReportStatus(STAGE_STATUS[flow.stage], note, flow.stage === "pending" ? flow.steps.length : undefined, version);

  if (!row) {
    return (
      <>
        <Card className="mb-4 text-sm">보고서를 찾을 수 없습니다.</Card>
        <Link href="/watch/reports" className="text-sm underline">
          보고서 목록으로
        </Link>
      </>
    );
  }
  if (!hasBody) {
    return (
      <>
        <Card className="text-sm text-(--wn-muted)">이 화면에서는 일일 종합 보고서 RPT-D-20261211과 긴급 장애 조치 보고서 RPT-I-INC-20261211-001 초안에만 가상 본문이 있습니다. 나머지 보고서 본문은 다음 단계에서 채웁니다.</Card>
        <Link href="/watch/reports" className="mt-4 inline-block text-sm underline">
          보고서 목록으로
        </Link>
      </>
    );
  }

  const lowItems = items.filter((i) => i.confidence !== undefined && i.confidence < 60);
  const lowPending = lowItems.some((i) => !ack[i.no]);

  const saveEdit = (no: number) => {
    setItems((prev) => prev.map((i) => (i.no === no ? { ...i, body: draft } : i)));
    setVersion((v) => v + 1);
    setEditing(null);
    setFlow({ stage: "draft", steps: [] }); // 본문이 바뀌면 판이 오르고 승인은 처음부터
    setPreviewSeen(false);
  };

  return (
    <>
      <p className="mb-3 text-sm text-(--wn-muted)">
        <span className="font-medium text-(--wn-ink)">{row.title}</span> · {docNo(row.report_id, version)} · 초안 {kst(found!.draft.generatedAt)} KST
      </p>

      <div className="grid gap-4 xl:grid-cols-3">
        <div className="space-y-3 xl:col-span-2">
          <p className="text-xs text-(--wn-muted)">항목은 1쪽 요약에, 시간순 이벤트와 근거 로그는 2쪽 별첨에 들어갑니다.</p>
          {items.map((it) => {
            const low = it.confidence !== undefined && it.confidence < 60;
            return (
              <Card key={it.no}>
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="text-base font-semibold">
                    {it.no}. {it.heading}
                  </h2>
                  <Pill tone="mute">{it.filledBy}</Pill>
                  {it.confidence !== undefined ? <Pill tone={low ? "warn" : "info"}>신뢰도 {it.confidence}%</Pill> : null}
                  {low ? <Pill tone="danger">사람 판단 필요</Pill> : null}
                </div>

                {editing === it.no ? (
                  <div className="mt-2">
                    <label className="sr-only" htmlFor={`edit-${it.no}`}>
                      {it.heading} 본문 수정
                    </label>
                    <textarea id={`edit-${it.no}`} value={draft} onChange={(e) => setDraft(e.target.value)} rows={4} className="w-full rounded border border-(--wn-line) p-2 text-sm" />
                    <div className="mt-2 flex gap-2">
                      <button type="button" onClick={() => saveEdit(it.no)} className="rounded bg-(--wn-navy) px-3 py-1.5 text-xs font-medium text-(--wn-cream)">
                        저장(판 올리기)
                      </button>
                      <button type="button" onClick={() => setEditing(null)} className="rounded border border-(--wn-line) px-3 py-1.5 text-xs">
                        취소
                      </button>
                    </div>
                  </div>
                ) : (
                  <p className="mt-2 text-sm leading-relaxed">{it.body}</p>
                )}

                <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="mb-1 text-[11px] text-(--wn-muted)">근거</p>
                    <Evidence refs={it.evidence} />
                  </div>
                  <div className="flex items-center gap-3">
                    {low ? (
                      <label className="flex items-center gap-1 text-xs">
                        <input type="checkbox" checked={!!ack[it.no]} onChange={(e) => setAck((a) => ({ ...a, [it.no]: e.target.checked }))} />
                        내가 직접 확인함
                      </label>
                    ) : null}
                    {editing !== it.no && canEdit ? (
                      <button type="button" onClick={() => { setEditing(it.no); setDraft(it.body); }} className="text-xs text-(--wn-navy) underline underline-offset-2">
                        수정
                      </button>
                    ) : null}
                  </div>
                </div>
              </Card>
            );
          })}
          <Card>{found!.kind === "urgent" ? <UrgentAppendix items={items} /> : <Appendix items={items} />}</Card>
        </div>

        <aside className="space-y-3 xl:sticky xl:top-4 xl:self-start">
          <ApprovalPanel
            key={`${me.id}-${flow.steps.length}-${flow.stage === "done" || flow.stage === "draft" ? "writing" : flow.stage}`}
            kind={KIND_KEY[row.kind]}
            version={version}
            bodyForHash={JSON.stringify(items)}
            me={me}
            flow={flow}
            setFlow={setFlow}
            previewSeen={previewSeen}
            openPreview={() => {
              setPreviewOpen(true);
              setPreviewSeen(true);
            }}
            lowPending={lowPending}
            onActAs={(id) => setActAs(id === null ? null : { role, id })}
          />
          {actAs && actAs.role === role ? (
            <button type="button" onClick={() => setActAs(null)} className="rounded border border-(--wn-line) bg-white px-3 py-1.5 text-xs">
              내 입장({personById(PREVIEW_PERSON[role]).name})으로 돌아가기
            </button>
          ) : null}
          {!canEdit ? <p className="text-xs text-(--wn-muted)">본문 수정은 담당자가 승인 요청 전이나 반려된 뒤에만 할 수 있습니다.</p> : null}
        </aside>
      </div>
      {previewOpen ? (
        <div role="dialog" aria-modal="true" aria-label="문서 미리보기" className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-(--wn-ink)/60 p-4">
          <div className="my-8 w-full max-w-3xl wn-card-surface bg-(--wn-paper) p-6 text-(--wn-ink) shadow-xl">
            <div className="mb-4 flex items-start justify-between gap-2 border-b border-(--wn-line) pb-3">
              <div>
                <p className="text-xs text-(--wn-muted)">전달될 문서 모양(PDF·DOCX 변환본 미리보기) · 가상 데이터</p>
                <h2 className="text-xl font-bold">{row.title}</h2>
                <p className="text-xs text-(--wn-muted)">{docNo(row.report_id, version)} · {STAGE_STATUS[flow.stage]}</p>
              </div>
              <button type="button" onClick={() => setPreviewOpen(false)} className="rounded border border-(--wn-line) px-3 py-1 text-xs">닫기</button>
            </div>
            {found!.kind === "urgent" ? (
              <UrgentDocument title={row.title} reportId={row.report_id} stage={found!.draft.stage} version={version} status={STAGE_STATUS[flow.stage]} items={items} />
            ) : (
              <ReportDocument title={row.title} reportId={row.report_id} version={version} status={STAGE_STATUS[flow.stage]} items={items} />
            )}
            <div className="h-4" />
            <button type="button" onClick={() => setPreviewOpen(false)} className="rounded bg-(--wn-navy) px-4 py-2 text-sm font-medium text-(--wn-cream)">확인했어요, 닫기</button>
          </div>
        </div>
      ) : null}
    </>
  );
}

import { IncidentColumns } from "../../_components/IncidentColumns";
import { INCIDENTS, METRICS, REPORTS, URGENT_DRAFT, docNo, kst, logById, type ReportItem } from "../../_data";
import { Evidence } from "./Evidence";
import { UrgentDocument } from "./UrgentDocument";

const item = (items: ReportItem[], no: number) => items.find((i) => i.no === no);

// 별첨: 시간순 이벤트와 근거 로그 목록. 보고서 본문(1쪽)에 쓰인 근거에서 자동으로 만든다(수정 불가)
export function Appendix({ items }: { items: ReportItem[] }) {
  const refs = Array.from(new Set(items.flatMap((i) => i.evidence))).filter((r) => !r.startsWith("INC-"));
  const logs = refs.map((r) => logById(r)).filter((l): l is NonNullable<typeof l> => !!l).sort((a, b) => a.timestamp.localeCompare(b.timestamp));
  return (
    <section aria-label="별첨">
      <h2 className="text-base font-bold">별첨 A. 시간순 이벤트</h2>
      <p className="mb-2 text-xs text-(--wn-muted)">본문에서 근거로 쓴 로그만 시간순으로 모았습니다. 시각은 KST입니다.</p>
      <ol className="mb-5 space-y-1 border-l-2 border-(--wn-line) pl-3 text-sm">
        {logs.map((l) => (
          <li key={l.event_id}>
            <span className="tabular-nums text-xs text-(--wn-muted)">{kst(l.timestamp)}</span> <span className="font-medium">{l.event_name}</span>
            {l.note ? <span className="text-(--wn-muted)"> — {l.note}</span> : null}
          </li>
        ))}
      </ol>
      <h2 className="text-base font-bold">별첨 B. 근거 로그 목록</h2>
      <div className="overflow-x-auto">
        <table className="mt-2 w-full text-left text-xs">
          <caption className="sr-only">근거 로그 목록</caption>
          <thead className="border-b border-(--wn-line) text-(--wn-muted)">
            <tr><th scope="col" className="py-1 pr-2 font-medium">event_id</th><th scope="col" className="py-1 pr-2 font-medium">이벤트</th><th scope="col" className="py-1 pr-2 font-medium">영역</th><th scope="col" className="py-1 font-medium">결과</th></tr>
          </thead>
          <tbody>
            {logs.map((l) => (
              <tr key={l.event_id} className="border-b border-(--wn-line) last:border-0">
                <td className="py-1 pr-2 font-mono">{l.event_id}</td><td className="py-1 pr-2">{l.event_name}</td><td className="py-1 pr-2">{l.category}</td><td className="py-1">{l.outcome}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

// 문서 형식 보고서: 1쪽은 정리된 내용, 상세는 2쪽(별첨). 미리보기·수신자 열람이 함께 쓴다
export function ReportDocument({ title, reportId, version, status, items }: { title: string; reportId: string; version: number; status: string; items: ReportItem[] }) {
  const lead = item(items, 1);
  const issues = INCIDENTS;
  const period = REPORTS.find((r) => r.report_id === reportId)?.period;
  const urgent = REPORTS.filter((r) => r.kind === "긴급" && r.period === period);
  const needHuman = items.filter((i) => i.confidence !== undefined && i.confidence < 60);
  const next = item(items, 5);
  const action = item(items, 6);
  const security = item(items, 4);
  const collection = item(items, 0);
  return (
    <article className="text-(--wn-ink)">
      <div className="wn-card-surface border border-(--wn-line) bg-white p-6">
        <header className="border-b border-(--wn-line) pb-3">
          <p className="text-xs text-(--wn-muted)">1쪽 · 요약</p>
          <h2 className="text-xl font-bold">{title}</h2>
          <p className="text-xs text-(--wn-muted)">{docNo(reportId, version)} · {status}</p>
        </header>

        <section className="mt-4 wn-card-surface bg-(--wn-cream)/60 p-3">
          <h3 className="text-sm font-semibold">한 줄 결론</h3>
          <p className="mt-1 text-sm leading-relaxed">{lead?.body}</p>
          <div className="mt-2"><Evidence refs={lead?.evidence ?? []} /></div>
        </section>

        <section className="mt-4">
          <h3 className="mb-1 text-sm font-semibold">핵심 지표 (전날 대비)</h3>
          <ul className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-5">
            {METRICS.map((m) => (
              <li key={m.key} className="wn-card-surface border border-(--wn-line) p-2">
                <p className="text-[11px] text-(--wn-muted)">{m.label}</p>
                <p className="font-semibold tabular-nums">{m.unit === "%" ? m.value.toFixed(2) : m.value.toLocaleString("ko-KR")}{m.unit}</p>
                <p className="text-[11px] text-(--wn-muted)">전날 {m.unit === "%" ? m.prev.toFixed(2) : m.prev.toLocaleString("ko-KR")}</p>
              </li>
            ))}
          </ul>
        </section>

        <section className="wn-card-surface mt-4 border border-(--wn-line) p-3">
          <h3 className="mb-2 text-sm font-semibold">핵심 이슈와 조치 결과</h3>
          <IncidentColumns incidents={issues.map(i => ({
            id: i.incident_id, title: i.title, area: i.area, detectedAt: i.detected,
            status: i.status, completed: i.status === "완료", meta: i.severity,
            detail: <>
              <p>{i.status === "완료"
                ? `해결 ${kst(i.resolved!, false)} KST${i.auto_action ? " · 30분 초과로 자동 조치(롤백), 사후 보고" : ""}`
                : `담당 ${i.owner} · 확인 중`}</p>
              <div className="mt-1"><Evidence refs={i.evidence.slice(0, 3).concat(i.incident_id)} /></div>
            </>,
          }))} />
          {action ? <p className="mt-2 text-xs text-(--wn-muted)">{action.body}</p> : null}
        </section>

        {security ? (
          <section className="mt-4">
            <h3 className="mb-1 text-sm font-semibold">보안 동향</h3>
            <p className="text-sm leading-relaxed">{security.body}</p>
            <div className="mt-1"><Evidence refs={security.evidence} /></div>
          </section>
        ) : null}

        <section className="mt-4 wn-card-surface border border-(--wn-warn)/40 p-3">
          <h3 className="text-sm font-semibold">사람 판단 필요 사항</h3>
          {needHuman.length === 0 ? <p className="mt-1 text-xs text-(--wn-muted)">신뢰도 60% 미만 항목 없음</p> : (
            <ul className="mt-1 list-disc pl-5 text-sm">
              {needHuman.map((i) => <li key={i.no}>{i.heading}: 신뢰도 {i.confidence}%로 낮아 담당자 판단이 필요합니다.</li>)}
            </ul>
          )}
          {next ? <p className="mt-2 text-sm"><span className="font-medium">내일 이어서 볼 것:</span> {next.body}</p> : null}
        </section>

        {collection ? <p className="mt-4 text-xs text-(--wn-muted)">{collection.body}</p> : null}
      </div>

      <div className="mt-4 wn-card-surface border border-(--wn-line) bg-white p-6">
        <p className="mb-2 text-xs text-(--wn-muted)">2쪽 · 별첨</p>
        <Appendix items={items} />
      </div>

      {/* 뒷장: 이날 발행한 긴급 장애 조치 보고서를 그대로 붙인다 (일일 긴급 종합 보고서는 따로 없음) */}
      {urgent.map((u) => (
        <div key={u.report_id} className="mt-4">
          <p className="mb-2 text-xs text-(--wn-muted)">뒷장 · 긴급 장애 조치 보고서 {docNo(u.report_id, u.version)} ({u.status})</p>
          {u.report_id === URGENT_DRAFT.id ? (
            <UrgentDocument title={u.title} reportId={u.report_id} stage={URGENT_DRAFT.stage} version={u.version} status={u.status} items={URGENT_DRAFT.items} />
          ) : (
            <p className="wn-card-surface border border-(--wn-line) bg-white p-4 text-sm text-(--wn-muted)">이 보고서는 아직 가상 본문이 없습니다.</p>
          )}
        </div>
      ))}
      {urgent.length === 0 ? <p className="mt-4 text-xs text-(--wn-muted)">뒷장 · 이날 발행한 긴급 장애 조치 보고서 없음</p> : null}
    </article>
  );
}

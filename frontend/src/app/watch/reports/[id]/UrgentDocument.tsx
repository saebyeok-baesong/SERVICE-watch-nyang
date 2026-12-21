import { INCIDENTS, docNo, kst, logById, type ReportItem } from "../../_data";
import { Evidence } from "./Evidence";

const item = (items: ReportItem[], no: number) => items.find((i) => i.no === no);

// 별첨: 시간순 이벤트, 근거 로그 목록. 본문에 쓴 근거에서 자동으로 만든다(수정 불가)
export function UrgentAppendix({ items }: { items: ReportItem[] }) {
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

function Block({ title, it, children }: { title: string; it?: ReportItem; children?: React.ReactNode }) {
  if (!it) return null;
  const low = it.confidence !== undefined && it.confidence < 60;
  return (
    <section className="mt-4">
      <h3 className="mb-1 flex flex-wrap items-center gap-2 text-sm font-semibold">
        {title}
        {it.confidence !== undefined ? <span className={`text-xs font-normal ${low ? "text-(--wn-danger)" : "text-(--wn-muted)"}`}>신뢰도 {it.confidence}%{low ? " · 사람 판단 필요" : ""}</span> : null}
      </h3>
      <p className="text-sm leading-relaxed">{it.body}</p>
      {children}
      <div className="mt-1"><Evidence refs={it.evidence} /></div>
    </section>
  );
}

// 긴급 장애 조치 보고서(건별) 문서 형식: 1쪽은 정리된 내용, 상세는 2쪽(별첨)
export function UrgentDocument({ title, reportId, stage, version, status, items }: { title: string; reportId: string; stage: string; version: number; status: string; items: ReportItem[] }) {
  const inc = INCIDENTS[0];
  const lead = item(items, 1);
  const needHuman = items.filter((i) => i.confidence !== undefined && i.confidence < 60);
  const times: [string, string][] = [
    ["발생", kst(inc.detected, false)],
    ["담당 지정", "14:25:00"],
    ["조치(자동 롤백)", "14:52:00"],
    ["해결", inc.resolved ? kst(inc.resolved, false) : "—"],
  ];
  return (
    <article className="text-(--wn-ink)">
      <div className="wn-card-surface border border-(--wn-line) bg-white p-6">
        <header className="border-b border-(--wn-line) pb-3">
          <p className="text-xs text-(--wn-muted)">1쪽 · 요약</p>
          <h2 className="text-xl font-bold">{title}</h2>
          <p className="text-xs text-(--wn-muted)">{docNo(reportId, version)} · {stage} · {status}</p>
        </header>

        <section className="mt-4 rounded bg-(--wn-cream)/60 p-3">
          <h3 className="text-sm font-semibold">한 줄 결론</h3>
          <p className="mt-1 text-sm leading-relaxed">{lead?.body} 30분 안에 담당자 결정이 없어 직전 배포로 자동 롤백했고, 발생 65분 뒤 해결을 확인했습니다.</p>
          <div className="mt-2"><Evidence refs={lead?.evidence.concat(item(items, 8)?.evidence ?? []) ?? []} /></div>
        </section>

        <section className="mt-4">
          <h3 className="mb-1 text-sm font-semibold">시간 (KST)</h3>
          <ul className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-4">
            {times.map(([k, v]) => (
              <li key={k} className="wn-card-surface border border-(--wn-line) p-2">
                <p className="text-[11px] text-(--wn-muted)">{k}</p>
                <p className="font-semibold tabular-nums">{v}</p>
              </li>
            ))}
          </ul>
          <p className="mt-1 text-xs text-(--wn-muted)">{item(items, 2)?.body.split(". ").slice(-1)[0]}</p>
        </section>

        <Block title="원인 (AI 판단)" it={item(items, 4)} />
        <Block title="조치 결과" it={item(items, 8)} />
        <Block title="영향" it={item(items, 9)} />
        <Block title="재발 방지" it={item(items, 10)} />

        <section className="mt-4 rounded border border-(--wn-warn)/40 p-3">
          <h3 className="text-sm font-semibold">사람 판단 필요 사항</h3>
          <ul className="mt-1 list-disc pl-5 text-sm">
            {needHuman.map((i) => <li key={i.no}>{i.heading}: 신뢰도 {i.confidence}%로 낮아 담당자 판단이 필요합니다.</li>)}
            <li>제안 조치에 대한 담당자의 사후 결정(승인·수정·반려)이 기록되지 않았습니다.</li>
          </ul>
        </section>
        <p className="mt-4 text-xs text-(--wn-muted)">{item(items, 0)?.body}</p>
      </div>

      <div className="mt-4 wn-card-surface border border-(--wn-line) bg-white p-6">
        <p className="mb-2 text-xs text-(--wn-muted)">2쪽 · 별첨</p>
        <h2 className="text-base font-bold">별첨 0. 판단 근거와 제안 조치(상세)</h2>
        <Block title="판단 근거" it={item(items, 5)} />
        <Block title="제안 조치와 결정" it={item(items, 7)} />
        <Block title="감지 근거" it={item(items, 3)} />
        <Block title="유사 사례" it={item(items, 6)} />
        <div className="mt-5"><UrgentAppendix items={items} /></div>
      </div>
    </article>
  );
}

"use client";

import Link from "next/link";
import { useState } from "react";

import { Card, Pill, useRole } from "../_components/Shell";
import {
  AREA_SUMMARY, DAILY_DRAFT, HOME2_PREV, HOME2_TODAY, HOURLY, INCIDENTS, LOGS, REPORTS, REPORT_DATE, ROLES, ROLE_AREA,
  SEVERITY_LABEL, STATUS_COLOR, STATUS_LABEL, docNo, kst, logById,
  type Area, type ReportItem,
} from "../_data";

// 홈2: 대시보드 구성안(2026-12-16) 3단 구조 시안. 기존 홈과 비교용
// 기존 확정 우선: 영역 범위 B안(내 영역 상세 + 다른 영역 한 줄, 관리자 전체), 자동 조치 표시 없음,
// 승인은 보고서 상세 조회의 결재 카드에서만(미리보기 확인·승인자 선택 규칙), 감사 기록은 관리자·보안 담당만
const sevTone = (s: string) => (s === "P1" || s === "P2" ? "danger" : s === "P3" ? "warn" : "mute");

function Delta({ now, prev, unit, lowerIsBetter = true }: { now: number; prev: number; unit: string; lowerIsBetter?: boolean }) {
  const d = now - prev;
  if (d === 0) return <span className="text-xs text-(--wn-muted)">전일과 같음</span>;
  const worse = lowerIsBetter ? d > 0 : d < 0;
  return (
    <span className={`text-xs font-medium ${worse ? "text-(--wn-danger)" : "text-(--wn-ok)"}`}>
      전일 대비 {d > 0 ? "+" : "−"}
      {Math.abs(d)}
      {unit}
    </span>
  );
}

export function Home2View() {
  const { role, setRole } = useRole();
  const isAdmin = role === "admin";
  const own = ROLE_AREA[role];
  const canAudit = role === "admin" || role === "security";
  const [areaTab, setAreaTab] = useState<Area>(own === "전체" ? "보안" : own);
  const [picked, setPicked] = useState<ReportItem | null>(null);

  const inScope = (a: Area) => isAdmin || a === own;
  const myIssues = INCIDENTS.filter((i) => inScope(i.area));
  const pendingUrgent = REPORTS.filter((r) => r.kind === "긴급" && (r.status === "초안" || r.status === "작성 완료" || r.status === "승인 대기"));
  const daily = REPORTS.find((r) => r.kind === "일일" && r.period === REPORT_DATE)!;
  const dailyCounts = {
    draft: REPORTS.filter((r) => r.status === "초안" || r.status === "작성 완료").length,
    waiting: REPORTS.filter((r) => r.status === "승인 대기").length,
    done: REPORTS.filter((r) => r.status === "승인됨" || r.status === "전달됨").length,
  };
  const urgentAlert = pendingUrgent.find((r) => r.status === "승인 대기");
  const critical = myIssues.filter((i) => i.status === "처리 중" && (i.severity === "P1" || i.severity === "P2"));

  // 시간대별 로그 양 + 이상 구간(오류 급증) + 보안 이벤트(보안 담당·관리자만)
  const max = Math.max(...HOURLY.map((h) => h.requests));
  const secByHour = Array.from({ length: 24 }, (_, h) =>
    LOGS.filter((l) => l.category === "security" && new Date(new Date(l.timestamp).getTime() + 9 * 3600e3).getUTCHours() === h).length,
  );
  const showSec = isAdmin || role === "security";

  // 보고서 미리보기: 구성안의 3개 섹션에 일일 종합 보고서 항목을 맞춘다
  const item = (no: number) => DAILY_DRAFT.items.find((i) => i.no === no)!;
  const sections: { title: string; items: ReportItem[] }[] = [
    { title: "오늘의 핵심 요약", items: [item(1), item(2)] },
    { title: "주요 이슈 및 원인 추정", items: [item(3), item(4)] },
    { title: "조치 필요 항목", items: [item(5)] },
  ];
  const evidence = picked ? picked.evidence.filter((e) => !e.startsWith("INC-") && !e.startsWith("SEC-")).map(logById).filter((l) => !!l).sort((a, b) => a!.timestamp.localeCompare(b!.timestamp)) : [];
  const auditTrail = LOGS.filter((l) => l.category === "audit" || l.event_name.startsWith("privacy.")).sort((a, b) => b.timestamp.localeCompare(a.timestamp));

  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-2 text-xs text-(--wn-muted)">
        <span>미리 보기 역할</span>
        {ROLES.map((r) => (
          <button key={r.v} type="button" aria-pressed={role === r.v} onClick={() => { setRole(r.v); setAreaTab(ROLE_AREA[r.v] === "전체" ? "보안" : (ROLE_AREA[r.v] as Area)); setPicked(null); }} className={`rounded border px-3 py-1 ${role === r.v ? "border-(--wn-navy) bg-(--wn-navy) text-(--wn-cream)" : "border-(--wn-line) bg-white text-(--wn-ink)"}`}>
            {r.l}
          </button>
        ))}
        <Link href="/watch" className="ml-auto underline underline-offset-2">기존 홈과 비교</Link>
      </div>

      {/* ① 오늘의 운영 요약 & 긴급 상태 바 */}
      {urgentAlert || critical.length ? (
        <div role="alert" className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded border-2 border-(--wn-danger) bg-white px-4 py-3">
          <p className="text-sm font-bold text-(--wn-danger)">
            {urgentAlert ? `승인이 필요한 긴급 장애 조치 보고서 ${pendingUrgent.filter((r) => r.status === "승인 대기").length}건` : ""}
            {urgentAlert && critical.length ? " · " : ""}
            {critical.length ? `처리 중인 심각 사건(P1·P2) ${critical.length}건` : ""}
          </p>
          <div className="flex gap-2 text-xs font-medium">
            {urgentAlert ? <Link href={`/watch/reports/${urgentAlert.report_id}`} className="rounded bg-(--wn-danger) px-3 py-1.5 text-white">{docNo(urgentAlert.report_id, urgentAlert.version)} 상세 조회</Link> : null}
            <Link href="/watch/reports" className="rounded border border-(--wn-danger) px-3 py-1.5 text-(--wn-danger)">승인 대기열</Link>
          </div>
        </div>
      ) : null}

      <ul className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <li>
          <Card className="h-full">
            <p className="text-xs font-medium text-(--wn-ink)">신규 이슈 {isAdmin ? "(전체)" : `(${own})`}</p>
            <p className="mt-1 text-3xl font-bold tabular-nums text-(--wn-ink)">{myIssues.length}<span className="ml-1 text-sm font-medium text-(--wn-muted)">건</span></p>
            <Delta now={myIssues.length} prev={isAdmin ? HOME2_PREV.issues : 0} unit="건" />
          </Card>
        </li>
        <li>
          <Card className="h-full">
            <p className="text-xs font-medium text-(--wn-ink)">미승인 긴급 보고서</p>
            <p className={`mt-1 text-3xl font-bold tabular-nums ${pendingUrgent.length ? "text-(--wn-danger)" : "text-(--wn-ink)"}`}>{pendingUrgent.length}<span className="ml-1 text-sm font-medium text-(--wn-muted)">건</span></p>
            <span className="text-xs text-(--wn-muted)">초안·작성 완료·승인 대기 합계</span>
          </Card>
        </li>
        <li>
          <Card className="h-full">
            <p className="text-xs font-medium text-(--wn-ink)">평균 탐지 · 보고 소요</p>
            <p className="mt-1 text-3xl font-bold tabular-nums text-(--wn-ink)">{HOME2_TODAY.avgDetectMin}<span className="text-sm font-medium text-(--wn-muted)">분</span> · {HOME2_TODAY.avgReportMin}<span className="text-sm font-medium text-(--wn-muted)">분</span></p>
            <Delta now={HOME2_TODAY.avgReportMin} prev={HOME2_PREV.avgReportMin} unit="분(보고)" />
          </Card>
        </li>
        <li>
          <Card className="h-full">
            <p className="text-xs font-medium text-(--wn-ink)">보고서 확정 상태</p>
            <p className={`mt-1 text-base font-bold ${STATUS_COLOR[daily.status]}`}>오늘 일일 종합: {STATUS_LABEL[daily.status]}</p>
            <p className="mt-1 text-xs text-(--wn-ink)">초안 {dailyCounts.draft} · 승인 대기 {dailyCounts.waiting} · 확정 완료 {dailyCounts.done}</p>
          </Card>
        </li>
      </ul>

      {/* ② 팀별 로그 추이 & 상관관계 */}
      <div className="mb-4 grid gap-4 lg:grid-cols-5">
        <Card className="lg:col-span-3">
          <h2 className="text-base font-bold text-(--wn-ink)">시간대별 로그 양과 이상 구간</h2>
          <p className="mb-2 text-xs text-(--wn-muted)">막대 = 요청(로그) 수, 붉은 막대 = 오류 급증 구간{showSec ? ", ● = 보안 이벤트" : ""} · KST</p>
          <div role="img" aria-label="시간대별 로그 양. 2시와 14시에 이상 구간" className="relative flex h-44 items-end gap-0.5">
            {HOURLY.map((h) => (
              <div key={h.hour} className="relative flex h-full flex-1 flex-col items-center justify-end" title={`${h.hour}시 요청 ${h.requests} · 오류 ${h.errors}${showSec ? ` · 보안 ${secByHour[h.hour]}` : ""}`}>
                {showSec && secByHour[h.hour] ? (
                  <span className="mb-1 text-[10px] font-bold text-(--wn-danger)">●{secByHour[h.hour]}</span>
                ) : null}
                <div className={`w-full rounded-t ${h.errors >= 20 ? "bg-(--wn-danger)" : "bg-(--wn-peri)"}`} style={{ height: `${Math.max(4, (h.requests / max) * 85)}%` }} />
              </div>
            ))}
          </div>
          <div className="mt-1 flex justify-between text-[11px] text-(--wn-muted)"><span>0시</span><span>6시</span><span>12시</span><span>18시</span><span>23시</span></div>
        </Card>

        <Card className="lg:col-span-2">
          <div role="tablist" aria-label="영역" className="mb-3 flex gap-1">
            {(["보안", "인프라", "서비스"] as Area[]).map((a) => (
              <button key={a} role="tab" type="button" aria-selected={areaTab === a} onClick={() => setAreaTab(a)} className={`rounded border px-3 py-1 text-xs font-medium ${areaTab === a ? "border-(--wn-navy) bg-(--wn-navy) text-(--wn-cream)" : "border-(--wn-line) bg-white text-(--wn-ink)"}`}>
                {a}
              </button>
            ))}
          </div>
          {(() => {
            const s = AREA_SUMMARY.find((x) => x.area === areaTab)!;
            const list = INCIDENTS.filter((i) => i.area === areaTab);
            return (
              <>
                <div className="flex items-center justify-between">
                  <h3 className="text-sm font-bold text-(--wn-ink)">{areaTab}</h3>
                  {s.worst ? <Pill tone={sevTone(s.worst)}>최고 {SEVERITY_LABEL[s.worst]}</Pill> : <Pill tone="ok">이슈 없음</Pill>}
                </div>
                {inScope(areaTab) ? (
                  <>
                    <dl className="mt-2 space-y-1 text-sm">
                      {s.lines.map((l) => (
                        <div key={l.label} className="flex justify-between"><dt className="text-(--wn-muted)">{l.label}</dt><dd className="font-medium tabular-nums text-(--wn-ink)">{l.value}</dd></div>
                      ))}
                    </dl>
                    <ul className="mt-3 space-y-1.5">
                      {list.map((i) => (
                        <li key={i.incident_id} className="flex items-start justify-between gap-2 border-t border-(--wn-line) pt-1.5 text-sm">
                          <span className="text-(--wn-ink)">{i.title}<span className="block text-xs text-(--wn-muted)">{i.incident_id} · {i.status}</span></span>
                          <Pill tone={sevTone(i.severity)}>{i.severity}</Pill>
                        </li>
                      ))}
                    </ul>
                  </>
                ) : (
                  <p className="mt-2 text-sm text-(--wn-ink)">이슈 {s.open + s.done}건 <span className="text-xs text-(--wn-muted)">· 상세는 해당 영역 담당자와 관리자만</span></p>
                )}
              </>
            );
          })()}
        </Card>
      </div>

      {/* ③ 일일 종합 보고서 미리보기 & 근거·감사 추적 */}
      <div className="grid gap-4 lg:grid-cols-5">
        <Card className="lg:col-span-3">
          <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="text-base font-bold text-(--wn-ink)">일일 종합 보고서 미리보기</h2>
            <span className="text-xs text-(--wn-muted)">{docNo(daily.report_id, daily.version)} · <span className={`font-bold ${STATUS_COLOR[daily.status]}`}>{STATUS_LABEL[daily.status]}</span></span>
          </div>
          {sections.map((sec) => (
            <section key={sec.title} className="mb-3">
              <h3 className="mb-1 text-sm font-bold text-(--wn-navy)">{sec.title}</h3>
              <ul className="space-y-1">
                {sec.items.map((it) => (
                  <li key={it.no}>
                    <button type="button" onClick={() => setPicked(it)} aria-pressed={picked?.no === it.no} className={`w-full rounded border px-3 py-2 text-left text-sm text-(--wn-ink) ${picked?.no === it.no ? "border-(--wn-navy) bg-(--wn-cream)" : "border-(--wn-line) bg-white hover:bg-(--wn-cream)/50"}`}>
                      {it.body}
                      <span className="mt-1 block text-xs text-(--wn-muted)">근거 {it.evidence.length}건 · 눌러서 원본 로그 보기{it.confidence !== undefined && it.confidence < 60 ? " · 사람 판단 필요" : ""}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          ))}
          <div className="mt-2 flex flex-wrap items-center gap-2 border-t border-(--wn-line) pt-3">
            <Link href={`/watch/reports/${daily.report_id}`} className="rounded bg-(--wn-navy) px-4 py-2 text-sm font-medium text-(--wn-cream)">상세 조회에서 결재하기</Link>
            <span className="text-xs text-(--wn-muted)">승인·반려는 문서 미리보기 확인과 승인자 선택이 필요해 상세 조회의 결재 카드에서 합니다.</span>
          </div>
        </Card>

        <Card className="lg:col-span-2">
          <h2 className="text-base font-bold text-(--wn-ink)">근거 원본 로그</h2>
          {!picked ? (
            <p className="mt-2 text-sm text-(--wn-muted)">왼쪽 보고서 항목을 누르면 그 항목의 근거 로그가 여기 열립니다.</p>
          ) : (
            <>
              <p className="mt-1 text-xs text-(--wn-muted)">{picked.no}. {picked.heading} · 근거 {picked.evidence.length}건 (사건 번호 {picked.evidence.filter((e) => e.startsWith("INC-") || e.startsWith("SEC-")).join(", ") || "없음"})</p>
              <ul className="mt-2 space-y-1.5">
                {evidence.length === 0 ? <li className="text-sm text-(--wn-muted)">시스템 값이라 연결된 로그가 없습니다.</li> : null}
                {evidence.map((l) => (
                  <li key={l!.event_id} className="rounded border border-(--wn-line) px-2 py-1.5 text-xs">
                    <span className="tabular-nums text-(--wn-muted)">{kst(l!.timestamp, false)}</span> <span className="font-bold text-(--wn-ink)">{l!.event_name}</span>
                    <Link href={`/watch/logs?event=${l!.event_id}`} className="ml-1 font-mono text-(--wn-navy) underline">{l!.event_id.slice(0, 13)}…</Link>
                  </li>
                ))}
              </ul>
            </>
          )}

          <h2 className="mt-5 text-base font-bold text-(--wn-ink)">감사 기록 (누가 언제 무엇을)</h2>
          {canAudit ? (
            <ul className="mt-2 space-y-1.5 text-xs">
              {auditTrail.map((l) => (
                <li key={l.event_id} className="border-l-2 border-(--wn-peri) pl-2">
                  <span className="tabular-nums text-(--wn-muted)">{kst(l.timestamp)}</span>
                  <span className="block font-medium text-(--wn-ink)">{l.event_name} · {l.actor_ref ?? "시스템"}</span>
                  {l.note ? <span className="block text-(--wn-muted)">{l.note}</span> : null}
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-2 text-sm text-(--wn-muted)">감사 기록은 관리자와 보안 담당만 볼 수 있습니다.</p>
          )}
        </Card>
      </div>
    </>
  );
}

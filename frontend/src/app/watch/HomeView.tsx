"use client";

import Link from "next/link";
import { useState } from "react";

import { Card, Pill, useRole } from "./_components/Shell";
import {
  AREA_SUMMARY, COLLECTION, HOURLY, INCIDENTS, METRICS, REPORTS, REPORT_DATE, ROLES, ROLE_AREA, SEVERITY_LABEL, STAGES, TASKS, docNo, kst, stageOf,
  type Area, type Role,
} from "./_data";

const sevTone = (s: string) => (s === "P1" || s === "P2" ? "danger" : s === "P3" ? "warn" : "mute");

export function HomeView() {
  const { role, setRole } = useRole();
  const [tab, setTab] = useState<Area | "전체">(ROLE_AREA[role]);
  const pick = (r: Role) => {
    setRole(r);
    setTab(ROLE_AREA[r]);
  };

  const daily = REPORTS.find((r) => r.kind === "일일" && r.period === REPORT_DATE);
  const activeUrgent = INCIDENTS.filter((i) => i.status === "처리 중").length;
  const isAdmin = role === "admin";
  const own = ROLE_AREA[role];
  // B안: 담당자는 내 영역만 상세, 다른 영역은 한 줄 요약. 관리자는 전체 상세
  // (실제 서비스에서는 서버가 같은 범위로만 응답해야 한다. 화면에서 숨기는 것만으로는 막은 것이 아님)
  const issues = INCIDENTS.filter((i) => (isAdmin ? tab === "전체" || i.area === tab : i.area === own));
  const otherAreas = AREA_SUMMARY.filter((a) => a.area !== own);
  const metrics = METRICS.filter((m) => isAdmin || role === "security" || (m.key !== "loginFail" && m.key !== "blocked"));
  const max = Math.max(...HOURLY.map((h) => h.requests));
  const todayReports = REPORTS.filter((r) => r.period === REPORT_DATE || r.status === "반려됨");

  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-2 text-xs text-(--wn-muted)">
        <span>미리 보기 역할</span>
        {ROLES.map((r) => (
          <button key={r.v} type="button" aria-pressed={role === r.v} onClick={() => pick(r.v)} className={`rounded border px-3 py-1 ${role === r.v ? "border-(--wn-navy) bg-(--wn-navy) text-(--wn-cream)" : "border-(--wn-line) bg-white text-(--wn-ink)"}`}>
            {r.l}
          </button>
        ))}
        <span>(실제로는 로그인 역할 기준)</span>
      </div>

      {/* 1행: 영역별 요약 | 공통 카드 | 내가 할 일 */}
      <div className="mb-4 grid gap-4 lg:grid-cols-3">
        <Card>
          <h2 className="mb-2 text-base font-semibold">영역별 어제 요약</h2>
          <ul className="space-y-2">
            {AREA_SUMMARY.map((a) => {
              const detail = isAdmin || a.area === own;
              return (
                <li key={a.area} className={`rounded border border-(--wn-line) p-2.5 ${own === a.area ? "ring-2 ring-(--wn-peri)" : ""}`}>
                  <div className="flex items-center justify-between">
                    <h3 className="text-sm font-semibold">{a.area}</h3>
                    {a.worst ? <Pill tone={sevTone(a.worst)}>최고 {SEVERITY_LABEL[a.worst]}</Pill> : <Pill tone="ok">이슈 없음</Pill>}
                  </div>
                  {detail ? (
                    <dl className="mt-1.5 space-y-1 text-sm">
                      {a.lines.map((l) => (
                        <div key={l.label} className="flex justify-between"><dt className="text-(--wn-muted)">{l.label}</dt><dd className="tabular-nums">{l.value}</dd></div>
                      ))}
                    </dl>
                  ) : (
                    <p className="mt-1.5 text-sm">이슈 {a.open + a.done}건 <span className="text-xs text-(--wn-muted)">(처리 중 {a.open} · 완료 {a.done})</span></p>
                  )}
                  <p className="mt-1.5 text-xs text-(--wn-muted)">{detail ? `처리 중 ${a.open}건 · 완료 ${a.done}건` : "상세는 해당 영역 담당자와 관리자만 볼 수 있어요"}</p>
                </li>
              );
            })}
          </ul>
        </Card>

        <Card>
          <h2 className="mb-2 text-base font-semibold">오늘 현황</h2>
          <ul className="space-y-2">
            <li className="rounded border border-(--wn-line) p-2.5"><p className="text-xs text-(--wn-muted)">오늘 일일 종합 보고서 발행</p><p className="mt-1 text-sm font-semibold">{daily ? `${daily.report_id} · ${daily.status}` : "해당 없음"}</p><p className="text-xs text-(--wn-muted)">기준 08:30 KST(운영)</p></li>
            <li className="rounded border border-(--wn-line) p-2.5"><p className="text-xs text-(--wn-muted)">수집 상태</p><p className="mt-1"><Pill tone={COLLECTION.state === "수집 완료" ? "ok" : "warn"}>{COLLECTION.state}</Pill></p><p className="mt-1 text-xs text-(--wn-muted)">서비스·인프라·보안 마지막 수신 {kst(COLLECTION.areas[0].last, false)} KST</p></li>
            <li className="rounded border border-(--wn-line) p-2.5"><p className="text-xs text-(--wn-muted)">진행 중인 긴급 장애</p><p className="mt-1 text-2xl font-bold tabular-nums">{activeUrgent}<span className="ml-1 text-sm font-medium text-(--wn-muted)">건</span></p><p className="text-xs text-(--wn-muted)">완료 {INCIDENTS.length - activeUrgent}건 (자동 조치 포함)</p></li>
          </ul>
        </Card>

        <Card>
          <h2 className="mb-2 text-base font-semibold">내가 할 일 <span className="text-xs font-normal text-(--wn-muted)">({ROLES.find((r) => r.v === role)!.l})</span></h2>
          <ul className="space-y-2">
            {TASKS[role].map((t) => (
              <li key={t.text} className="flex items-start justify-between gap-2 rounded border border-(--wn-line) p-2.5 text-sm">
                <Link href={t.href} className="font-medium text-(--wn-navy) underline-offset-2 hover:underline">{t.text}</Link>
                <Pill tone={t.tag === "반려됨" ? "danger" : "info"}>{t.tag}</Pill>
              </li>
            ))}
          </ul>
        </Card>
      </div>

      {/* 2행: 보고서 진행 | 최근 이슈 */}
      <div className="mb-4 grid gap-4 lg:grid-cols-2">
        <Card>
          <h2 className="mb-1 text-base font-semibold">보고서 진행 상태</h2>
          <p className="mb-3 text-xs text-(--wn-muted)">반려되면 판을 올려 다시 작성</p>
          <ul className="space-y-3">
            {todayReports.map((r) => {
              const cur = stageOf(r.status);
              return (
                <li key={r.report_id}>
                  <div className="flex flex-wrap items-center justify-between gap-1">
                    <Link href={`/watch/reports/${r.report_id}`} className="text-sm font-medium text-(--wn-navy) underline-offset-2 hover:underline">{r.title}</Link>
                    <span className="text-xs text-(--wn-muted)">{docNo(r.report_id, r.version)}</span>
                  </div>
                  <ol className="mt-1.5 flex gap-1" aria-label={`${r.title} 진행 단계`}>
                    {STAGES.map((s, i) => (
                      <li key={s} aria-current={i === cur ? "step" : undefined} className={`flex-1 rounded px-1 py-1 text-center text-[11px] ${cur === -1 ? "bg-(--wn-ink)/8 text-(--wn-muted)" : i < cur ? "bg-(--wn-peri)/30 text-(--wn-navy)" : i === cur ? "bg-(--wn-navy) font-medium text-(--wn-cream)" : "bg-(--wn-ink)/8 text-(--wn-muted)"}`}>
                        {s}
                      </li>
                    ))}
                  </ol>
                  {cur === -1 ? <p className="mt-1 text-xs text-(--wn-danger)">반려됨 — 다시 작성 필요</p> : null}
                </li>
              );
            })}
          </ul>
        </Card>

        <Card>
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-base font-semibold">최근 이슈</h2>
            {isAdmin ? (
            <div role="tablist" aria-label="영역" className="flex gap-1">
              {(["전체", "보안", "인프라", "서비스"] as const).map((t) => (
                <button key={t} role="tab" type="button" aria-selected={tab === t} onClick={() => setTab(t)} className={`rounded border px-3 py-1 text-xs ${tab === t ? "border-(--wn-navy) bg-(--wn-navy) text-(--wn-cream)" : "border-(--wn-line) bg-white"}`}>{t}</button>
              ))}
            </div>
            ) : <span className="text-xs text-(--wn-muted)">{own} 영역</span>}
          </div>
          {issues.length === 0 ? <p className="py-6 text-center text-sm text-(--wn-muted)">이 영역의 이슈는 없습니다.</p> : (
            <ul className="space-y-2">
              {issues.map((i) => (
                <li key={i.incident_id} className="rounded border border-(--wn-line) p-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <Pill tone={sevTone(i.severity)}>{SEVERITY_LABEL[i.severity]}</Pill>
                    <Pill tone={i.status === "완료" ? "ok" : "info"}>{i.status}</Pill>
                    <Pill tone="mute">{i.area}</Pill>
                    {i.auto_action ? <Pill tone="mute">자동 조치</Pill> : null}
                  </div>
                  <p className="mt-1.5 text-sm font-medium">{i.title}</p>
                  <p className="text-xs text-(--wn-muted)">{i.incident_id} · 담당 {i.owner} · <Link href={`/watch/logs?incident=${i.incident_id}`} className="underline">근거 로그 {i.evidence.length}건</Link></p>
                </li>
              ))}
            </ul>
          )}
          {!isAdmin ? (
            <p className="mt-3 border-t border-(--wn-line) pt-2 text-xs text-(--wn-muted)">
              다른 영역: {otherAreas.map((a) => `${a.area} ${a.open + a.done ? `이슈 ${a.open + a.done}건(최고 ${a.worst})` : "이슈 없음"}`).join(" · ")}
            </p>
          ) : null}
        </Card>
      </div>

      {/* 3행: 운영 지표 (전체 폭) */}
      <Card>
        <h2 className="mb-2 text-base font-semibold">운영 지표</h2>
        <ul className="grid gap-x-8 gap-y-1 text-sm md:grid-cols-2 lg:grid-cols-3">
          {metrics.map((m) => (
            <li key={m.key} className="flex justify-between"><span className="text-(--wn-muted)">{m.label}</span><span className="tabular-nums">{m.unit === "%" ? m.value.toFixed(2) : m.value.toLocaleString("ko-KR")}{m.unit} <span className="text-xs text-(--wn-muted)">(전날 {m.unit === "%" ? m.prev.toFixed(2) : m.prev.toLocaleString("ko-KR")})</span></span></li>
          ))}
        </ul>
        <div role="img" aria-label="시간대별 요청 수. 14시에 오류가 가장 많음" className="mt-3 flex h-24 items-end gap-0.5">
          {HOURLY.map((h) => (
            <div key={h.hour} title={`${h.hour}시 요청 ${h.requests} · 오류 ${h.errors}`} className={`flex-1 rounded-t ${h.errors >= 20 ? "bg-(--wn-danger)" : "bg-(--wn-peri)"}`} style={{ height: `${Math.max(4, (h.requests / max) * 100)}%` }} />
          ))}
        </div>
        <p className="mt-1 text-[11px] text-(--wn-muted)">0~23시(KST), 붉은 막대는 오류가 많았던 시간</p>
      </Card>
    </>
  );
}

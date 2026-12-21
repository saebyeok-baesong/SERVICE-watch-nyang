"use client";

import Link from "next/link";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useAuthDialog } from "@/meerkit";
import { localReadOnlyPreview, readWatch, useWatchReadAccess } from "../_components/readAccess";
import { IncidentColumns } from "../_components/IncidentColumns";
import { PreviewBar } from "../_components/PreviewBar";
import { Card, Pill, useRole } from "../_components/Shell";
import { ROLES, ROLE_AREA, type Area, type Role } from "../_data";

type Collection = { category: string; status: string; last_received_at: string | null };
type Metric = { category: string; metric_name: string; value: string | number | null; status: string };
type Incident = { incident_id: string; domain: string; title: string; severity: string | null; status: string; detected_at: string; event_count: number };
type Data = { report_date: string | null; collections: Collection[]; metrics: Metric[]; incidents: Incident[]; hourly: { hour: number; category: string; count: number }[] };
type Report = { report_no: string; kind: "daily" | "incident"; report_date: string | null; revision_no: number; title: string; report_stage: string | null; status: string; pending_step: number | null };
type ReportData = { reports: Report[] };

const AREAS = [{ name: "보안", key: "security" }, { name: "인프라", key: "infrastructure" }, { name: "서비스", key: "application" }] as const;
const STATES: Record<string, string> = { investigating: "조사 중", mitigating: "조치 중", resolved: "복구 완료", closed: "종결", unknown: "확인 필요" };
const REPORT_STATES: Record<string, string> = { draft: "초안 작성 중", completed: "작성 완료", approval_pending: "승인 대기", approved: "승인", rejected: "반려", delivered: "전달 완료" };
const REPORT_STAGES: Record<string, string> = { initial: "1보", progress: "경과보", final: "최종보" };
const STEPS = ["draft", "completed", "approval_pending", "approved", "delivered"];
const active = (i: Incident) => i.status === "investigating" || i.status === "mitigating";
const done = (i: Incident) => i.status === "resolved" || i.status === "closed";

export function Home11View() {
  const { role, setRole } = useRole();
  const [tab, setTab] = useState<Area | "전체">(ROLE_AREA[role]);
  const access = useWatchReadAccess();
  const openAuth = useAuthDialog((state) => state.openDialog);
  const source = useQuery<Data>({
    queryKey: ["watch", "home3", "local-demo"], retry: false, refetchInterval: 30_000,
    queryFn: async ({ signal }) => {
      const response = await fetch("/api/watch-demo/home3", { cache: "no-store", signal });
      if (!response.ok) throw new Error("가상 데이터를 불러올 수 없습니다.");
      return response.json() as Promise<Data>;
    },
  });
  const reports = useQuery<ReportData>({
    queryKey: ["watch", "home3", "reports", access.scope],
    enabled: access.canRead,
    retry: false, refetchInterval: 30_000,
    queryFn: ({ signal }) => readWatch<ReportData>("/home3/reports", { signal }),
  });
  const data = source.isError ? undefined : source.data;
  const reportRows = reports.isError ? undefined : reports.data?.reports;
  const own = ROLE_AREA[role];
  const admin = role === "admin";
  const incidents = data?.incidents ?? [];
  const issues = incidents.filter((i) => {
    const area = AREAS.find((a) => a.key === i.domain)?.name;
    return admin ? tab === "전체" || area === tab : area === own;
  });
  const daily = reportRows?.find((r) => r.kind === "daily" && r.report_date === data?.report_date);
  const dailyStatus = access.isLoading ? "확인 중" : access.needsLogin ? "로그인 필요" : access.accountUnavailable ? "계정 확인 실패" : reports.isLoading ? "확인 중" : reports.isError ? "조회 실패" : !data?.report_date ? "기준 날짜 확인 필요" : daily ? REPORT_STATES[daily.status] ?? "상태 확인" : "조회 가능한 보고서 없음";
  const metric = (category: string, name: string, digits = 0) => {
    const m = data?.metrics.find((item) => item.category === category && item.metric_name === name);
    if (!m || m.status !== "available" || m.value === null || !Number.isFinite(Number(m.value))) return "—";
    return Number(m.value).toLocaleString("ko-KR", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  };
  const hours = Array.from({ length: 24 }, (_, hour) => ({ hour, count: data?.hourly.filter((h) => h.hour === hour && (h.category !== "audit" || admin || role === "security")).reduce((sum, h) => sum + h.count, 0) ?? 0 }));
  const max = Math.max(1, ...hours.map((h) => h.count));
  const sourceMessage = source.isLoading ? "가상 로그를 불러오고 있습니다." : source.isError ? "가상 로그를 불러오지 못했습니다." : "표시할 가상 데이터가 없습니다.";
  const pick = (r: Role) => { setRole(r); setTab(ROLE_AREA[r]); };

  return <>
    <PreviewBar>
      {ROLES.map((r) => <button key={r.v} type="button" aria-pressed={role === r.v} onClick={() => pick(r.v)} className={`rounded border px-3 py-1 ${role === r.v ? "border-(--wn-navy) bg-(--wn-navy) text-(--wn-cream)" : "border-(--wn-line) bg-white text-(--wn-ink)"}`}>{r.l}</button>)}
      <span>{localReadOnlyPreview ? "가상 보고서 · 로컬 테스트" : "(실제 보고서 조회 권한은 로그인 계정 기준)"}</span>
      {data?.report_date ? <span className="ml-auto">{data.report_date} KST · 로컬 가상 데이터</span> : null}
    </PreviewBar>
    {source.isError ? <div role="alert" className="mb-4 wn-card-surface border border-(--wn-line) bg-white p-3 text-sm">가상 로그를 불러오지 못했습니다. 로컬 DB와 서버를 확인해 주세요. <button type="button" onClick={() => { void source.refetch(); }} className="text-(--wn-navy) underline">다시 불러오기</button></div> : null}
    <div className="mb-4 grid gap-4 lg:grid-cols-3">
      <Card><h2 className="mb-2 text-base font-semibold">영역별 현황</h2><p className="mb-2 text-xs text-(--wn-muted)">{data?.report_date ? `${data.report_date} 가상 사건 기준` : sourceMessage}</p>
        {data?.report_date ? <ul className="space-y-2">{AREAS.map((area) => {
          const list = incidents.filter((i) => i.domain === area.key);
          const detail = admin || area.name === own;
          return <li key={area.key} className={`wn-card-surface border border-(--wn-line) p-2.5 ${own === area.name ? "ring-2 ring-(--wn-peri)" : ""}`}><div className="flex items-center justify-between"><h3 className="text-sm font-semibold">{area.name}</h3><Pill tone={list.some(active) ? "warn" : "mute"}>{list.length ? `사건 ${list.length}건` : "기록된 사건 없음"}</Pill></div><p className="mt-1.5 text-sm">진행 중 {list.filter(active).length}건 · 완료 {list.filter(done).length}건</p>{detail ? <p className="mt-1 text-xs text-(--wn-muted)">{area.key === "security" ? `로그인 실패 ${metric("application", "login_failure_count")}건` : area.key === "infrastructure" ? `관련 이벤트 ${metric("infrastructure", "event_count")}건` : `요청 ${metric("application", "request_count")}건`}</p> : <p className="mt-1 text-xs text-(--wn-muted)">다른 영역은 요약 표시</p>}</li>;
        })}</ul> : null}
      </Card>
      <Card><h2 className="mb-2 text-base font-semibold">오늘 현황</h2><ul className="space-y-2">
        <li className="wn-card-surface border border-(--wn-line) p-2.5"><p className="text-xs text-(--wn-muted)">기준일 일일 보고서</p><p className="mt-1 text-sm font-semibold">{dailyStatus}</p>{daily ? <p className="text-xs text-(--wn-muted)">{daily.title}</p> : null}</li>
        <li className="wn-card-surface border border-(--wn-line) p-2.5"><p className="text-xs text-(--wn-muted)">수집 상태</p><p className="mt-1 text-sm">{!data?.report_date ? sourceMessage : data.collections.length === 4 && data.collections.every((c) => c.status === "complete") ? "4개 영역 수집 완료" : "수집 상태 확인 필요"}</p><p className="mt-1 text-xs text-(--wn-muted)">서비스 · 인프라 · 보안 · 감사</p></li>
        <li className="wn-card-surface border border-(--wn-line) p-2.5"><p className="text-xs text-(--wn-muted)">진행 중인 사건</p><p className="mt-1 text-2xl font-bold tabular-nums">{data?.report_date ? incidents.filter(active).length : "—"}<span className="ml-1 text-sm font-medium text-(--wn-muted)">건</span></p><p className="text-xs text-(--wn-muted)">{data?.report_date ? `완료 ${incidents.filter(done).length}건` : "사건 현황 확인 필요"}</p></li>
      </ul></Card>
      <Card><h2 className="mb-2 text-base font-semibold">내가 할 일 <span className="text-xs font-normal text-(--wn-muted)">({ROLES.find((r) => r.v === role)?.l})</span></h2><p className="mb-2 text-xs text-(--wn-muted)">확인이 필요한 가상 사건과 조회 가능한 보고서</p><ul className="space-y-2">
        {!data?.report_date ? <li className="text-sm text-(--wn-muted)">{sourceMessage}</li> : issues.filter(active).length ? issues.filter(active).map((i) => <li key={i.incident_id} className="wn-card-surface border border-(--wn-line) p-2.5 text-sm"><p className="font-medium">{i.title}</p><p className="mt-1 text-xs text-(--wn-muted)">{i.incident_id} · {STATES[i.status] ?? i.status}</p></li>) : <li className="wn-card-surface border border-(--wn-line) p-2.5 text-sm">현재 표시 영역에 진행 중인 사건이 없습니다.</li>}
        <li className="wn-card-surface border border-(--wn-line) p-2.5 text-sm">{access.needsLogin ? "보고서 상태는 로그인 후 확인할 수 있습니다." : reports.isError ? "보고서 상태 조회 실패" : reportRows ? `조회 가능한 보고서 ${reportRows.length}건 · 승인 대기 ${reportRows.filter((r) => r.status === "approval_pending").length}건` : "보고서 상태 확인 중"}</li>
      </ul></Card>
    </div>
    <div className="mb-4 space-y-4">
      <Card><h2 className="mb-1 text-base font-semibold">보고서 진행 상태</h2><p className="mb-3 text-xs text-(--wn-muted)">{localReadOnlyPreview ? "로컬 보고서 DB · 가상 보고서" : "로컬 보고서 DB · 로그인 계정으로 조회 가능한 보고서"}</p>
        {access.isLoading ? <p role="status" className="text-sm text-(--wn-muted)">로그인 상태 확인 중</p> : access.needsLogin ? <div><p className="text-sm text-(--wn-muted)">보고서 상태는 로그인 후 확인할 수 있습니다. 역할 미리보기는 실제 권한과 별개입니다.</p><button type="button" onClick={() => openAuth("login")} className="mt-2 rounded border border-(--wn-line) px-3 py-1 text-sm">로그인</button></div> : access.accountUnavailable ? <p role="alert" className="text-sm">계정 정보를 확인할 수 없습니다.</p> : reports.isLoading ? <p role="status" className="text-sm">보고서 상태를 불러오고 있습니다.</p> : reports.isError ? <div role="alert" className="text-sm">보고서를 불러오지 못했습니다. <button type="button" onClick={() => { void reports.refetch(); }} className="text-(--wn-navy) underline">다시 불러오기</button></div> : !reportRows?.length ? <p className="text-sm text-(--wn-muted)">조회할 수 있는 보고서가 없습니다.</p> : <ul className="space-y-3">{reportRows.map((r) => {
          const cur = STEPS.indexOf(r.status);
          return <li key={r.report_no}><div className="flex flex-wrap items-center justify-between gap-1"><Link href={`/watch/reports/local/${encodeURIComponent(r.report_no)}`} className="text-sm font-medium text-(--wn-navy) underline-offset-2 hover:underline">{r.title}</Link><span className="text-xs text-(--wn-muted)">{r.kind === "daily" ? "일일" : "긴급"}{r.report_stage ? ` · ${REPORT_STAGES[r.report_stage] ?? r.report_stage}` : ""} · {r.report_no}-{String(r.revision_no).padStart(3, "0")}</span></div><ol className="mt-1.5 flex gap-1" aria-label={`${r.title} 진행 단계`}>{STEPS.map((s, i) => <li key={s} aria-current={i === cur ? "step" : undefined} className={`flex-1 rounded px-1 py-1 text-center text-[11px] ${cur < 0 ? "bg-(--wn-ink)/8 text-(--wn-muted)" : i < cur ? "bg-(--wn-peri)/30 text-(--wn-navy)" : i === cur ? "bg-(--wn-navy) font-medium text-(--wn-cream)" : "bg-(--wn-ink)/8 text-(--wn-muted)"}`}>{REPORT_STATES[s]}</li>)}</ol><p className={`mt-1 text-xs ${r.status === "rejected" ? "text-(--wn-danger)" : "text-(--wn-muted)"}`}>현재 상태: {r.status === "approval_pending" && r.pending_step ? `${r.pending_step}차 ` : ""}{REPORT_STATES[r.status] ?? "확인 필요"}</p></li>;
        })}</ul>}
      </Card>
      <Card><div className="mb-2 flex flex-wrap items-center justify-between gap-2"><h2 className="text-base font-semibold">최근 이슈</h2>{admin ? <div role="tablist" aria-label="영역" className="flex gap-1">{(["전체", "보안", "인프라", "서비스"] as const).map((t) => <button key={t} role="tab" type="button" aria-selected={tab === t} onClick={() => setTab(t)} className={`rounded border px-3 py-1 text-xs ${tab === t ? "border-(--wn-navy) bg-(--wn-navy) text-(--wn-cream)" : "border-(--wn-line) bg-white"}`}>{t}</button>)}</div> : <span className="text-xs text-(--wn-muted)">{own} 영역</span>}</div>
        {data?.report_date ? (
          <IncidentColumns incidents={issues.map(i => ({
            id: i.incident_id, title: i.title, detectedAt: i.detected_at,
            area: AREAS.find(a => a.key === i.domain)?.name ?? i.domain, status: STATES[i.status] ?? i.status,
            completed: done(i), meta: [i.severity, `연결된 이벤트 ${i.event_count}건`].filter(Boolean).join(" · "),
          }))} />
        ) : <p className="py-6 text-center text-sm text-(--wn-muted)">{sourceMessage}</p>}
      </Card>
    </div>
    <Card><h2 className="mb-2 text-base font-semibold">운영 지표</h2>{data?.report_date ? <><ul className="grid gap-x-8 gap-y-1 text-sm md:grid-cols-2 lg:grid-cols-3"><li className="flex justify-between"><span className="text-(--wn-muted)">요청 수</span><span>{metric("application", "request_count")}건</span></li><li className="flex justify-between"><span className="text-(--wn-muted)">5xx 비율</span><span>{metric("application", "http_5xx_rate", 2)}%</span></li>{admin || role === "security" ? <li className="flex justify-between"><span className="text-(--wn-muted)">로그인 실패</span><span>{metric("application", "login_failure_count")}건</span></li> : null}</ul><div role="img" aria-label="시간대별 가상 로그 기록 수" className="mt-3 flex h-24 items-end gap-0.5">{hours.map((h) => <div key={h.hour} title={`${h.hour}시 기록 ${h.count}건`} className="flex-1 rounded-t bg-(--wn-peri)" style={{ height: `${h.count ? Math.max(4, h.count / max * 100) : 0}%` }} />)}</div><p className="mt-1 text-[11px] text-(--wn-muted)">0~23시(KST), 시간대별 기록 수{admin || role === "security" ? "" : " · 감사 기록 제외"}</p></> : <p className="text-sm text-(--wn-muted)">{sourceMessage}</p>}</Card>
  </>;
}

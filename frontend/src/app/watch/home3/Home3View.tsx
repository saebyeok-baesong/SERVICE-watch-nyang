"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { Activity, ArrowRight, CheckCircle2, Database, FileText, RefreshCw, ShieldCheck } from "lucide-react";

import { useAuthDialog } from "@/meerkit";
import { localReadOnlyPreview, readWatch, useWatchReadAccess } from "../_components/readAccess";

import { IncidentColumns } from "../_components/IncidentColumns";
import { PreviewBar } from "../_components/PreviewBar";
import { useRole } from "../_components/Shell";
import { ROLES, ROLE_AREA, type Role } from "../_data";

type Collection = { category: string; status: string; service: string; last_received_at: string | null };
type Metric = { category: string; id: string; metric_name: string; value: string | number | null; unit: string; status: string; numerator: string | number | null; denominator: string | number | null };
type Incident = { incident_id: string; domain: string; title: string; severity: string | null; status: string; detected_at: string; resolved_at: string | null; impact_summary: string | null; event_count: number };
type Hourly = { hour: number; category: string; count: number };
type Report = { report_no: string; kind: "daily" | "incident"; report_date: string | null; revision_no: number; title: string; report_stage: "initial" | "progress" | "final" | null; status: string; pending_step: number | null; created_at: string };
type ReportData = { reports: Report[] };
type Data = { report_date: string | null; collections: Collection[]; metrics: Metric[]; incidents: Incident[]; hourly: Hourly[] };

const AREAS = [
  { key: "security", title: "보안", accent: "#b57342" },
  { key: "infrastructure", title: "인프라", accent: "#6576ab" },
  { key: "application", title: "서비스", accent: "#59917c" },
] as const;
const COL_LABEL: Record<string, string> = { application: "서비스", infrastructure: "인프라", security: "보안", audit: "감사" };
const STATE: Record<string, string> = { investigating: "조사 중", mitigating: "조치 중", resolved: "복구 완료", closed: "종결", unknown: "확인 필요" };
const COLL_STATE: Record<string, string> = { complete: "수집 완료", partial: "일부 수집", missing: "수집 누락", not_operating: "비가동", unknown: "확인 불가" };
const REPORT_STATE: Record<string, string> = { draft: "초안 작성 중", completed: "작성 완료", approval_pending: "승인 대기", approved: "승인", rejected: "반려", delivered: "전달 완료" };
const REPORT_STAGE: Record<string, string> = { initial: "1보", progress: "경과보", final: "최종보" };
const scopeFor: Record<string, string | null> = { security: "security", infra: "infrastructure", service: "application", admin: null };

function timeKst(iso: string | null) {
  if (!iso) return "—";
  const d = new Date(iso);
  return new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(d);
}
function numberOf(metric?: Metric, decimals = 0) {
  if (!metric || metric.status !== "available" || metric.value === null) return "—";
  const value = Number(metric.value);
  return Number.isFinite(value) ? value.toLocaleString("ko-KR", { minimumFractionDigits: decimals, maximumFractionDigits: decimals }) : "—";
}
const surface = "wn-card-surface border border-[#e9e0d5] bg-white";

export function Home3View() {
  const { role, setRole } = useRole();
  const access = useWatchReadAccess();
  const openAuth = useAuthDialog((state) => state.openDialog);
  const reports = useQuery<ReportData>({
    queryKey: ["watch", "home3", "reports", access.scope],
    enabled: access.canRead,
    retry: false,
    refetchInterval: 30_000,
    queryFn: ({ signal }) => readWatch<ReportData>("/home3/reports", { signal }),
  });
  const { data, isLoading: loading, isError: error, refetch } = useQuery<Data>({
    queryKey: ["watch", "home3", "local-demo"],
    retry: false,
    queryFn: async ({ signal }) => {
      const response = await fetch("/api/watch-demo/home3", { cache: "no-store", signal });
      if (!response.ok) throw new Error("가상 데이터를 불러올 수 없습니다.");
      return response.json() as Promise<Data>;
    },
  });

  const own = scopeFor[role];
  const admin = role === "admin";
  const visible = data?.incidents.filter((item) => admin || item.domain === own) ?? [];
  const active = data?.incidents.filter((item) => item.status === "investigating" || item.status === "mitigating").length ?? 0;
  const resolved = data?.incidents.filter((item) => item.status === "resolved" || item.status === "closed").length ?? 0;
  const metric = (category: string, name: string) => data?.metrics.find((m) => m.category === category && m.metric_name === name);
  const statusAll = data?.collections.length === 4 && data.collections.every((c) => c.status === "complete");
  const maxCount = Math.max(1, ...(data?.hourly.map((h) => h.count) ?? []));
  const canShowReports = access.canRead;
  const dailyReport = canShowReports && !reports.isError ? reports.data?.reports.find((r) => r.kind === "daily" && r.report_date === data?.report_date) : undefined;
  const dailyStatus = access.isLoading ? "확인 중" : access.needsLogin ? "로그인 필요" : access.accountUnavailable ? "계정 확인 실패" : reports.isLoading ? "확인 중" : reports.isError ? "조회 실패" : dailyReport ? REPORT_STATE[dailyReport.status] ?? "상태 확인" : "보고서 없음";

  return (
    <div className="mx-auto max-w-[1500px] pb-10">
      <PreviewBar label="역할 미리보기" className="mb-5">
        {ROLES.map((r) => <button key={r.v} type="button" aria-pressed={role === r.v} onClick={() => setRole(r.v as Role)} className={`rounded-md border px-3 py-1.5 font-medium transition-colors ${role === r.v ? "border-(--wn-navy) bg-(--wn-navy) text-white" : "border-(--wn-line) bg-white text-(--wn-ink) hover:bg-(--wn-cream)"}`}>{r.l}</button>)}
        <div className="ml-auto flex gap-3"><Link href="/watch" className="underline underline-offset-4">홈1</Link><Link href="/watch/home2" className="underline underline-offset-4">홈2</Link></div>
      </PreviewBar>

      {loading ? <div role="status" className={`${surface} p-8 text-sm text-(--wn-muted)`}>로컬 가상 데이터를 불러오고 있습니다.</div> : null}
      {error ? <div role="alert" className={`${surface} p-6`}><p className="font-semibold">가상 데이터를 불러오지 못했습니다.</p><p className="mt-1 text-sm text-(--wn-muted)">로컬 백엔드와 가상 데이터 DB가 실행 중인지 확인해 주세요. 데이터가 없다는 뜻은 아닙니다.</p><button type="button" onClick={() => { void refetch(); }} className="mt-3 rounded-md border border-(--wn-line) px-3 py-2 text-sm"><RefreshCw className="mr-2 inline size-4" />다시 불러오기</button></div> : null}
      {!loading && data && !data.report_date ? <div className={`${surface} p-6 text-sm text-(--wn-muted)`}>표시할 가상 집계 데이터가 없습니다.</div> : null}
      {!loading && data?.report_date ? <>
        <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
          <div><p className="text-xs font-semibold tracking-[.14em] text-[#817a72]">DAILY OVERVIEW</p><h2 className="mt-1 text-2xl font-semibold tracking-tight text-(--wn-ink)">{data.report_date} 운영 현황</h2><p className="mt-1 text-sm text-(--wn-muted)">한국 시간 00:00–24:00 · 저장된 가상 데이터 기준</p></div>
          <span className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-medium ${statusAll ? "bg-[#e8f2ec] text-[#2f7656]" : "bg-[#fff0dd] text-[#8d5d20]"}`}><span className={`size-1.5 rounded-full ${statusAll ? "bg-[#38865f]" : "bg-[#c68a35]"}`} />{statusAll ? "4개 영역 수집 완료" : "수집 상태 확인 필요"}</span>
        </div>

        <div className="mb-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <Stat icon={<Activity className="size-4" />} label="전체 요청" value={numberOf(metric("application", "request_count"))} unit="건" detail="가상 요청 로그 기준" />
          <Stat icon={<ShieldCheck className="size-4" />} label="진행 중인 사건" value={String(active)} unit="건" detail={`완료 ${resolved}건`} />
          <Stat icon={<Database className="size-4" />} label="서버 오류율" value={numberOf(metric("application", "http_5xx_rate"), 2)} unit="%" detail={`${numberOf(metric("application", "http_5xx_count"))}건 / ${numberOf(metric("application", "request_count"))}건`} />
          <Stat icon={<FileText className="size-4" />} label="일일 보고서" value={dailyStatus} unit="" detail={dailyReport ? `${dailyReport.report_no}-${String(dailyReport.revision_no).padStart(3, "0")}` : localReadOnlyPreview ? "해당 날짜 · 가상 보고서" : "해당 날짜 · 조회 권한 범위"} small />
        </div>

        <div className="mb-5 grid items-start gap-4 xl:grid-cols-[minmax(0,1.45fr)_minmax(300px,1fr)]">
          <section className={`${surface} p-5 sm:p-6`}>
            <div className="flex flex-wrap items-start justify-between gap-2"><div><h3 className="text-base font-semibold">영역별 상황</h3><p className="mt-1 text-xs text-(--wn-muted)">{admin ? "전체 영역의 가상 사건" : `${ROLE_AREA[role]} 영역 상세 · 다른 영역은 요약`}</p></div><span className="text-xs text-(--wn-muted)">사건 기준</span></div>
            <div className="mt-5 grid gap-3 md:grid-cols-3">
              {AREAS.map((area) => {
                const list = data.incidents.filter((i) => i.domain === area.key);
                const detail = admin || own === area.key;
                const m = area.key === "security" ? metric("application", "login_failure_count") : area.key === "infrastructure" ? metric("infrastructure", "event_count") : metric("application", "request_count");
                const headline = area.key === "security" ? "로그인 실패" : area.key === "infrastructure" ? "관련 이벤트" : "전체 요청";
                return <article key={area.key} className={`wn-card-surface border p-4 ${detail ? "border-[#d6cbd0] bg-[#fdfaf6]" : "border-[#eee7de] bg-white"}`}>
                  <div className="flex items-center gap-2"><span className="size-2 rounded-full" style={{ backgroundColor: area.accent }} /><h4 className="text-sm font-semibold">{area.title}</h4>{own === area.key ? <span className="ml-auto text-[11px] text-(--wn-muted)">내 영역</span> : null}</div>
                  <p className="mt-4 text-2xl font-semibold tabular-nums">{list.length}<span className="ml-1 text-xs font-normal text-(--wn-muted)">사건</span></p>
                  <p className="mt-1 text-xs text-(--wn-muted)">진행 중 {list.filter((i) => i.status === "investigating" || i.status === "mitigating").length} · 완료 {list.filter((i) => i.status === "resolved" || i.status === "closed").length}</p>
                  {detail ? <div className="mt-4 border-t border-[#eee6db] pt-3"><p className="text-xs text-(--wn-muted)">{headline}</p><p className="mt-1 text-sm font-semibold tabular-nums">{numberOf(m)}{m?.status === "available" ? "건" : ""}</p></div> : <p className="mt-4 border-t border-[#eee6db] pt-3 text-xs text-(--wn-muted)">요약만 표시</p>}
                </article>;
              })}
            </div>
          </section>

          <section className={`${surface} p-5 sm:p-6`}>
            <div className="flex items-center justify-between"><div><h3 className="text-base font-semibold">수집 현황</h3><p className="mt-1 text-xs text-(--wn-muted)">마지막 수신 · 한국 시간</p></div><Database className="size-4 text-(--wn-muted)" aria-hidden /></div>
            <ul className="mt-4 divide-y divide-[#f0eae3]">
              {data.collections.filter((c) => c.category !== "audit" || admin || role === "security").map((c) => <li key={c.category} className="flex items-center gap-3 py-3 text-sm"><span className="w-14 font-medium">{COL_LABEL[c.category] ?? c.category}</span><span className={`text-xs ${c.status === "complete" ? "text-[#2f7656]" : "text-[#a8671a]"}`}>{COLL_STATE[c.status] ?? "확인 필요"}</span><span className="ml-auto text-xs tabular-nums text-(--wn-muted)">{timeKst(c.last_received_at)}</span></li>)}
            </ul>
            <p className="mt-2 text-xs leading-relaxed text-(--wn-muted)">수신 시각과 수집 상태는 가상 데이터입니다.</p>
          </section>
        </div>

        <div className="space-y-4">
          <section className={`${surface} p-5 sm:p-6`}>
            <div className="flex items-start justify-between"><div><h3 className="text-base font-semibold">최근 사건</h3><p className="mt-1 text-xs text-(--wn-muted)">{admin ? "전체 영역" : `${ROLE_AREA[role]} 영역`} · 탐지 시각 순</p></div><span className="rounded-full bg-[#f4eee7] px-2.5 py-1 text-xs text-(--wn-muted)">{visible.length}건</span></div>
            <div className="mt-4">
              <IncidentColumns incidents={visible.map(i => ({
                id: i.incident_id, title: i.title, detectedAt: i.detected_at,
                area: COL_LABEL[i.domain] ?? i.domain, status: STATE[i.status] ?? "확인 필요",
                completed: i.status === "resolved" || i.status === "closed",
                meta: [i.severity, `근거 이벤트 ${i.event_count}건`].filter(Boolean).join(" · "),
                detail: i.impact_summary ?? "영향 확인 중",
              }))} />
            </div>
          </section>

          <div className="space-y-4">
            <section className={`${surface} p-5 sm:p-6`}><div className="flex items-center justify-between"><div><h3 className="text-base font-semibold">시간대별 기록</h3><p className="mt-1 text-xs text-(--wn-muted)">로그와 탐지 이벤트 · KST</p></div><Activity className="size-4 text-(--wn-muted)" aria-hidden /></div>
              <ul className="mt-4 space-y-3">{data.hourly.filter((h) => h.category !== "audit" || admin || role === "security").map((h) => <li key={`${h.hour}-${h.category}`} className="flex items-center gap-2 text-xs"><span className="w-9 tabular-nums text-(--wn-muted)">{String(h.hour).padStart(2, "0")}시</span><span className="w-12">{COL_LABEL[h.category] ?? h.category}</span><span className="h-1.5 flex-1 overflow-hidden rounded-full bg-[#f0eae4]"><span className="block h-full rounded-full bg-[#7986b2]" style={{ width: `${h.count / maxCount * 100}%` }} /></span><span className="w-8 text-right tabular-nums">{h.count}건</span></li>)}</ul>
            </section>

          </div>
        </div>
      </> : null}
      <section className={`${surface} mt-4 p-5 sm:p-6`} aria-label="보고서 진행 상태">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div><div className="flex items-center gap-2"><CheckCircle2 className="size-4 text-[#849489]" /><h3 className="text-base font-semibold">보고서 진행 상태</h3></div><p className="mt-1 text-xs text-(--wn-muted)">{localReadOnlyPreview ? "로컬 보고서 DB · 가상 보고서" : "로컬 보고서 DB · 로그인 계정의 조회 범위"}</p></div>
          {canShowReports && reports.data ? <span className="text-xs text-(--wn-muted)">{reports.data.reports.length}건</span> : null}
        </div>
        {access.isLoading ? <p className="mt-4 text-sm text-(--wn-muted)">로그인 상태를 확인하고 있습니다.</p> : access.needsLogin ? <div className="mt-4"><p className="text-sm text-(--wn-muted)">보고서 상태는 로그인 후 확인할 수 있습니다. 위의 역할 미리보기와 실제 권한은 별개입니다.</p><button type="button" onClick={() => openAuth("login")} className="mt-3 rounded-md border border-(--wn-line) px-3 py-1.5 text-sm font-medium text-(--wn-navy)">로그인</button></div> : access.accountUnavailable ? <p role="alert" className="mt-4 text-sm text-(--wn-danger)">계정 정보를 확인할 수 없습니다. 다시 로그인해 주세요.</p> : reports.isLoading ? <p role="status" className="mt-4 text-sm text-(--wn-muted)">보고서 상태를 불러오고 있습니다.</p> : reports.isError ? <div role="alert" className="mt-4"><p className="text-sm text-(--wn-danger)">보고서 상태를 불러오지 못했습니다. 데이터가 없다는 뜻은 아닙니다.</p><button type="button" onClick={() => { void reports.refetch(); }} className="mt-2 text-sm text-(--wn-navy) underline">다시 불러오기</button></div> : !reports.data?.reports.length ? <p className="mt-4 text-sm text-(--wn-muted)">조회할 수 있는 보고서가 없습니다.</p> : <ul className="mt-3 divide-y divide-[#f0eae3]">{reports.data.reports.map((report) => <li key={report.report_no} className="flex flex-wrap items-center justify-between gap-3 py-3"><div className="min-w-0"><Link href={`/watch/reports/local/${encodeURIComponent(report.report_no)}`} className="text-sm font-medium text-(--wn-navy) underline-offset-4 hover:underline">{report.title}</Link><p className="mt-1 text-xs text-(--wn-muted)">{report.kind === "daily" ? "일일" : "긴급"}{report.report_stage ? ` · ${REPORT_STAGE[report.report_stage] ?? report.report_stage}` : ""} · {report.report_no}-{String(report.revision_no).padStart(3, "0")}</p></div><span className={`text-sm font-semibold ${report.status === "rejected" ? "text-(--wn-danger)" : report.status === "delivered" ? "text-(--wn-ok)" : "text-(--wn-navy)"}`}>{report.status === "approval_pending" && report.pending_step ? `${report.pending_step}차 ` : ""}{REPORT_STATE[report.status] ?? "상태 확인"}</span></li>)}</ul>}
        <p className="mt-3 text-xs text-(--wn-muted)">보고서를 선택하면 로컬 DB 본문과 근거를 볼 수 있습니다. 승인·발송은 아직 연결되지 않았습니다.</p>
        <Link href="/watch/reports" className="mt-2 inline-flex items-center gap-1 text-xs font-medium text-(--wn-navy) underline-offset-4 hover:underline">기존 보고서 화면 예시 <ArrowRight className="size-3.5" /></Link>
      </section>
    </div>
  );
}

function Stat({ icon, label, value, unit, detail, small = false }: { icon: React.ReactNode; label: string; value: string; unit: string; detail: string; small?: boolean }) {
  return <article className={`${surface} p-4 sm:p-5`}><div className="flex items-center justify-between text-(--wn-muted)"><p className="text-xs font-medium">{label}</p>{icon}</div><p className={`mt-3 font-semibold tabular-nums text-(--wn-ink) ${small ? "text-2xl" : "text-3xl"}`}>{value}<span className="ml-1 text-sm font-normal text-(--wn-muted)">{unit}</span></p><p className="mt-1.5 text-xs text-(--wn-muted)">{detail}</p></article>;
}

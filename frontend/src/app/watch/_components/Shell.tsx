"use client";

import Image from "next/image";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useState } from "react";

import { WatchLogin } from "@/app/login/view";
import { LoadingState, useAuth, useLogout } from "@/meerkit";

import { REPORTS, REPORT_DATE, STATUS_COLOR, STATUS_LABEL, URGENT_DRAFT, docNo, type ReportStatus, type Role } from "../_data";
import { useHomeCollectionOverview } from "../homeData";

import "../watch.css";

const NAV = [
  { href: "/watch", label: "종합 현황", match: (p: string) => p === "/watch" || p.startsWith("/watch/incidents/") },
  { href: "/watch/logs", label: "로그", match: (p: string) => p === "/watch/logs" || p.startsWith("/watch/logs/") },
  { href: "/watch/reports", label: "보고서", match: (p: string) => p.startsWith("/watch/reports") },
  { href: "/watch/settings", label: "설정", match: (p: string) => p.startsWith("/watch/settings"), adminOnly: true },
];

const RoleCtx = createContext<{ role: Role }>({ role: "service" });
export const useRole = () => useContext(RoleCtx);

// 보고서 상세에서 승인·반려하면 헤더의 상태값도 바로 바뀌도록, 상세 화면이 지금 상태를 알려 주는 통로
type PubStatus = { path: string; value: ReportStatus; note?: string; step?: number; version?: number };
const StatusCtx = createContext<{ status: PubStatus | null; setStatus: (s: PubStatus | null) => void }>({ status: null, setStatus: () => {} });
// note: 로그인한 사람 입장의 한마디(예: 내 차례, 승인 요청 필요)
// step: 여러 단계 승인에서 지금이 몇 차인지 (승인 대기일 때만)
export function usePublishReportStatus(value: ReportStatus, note?: string, step?: number, version?: number) {
  const { setStatus } = useContext(StatusCtx);
  const pathname = usePathname();
  useEffect(() => {
    setStatus({ path: pathname, value, note, step, version });
    return () => setStatus(null);
  }, [pathname, value, note, step, version, setStatus]);
}

// 메뉴 화면(홈·로그·보고서·설정)은 제목을 헤더 왼쪽에 둔다
const HEADER_TITLES: Record<string, { title: string; sub: string }> = {
  "/watch/home2": { title: "홈2", sub: `${REPORT_DATE} (KST) · 대시보드 구성안 시안` },
  "/watch/logs": { title: "로그", sub: "시각은 한국 시간으로 표시" },
  "/watch/reports": { title: "보고서", sub: "승인된 보고서만 전달됩니다" },
  "/watch/settings": { title: "설정", sub: "관리자만 볼 수 있습니다. 바꾼 내용은 모두 기록에 남습니다" },
};

// 보고서 상세 화면은 종류별로 제목을 하나로 통일하고("○○ 상세 조회"), 번호·기간과 상태값을 옆에 둔다
const KIND_NAME: Record<string, string> = { 일일: "일일 종합 보고서", 긴급: "긴급 장애 조치 보고서" };


function reportHeader(pathname: string): { title: string; sub: string; status: ReportStatus | null; step?: number; doc?: { id: string; version: number; rest: string } } | null {
  const m = pathname.match(/^\/watch\/reports\/([^/]+)(\/read)?$/);
  if (!m) return null;
  const row = REPORTS.find((r) => r.report_id === decodeURIComponent(m[1]));
  if (!row) return { title: "보고서 상세 조회", sub: "보고서를 찾을 수 없습니다", status: null };
  const stage = row.report_id === URGENT_DRAFT.id ? ` · ${URGENT_DRAFT.stage}` : "";
  return { title: `${KIND_NAME[row.kind] ?? "보고서"} 상세 조회`, sub: `${docNo(row.report_id, row.version)} · ${row.period}${stage}`, status: row.status, step: row.step, doc: { id: row.report_id, version: row.version, rest: ` · ${row.period}${stage}` } };
}

function HeaderBar({ name }: { name: string }) {
  const router = useRouter();
  const pathname = usePathname();
  const logout = useLogout();
  const { status: published } = useContext(StatusCtx);
  const collection = useHomeCollectionOverview(pathname === "/watch");
  const basisDay = collection.data?.basis_date;
  const basisLabel = basisDay ? `집계 기준일 ${basisDay} (KST)` : collection.isPending
    ? "집계 기준일 확인 중" : collection.isError ? "집계 기준일 확인 실패" : "조회 완료된 데이터 없음";
  const head: { title: string; sub: string; status?: ReportStatus | null; step?: number; doc?: { id: string; version: number; rest: string } } | null = pathname === "/watch"
    ? { title: "종합 현황", sub: basisLabel }
    : pathname.startsWith("/watch/incidents/") ? { title: "사건·장애 상세", sub: "시각은 한국 시간으로 표시" }
    : HEADER_TITLES[pathname] ?? reportHeader(pathname);
  // 상세 화면이 알려 준 현재 상태(승인·반려 직후)가 있으면 그것을, 없으면 목록의 상태를 쓴다
  const mine = published?.path === pathname ? published : null;
  const status = mine ? mine.value : (head?.status ?? null);
  return (
    <div className="mb-4 flex items-center gap-3 border-b border-(--wn-line) pb-2 text-sm">
      {head ? (
        <div className="flex min-w-0 flex-wrap items-baseline gap-x-2">
          <h1 className="text-xl font-bold">{head.title}</h1>
          <span className="text-sm text-(--wn-muted)">{head.doc && mine?.version !== undefined ? `${docNo(head.doc.id, mine.version)}${head.doc.rest}` : head.sub}</span>
          {status ? (
            <span className={`text-sm font-bold ${STATUS_COLOR[status]}`} aria-label="보고서 상태">
              {mine?.step && status === "승인 대기" ? `${mine.step}차 ` : !mine && head?.step && status === "승인 대기" ? `${head.step}차 ` : ""}
              {STATUS_LABEL[status]}
              {mine?.note ? ` · ${mine.note}` : ""}
            </span>
          ) : null}
        </div>
      ) : null}
      <div className="ml-auto flex shrink-0 items-center gap-3 whitespace-nowrap">
        <span className="font-medium" aria-label="로그인한 사용자">{name}</span>
        <button
          type="button"
          disabled={logout.isPending}
          onClick={() => logout.mutate(undefined, { onSettled: () => router.push("/") })}
          className="rounded border border-(--wn-line) bg-white px-3 py-1 text-xs hover:bg-(--wn-cream)"
        >
          로그아웃
        </button>
      </div>
    </div>
  );
}

export function Shell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { user, isAuthenticated, isAdmin, isLoading } = useAuth();
  const [status, setStatus] = useState<PubStatus | null>(null);
  const logout = useLogout();
  if (isLoading) return <LoadingState fullPage label="로그인과 권한을 확인하고 있습니다." />;
  if (!isAuthenticated) return <WatchLogin />;
  if (!user) {
    return (
      <main className="wn-root flex min-h-screen flex-col items-center justify-center gap-4">
        <p role="alert">계정 권한을 확인할 수 없습니다.</p>
        <button onClick={() => window.location.reload()}>다시 확인</button>
        <button disabled={logout.isPending} onClick={() => logout.mutate()}>로그아웃</button>
      </main>
    );
  }
  const security = user.roles.some(({ name }) => name === "WATCH_SECURITY");
  const infra = user.roles.some(({ name }) => name === "WATCH_INFRA");
  const canReadLogs = isAdmin || security || infra;
  const role: Role = isAdmin ? "admin" : security ? "security" : infra ? "infra" : "service";
  const denied = (pathname.startsWith("/watch/settings") && !isAdmin)
    || ((pathname.startsWith("/watch/logs") || pathname.startsWith("/watch/home")) && !canReadLogs)
    || (pathname.startsWith("/watch/incidents/") && !isAdmin && !(
      (security && pathname.startsWith("/watch/incidents/SEC-"))
      || (infra && /^\/watch\/incidents\/(INC|INF)-/.test(pathname))
    ));
  return (
    <RoleCtx.Provider value={{ role }} key={user.id}>
    <StatusCtx.Provider value={{ status, setStatus }}>
    <div className="wn-root md:flex">
      <aside className="bg-(--wn-ink) text-(--wn-cream) md:sticky md:top-0 md:flex md:h-screen md:w-56 md:shrink-0 md:flex-col">
        <div className="flex flex-col items-center px-4 py-4 text-center md:py-6">
          <div className="flex items-center gap-3">
            <Image src="/watch/bamnyangi.png" alt="밤냥이" width={72} height={51} priority className="h-auto w-14 md:w-20" />
            <p className="text-lg font-bold leading-none">와치냥</p>
          </div>
          <p className="mt-1 text-xs text-(--wn-peri)">밤새 지켜보고, 아침에 보고서 한 장</p>
        </div>
        <nav aria-label="주 메뉴" className="flex flex-wrap gap-1 px-3 pb-3 md:flex-col md:flex-nowrap md:pb-0">
          {NAV.filter((n) => n.href === "/watch/logs" ? canReadLogs : !("adminOnly" in n && n.adminOnly) || isAdmin).map((n) => {
            const active = n.match(pathname);
            return (
              <Link
                key={n.href}
                href={n.href}
                aria-current={active ? "page" : undefined}
                className={`rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                  active ? "bg-(--wn-navy) text-(--wn-cream)" : "text-(--wn-cream)/70 hover:bg-(--wn-navy)/60 hover:text-(--wn-cream)"
                }`}
              >
                {n.label}
              </Link>
            );
          })}
        </nav>
      </aside>
      <main className="min-w-0 flex-1 px-4 py-6 md:px-8">
        <HeaderBar name={user.name || user.user_id} />
        {denied ? (
          <Card>
            <p role="alert">이 화면을 볼 권한이 없습니다.</p>
            <Link href="/watch" className="mt-3 inline-block underline">종합 현황으로 돌아가기</Link>
          </Card>
        ) : children}
      </main>
    </div>
    </StatusCtx.Provider>
    </RoleCtx.Provider>
  );
}

export function PageTitle({ title, sub }: { title: string; sub?: string }) {
  return (
    <header className="mb-5">
      <h1 className="text-xl font-bold">{title}</h1>
      {sub ? <p className="mt-1 text-sm text-(--wn-muted)">{sub}</p> : null}
    </header>
  );
}

export function Card({ children, className = "" }: { children: React.ReactNode; className?: string }) {
  return <section className={`wn-card-surface border border-(--wn-line) bg-(--wn-card) p-4 ${className}`}>{children}</section>;
}

const TEXT: Record<string, string> = { danger: "text-(--wn-danger)", warn: "text-(--wn-warn)", ok: "text-(--wn-ok)", info: "text-(--wn-navy)", mute: "text-(--wn-muted)" };
const DOT: Record<string, string> = { danger: "bg-(--wn-danger)", warn: "bg-(--wn-warn)", ok: "bg-(--wn-ok)", info: "bg-(--wn-peri)", mute: "bg-(--wn-muted)/60" };

export function Pill({ tone = "mute", children }: { tone?: "danger" | "warn" | "ok" | "info" | "mute"; children: React.ReactNode }) {
  return <span className={`inline-flex items-center gap-1 whitespace-nowrap text-xs font-medium ${TEXT[tone]}`}><span aria-hidden className={`size-1.5 rounded-full ${DOT[tone]}`} />{children}</span>;
}

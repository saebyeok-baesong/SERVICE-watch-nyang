"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { useAuthDialog } from "@/meerkit";
import { PreviewBar } from "../_components/PreviewBar";
import { localReadOnlyPreview, readWatch, useWatchReadAccess } from "../_components/readAccess";
import { Card, Pill, useRole } from "../_components/Shell";
import { ROLES, kst, type Role } from "../_data";
import { localLogsHref, type LogArea } from "./paths";

type LocalLog = {
  event_id: string;
  occurred_at: string;
  service_id: string;
  event_name: string;
  level: string;
  area: Exclude<LogArea, "all">;
  incident_ids: string[];
  recorded_at: string;
};

type LocalLogPage = {
  items: LocalLog[];
  incidents: { incident_id: string; event_count: number }[];
  total: number;
  page_size: number;
};

const TEAM_AREAS = ["infrastructure", "security"] as const;
const AREAS = ["all", ...TEAM_AREAS] as const;
const LOG_ROLE_CODES = {
  infrastructure: "WATCH_INFRA",
  security: "WATCH_SECURITY",
} as const;
const areaLabel: Record<LogArea, string> = { all: "전체", infrastructure: "인프라", security: "보안" };
const previewRoleArea: Record<Role, LogArea> = { security: "security", infra: "infrastructure", admin: "all", service: "all" };
const logPreviewRoles = ROLES.filter((option) => option.v !== "service");
const LEVELS = ["DEBUG", "INFO", "WARN", "ERROR", "FATAL"];
const emptySearch = { q: "", level: "", startDate: "", endDate: "" };
const fieldClass = "mt-1 block w-full rounded border border-(--wn-line) bg-white px-3 py-1.5 text-sm text-(--wn-ink)";
const buttonClass = "rounded border border-(--wn-line) px-3 py-1.5 text-sm text-(--wn-navy) disabled:opacity-40";

function severityTone(level: string) {
  if (level === "ERROR" || level === "FATAL") return "danger";
  return level === "WARN" ? "warn" : "mute";
}

export function LocalSecurityLogsView() {
  const params = useSearchParams();
  const { role, setRole } = useRole();
  const access = useWatchReadAccess();
  const accountAreas = TEAM_AREAS
    .filter((option) => access.user?.roles.some(({ name }) => name === LOG_ROLE_CODES[option]));
  const availableAreas: readonly LogArea[] = localReadOnlyPreview || access.isAdmin || accountAreas.length === 2
    ? AREAS
    : accountAreas;
  const incident = params.get("incident") || undefined;
  const areaParam = params.get("area");
  const chosenArea = availableAreas.find((option) => option === areaParam);
  const defaultArea = localReadOnlyPreview ? previewRoleArea[role] : availableAreas[0] ?? "all";
  const area = chosenArea ?? (incident && availableAreas.includes("all") ? "all" : defaultArea);
  const scope = localLogsHref(incident, area);
  const canRead = access.canRead && availableAreas.length > 0;
  const openAuth = useAuthDialog((s) => s.openDialog);
  const router = useRouter();
  const [draft, setDraft] = useState(emptySearch);
  const [customPeriod, setCustomPeriod] = useState(false);
  const [filters, setFilters] = useState(emptySearch);
  const [pagination, setPagination] = useState({ scope, page: 1 });
  const page = pagination.scope === scope ? pagination.page : 1;
  const [selected, setSelected] = useState<string | null>(null);
  const detailTrigger = useRef<HTMLButtonElement>(null);

  const logs = useQuery({
    queryKey: ["watch", "local-logs", access.scope, area, incident, filters, page],
    enabled: canRead,
    retry: false,
    queryFn: ({ signal }) => readWatch<LocalLogPage>("/logs", {
      signal,
      params: {
        area,
        incident,
        page,
        q: filters.q || undefined,
        level: filters.level || undefined,
        start_date: filters.startDate || undefined,
        end_date: filters.endDate || undefined,
      },
    }),
  });

  if (access.isLoading) return <Card><p role="status">로그인 상태를 확인하고 있습니다.</p></Card>;
  if (access.needsLogin) {
    return (
      <Card>
        <p>로그를 보려면 로그인해 주세요.</p>
        <button type="button" onClick={() => openAuth("login")} className={`mt-3 ${buttonClass}`}>로그인</button>
      </Card>
    );
  }
  if (!canRead) return <Card><p>{access.accountUnavailable ? "계정 정보를 확인하지 못했습니다." : "이 계정에는 로그 조회 권한이 없습니다."}</p></Card>;

  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSelected(null);
    setPagination({ scope, page: 1 });
    setFilters({
      q: draft.q.trim(),
      level: draft.level,
      startDate: customPeriod ? draft.startDate : "",
      endDate: customPeriod ? draft.endDate : "",
    });
  }

  function resetSearch() {
    setDraft(emptySearch);
    setCustomPeriod(false);
    setFilters(emptySearch);
    setPagination({ scope, page: 1 });
    setSelected(null);
  }

  function changeArea(nextArea: LogArea) {
    if (nextArea === area) return;
    setSelected(null);
    setPagination({ scope: localLogsHref(undefined, nextArea), page: 1 });
    router.push(localLogsHref(undefined, nextArea), { scroll: false });
  }

  function changePreviewRole(nextRole: Role) {
    setRole(nextRole);
    setSelected(null);
    setPagination({ scope: localLogsHref(undefined, previewRoleArea[nextRole]), page: 1 });
    if (incident || areaParam !== null) router.replace(localLogsHref(), { scroll: false });
  }

  function changePage(page: number) {
    setSelected(null);
    setPagination({ scope, page });
  }

  function closeDetail() {
    setSelected(null);
    detailTrigger.current?.focus();
  }

  const data = logs.isError ? undefined : logs.data;
  const current = data?.items.find((item) => `${item.area}:${item.event_id}` === selected);
  const knownIncident = data?.incidents.some((item) => item.incident_id === incident);
  const totalPages = Math.max(1, Math.ceil((data?.total ?? 0) / (data?.page_size ?? 1)));

  return (
    <>
      {localReadOnlyPreview ? (
        <PreviewBar label="역할 미리보기">
          <div role="group" aria-label="로그 역할 미리보기" className="flex flex-wrap gap-1.5">
            {logPreviewRoles.map((option) => (
              <button key={option.v} type="button" aria-pressed={role === option.v}
                onClick={() => changePreviewRole(option.v)}
                className={`rounded border px-3 py-1 ${role === option.v ? "border-(--wn-navy) bg-(--wn-navy) text-(--wn-cream)" : "border-(--wn-line) bg-white text-(--wn-ink)"}`}>
                {option.l}
              </button>
            ))}
          </div>
        </PreviewBar>
      ) : null}
      <Card className="mb-4">
        <form onSubmit={search} className="flex flex-wrap items-end gap-3">
          <fieldset className="w-full min-w-0">
            <legend className="mb-1 text-xs text-(--wn-muted)">조회 영역</legend>
            <div className="wn-card-surface inline-flex flex-wrap gap-1 border border-(--wn-line) bg-(--wn-cream)/60 p-1">
              {availableAreas.map((option) => (
                <label key={option} className="relative">
                  <input className="peer sr-only" type="radio" name="log-area" value={option} checked={area === option} onChange={() => changeArea(option)} />
                  <span className="wn-card-surface block px-3 py-1.5 text-center text-sm font-medium text-(--wn-ink) peer-checked:bg-(--wn-navy) peer-checked:font-semibold peer-checked:text-white peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-(--wn-peri)">
                    {areaLabel[option]}
                  </span>
                </label>
              ))}
            </div>
          </fieldset>
          <label className="text-xs text-(--wn-muted)">
            발생 기간 (KST)
            <select value={customPeriod ? "custom" : "all"} onChange={(event) => setCustomPeriod(event.target.value === "custom")} className={fieldClass}>
              <option value="all">전체 기간</option>
              <option value="custom">직접 선택</option>
            </select>
          </label>
          {customPeriod ? (
            <fieldset className="flex min-w-0 flex-wrap items-end gap-2">
              <legend className="sr-only">발생 날짜 범위</legend>
              <label className="text-xs text-(--wn-muted)">
                시작일
                <input type="date" required value={draft.startDate} max={draft.endDate || undefined} onChange={(event) => setDraft({ ...draft, startDate: event.target.value })} className={fieldClass} />
              </label>
              <label className="text-xs text-(--wn-muted)">
                종료일 (포함)
                <input type="date" required value={draft.endDate} min={draft.startDate || undefined} onChange={(event) => setDraft({ ...draft, endDate: event.target.value })} className={fieldClass} />
              </label>
            </fieldset>
          ) : null}
          <label className="min-w-48 text-xs text-(--wn-muted)">
            사건 ID
            <select value={incident ?? ""} onChange={(event) => {
              resetSearch();
              router.push(localLogsHref(event.target.value || undefined, area));
            }} className={fieldClass}>
              <option value="">전체 사건과 미분류 로그</option>
              {incident && !knownIncident ? <option value={incident}>{incident}</option> : null}
              {data?.incidents.map((item) => (
                <option key={item.incident_id} value={item.incident_id}>{item.incident_id} ({item.event_count}건)</option>
              ))}
            </select>
          </label>
          <label className="text-xs text-(--wn-muted)">
            심각도
            <select value={draft.level} onChange={(event) => setDraft({ ...draft, level: event.target.value })} className={fieldClass}>
              <option value="">전체</option>
              {LEVELS.map((level) => <option key={level}>{level}</option>)}
            </select>
          </label>
          <label className="min-w-48 flex-1 text-xs text-(--wn-muted)">
            이벤트·서비스·ID 검색
            <input value={draft.q} maxLength={120} onChange={(event) => setDraft({ ...draft, q: event.target.value })} className={fieldClass} />
          </label>
          <button type="submit" className={buttonClass}>검색</button>
        </form>
      </Card>

      {logs.isPending ? <Card><p role="status">{areaLabel[area]} 로그를 불러오고 있습니다.</p></Card> : null}
      {logs.isError ? (
        <Card>
          <p role="alert">로그를 불러오지 못했습니다.</p>
          <button type="button" className={`mt-3 ${buttonClass}`} onClick={() => { void logs.refetch(); }}>다시 불러오기</button>
        </Card>
      ) : null}
      {data ? (
        <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(18rem,1fr)]">
          <Card className="min-w-0 overflow-x-auto p-0">
            <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2" role="status">
              <span className="text-sm font-semibold">{incident ? `${incident} 관련 로그` : `${areaLabel[area]} 로그`} {data.total.toLocaleString("ko-KR")}건</span>
              <span className="text-xs text-(--wn-muted)">{filters.startDate ? `${filters.startDate} ~ ${filters.endDate} (KST)` : "전체 기간"}</span>
            </div>
            <table className="w-full min-w-[565px] text-left text-sm">
              <caption className="sr-only">로그 목록</caption>
              <thead className="border-b border-(--wn-line) bg-(--wn-cream)/50 text-xs text-(--wn-muted)">
                <tr>
                  <th scope="col" className="px-3 py-2">발생 시각(KST)</th>
                  <th scope="col" className="whitespace-nowrap px-3 py-2">사건 번호</th>
                  <th scope="col" className="px-3 py-2">이벤트</th>
                  <th scope="col" className="px-3 py-2">심각도</th>
                  <th scope="col" className="px-3 py-2">발생 서비스</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((log) => {
                  const id = `${log.area}:${log.event_id}`;
                  return (
                    <tr key={id} className={`border-b border-(--wn-line) ${selected === id ? "bg-(--wn-peri)/10" : ""}`}>
                      <td className="whitespace-nowrap px-3 py-2 text-xs tabular-nums">{kst(log.occurred_at)}</td>
                      <td className="px-3 py-2 text-xs">
                        {log.incident_ids.length ? log.incident_ids.map((incidentId) => (
                          <Link key={incidentId} href={localLogsHref(incidentId, area)} onNavigate={resetSearch} className="block whitespace-nowrap font-medium text-(--wn-navy) underline underline-offset-2">
                            {incidentId}
                          </Link>
                        )) : <span className="text-(--wn-muted)">미연결</span>}
                      </td>
                      <td className="px-3 py-2">
                        <button
                          type="button"
                          aria-expanded={selected === id}
                          onClick={(event) => {
                            detailTrigger.current = event.currentTarget;
                            setSelected(id);
                          }}
                          className="block wrap-anywhere text-left font-medium text-(--wn-navy) underline-offset-2 hover:underline"
                        >{log.event_name}</button>
                        {area === "all" ? <span className="mt-0.5 block text-xs text-(--wn-muted)">{areaLabel[log.area]}</span> : null}
                      </td>
                      <td className="px-3 py-2"><Pill tone={severityTone(log.level)}>{log.level}</Pill></td>
                      <td className="wrap-anywhere px-3 py-2 text-xs">{log.service_id}</td>
                    </tr>
                  );
                })}
                {!data.items.length ? <tr><td colSpan={5} className="px-3 py-8 text-center text-(--wn-muted)">조건에 맞는 로그가 없습니다.</td></tr> : null}
              </tbody>
            </table>
            {totalPages > 1 || page > 1 ? (
              <nav aria-label="로그 페이지" className="flex items-center justify-end gap-3 px-3 py-2 text-sm">
                <button type="button" className={buttonClass} disabled={page <= 1} onClick={() => changePage(page - 1)}>이전</button>
                <span>{page} / {totalPages}</span>
                <button type="button" className={buttonClass} disabled={page >= totalPages} onClick={() => changePage(page + 1)}>다음</button>
              </nav>
            ) : null}
          </Card>
          <div className="order-first min-w-0 lg:sticky lg:top-4 lg:order-none">
            {current ? (
              <LogDetail key={selected} log={current} area={area} onClose={closeDetail} onRelatedLogs={resetSearch} />
            ) : <Card className="hidden text-sm text-(--wn-muted) lg:block">이벤트를 선택하면 세부 정보를 볼 수 있습니다.</Card>}
          </div>
        </div>
      ) : null}
    </>
  );
}

function LogDetail({ log, area, onClose, onRelatedLogs }: { log: LocalLog; area: LogArea; onClose: () => void; onRelatedLogs: () => void }) {
  const heading = useRef<HTMLHeadingElement>(null);
  const [copyStatus, setCopyStatus] = useState<"copied" | "failed" | null>(null);

  useEffect(() => {
    heading.current?.focus();
  }, []);

  async function copyEventId() {
    try {
      await navigator.clipboard.writeText(log.event_id);
      setCopyStatus("copied");
    } catch {
      setCopyStatus("failed");
    }
  }

  return (
    <aside aria-label="로그 상세">
      <Card>
        <div className="mb-4 flex items-start justify-between gap-3">
          <h2 ref={heading} tabIndex={-1} className="min-w-0 wrap-anywhere text-base font-semibold">{log.event_name}</h2>
          <button type="button" onClick={onClose} className="shrink-0 text-xs text-(--wn-muted) underline">닫기</button>
        </div>
        <section>
          <h3 className="mb-2 text-sm font-semibold">요약</h3>
          <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-2 text-sm [&>dt]:text-(--wn-muted)">
            <dt>심각도</dt><dd><Pill tone={severityTone(log.level)}>{log.level}</Pill></dd>
            <dt>영역</dt><dd>{areaLabel[log.area]}</dd>
            <dt>발생 시각(KST)</dt><dd className="tabular-nums">{kst(log.occurred_at)}</dd>
            <dt>발생 서비스</dt><dd className="wrap-anywhere">{log.service_id}</dd>
          </dl>
        </section>
        <section className="mt-4 border-t border-(--wn-line) pt-4">
          <h3 className="mb-2 text-sm font-semibold">관련 사건</h3>
          {log.incident_ids.length ? (
            <ul className="space-y-1 text-sm">
              {log.incident_ids.map((incidentId) => (
                <li key={incidentId} className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <span className="font-medium">{incidentId}</span>
                  <Link href={localLogsHref(incidentId, area)} onNavigate={onRelatedLogs} className="text-(--wn-navy) underline underline-offset-2">이 사건의 전체 로그 보기</Link>
                </li>
              ))}
            </ul>
          ) : <p className="text-sm text-(--wn-muted)">미연결</p>}
        </section>
        <section className="mt-4 border-t border-(--wn-line) pt-4">
          <h3 className="mb-2 text-sm font-semibold">식별 정보</h3>
          <dl className="space-y-3 text-sm">
            <div>
              <dt className="text-(--wn-muted)">이벤트 ID</dt>
              <dd className="mt-1 flex flex-wrap items-center gap-2">
                <code className="min-w-0 select-all wrap-anywhere text-xs">{log.event_id}</code>
                <button type="button" aria-label="이벤트 ID 복사" className="rounded border border-(--wn-line) px-2 py-1 text-xs text-(--wn-navy)" onClick={() => { void copyEventId(); }}>복사</button>
              </dd>
              <dd role="status" className="mt-1 text-xs text-(--wn-muted)">
                {copyStatus === "copied" ? "이벤트 ID를 복사했습니다." : copyStatus === "failed" ? "복사하지 못했습니다. 이벤트 ID를 선택해 복사해 주세요." : null}
              </dd>
            </div>
            <div className="flex flex-wrap gap-x-4 gap-y-1">
              <dt className="text-(--wn-muted)">{log.area === "security" ? "적재 시각(KST)" : "관측 시각(KST)"}</dt><dd className="tabular-nums">{kst(log.recorded_at)}</dd>
            </div>
          </dl>
        </section>
      </Card>
    </aside>
  );
}

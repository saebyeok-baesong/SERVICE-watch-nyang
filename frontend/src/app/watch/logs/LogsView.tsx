"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";

import { Card, Pill } from "../_components/Shell";
import { kst, LogTable, type LogPage } from "../operations/Panels";
import { Trace } from "../operations/Trace";
import { button, opsError, todayKst, useOps, useOpsAccess } from "../operations/useOps";
import { LocalSecurityLogsView } from "./LocalSecurityLogs";

type Events = {
  events: { incident_ids: string[]; received_at: string; event: {
    event_id: string; event_name: string; level: string; service: string; timestamp: string;
  } }[];
  next_cursor: string | null; total: number;
};

const tabs = [
  { key: "saved", name: "저장 기록", role: null },
  { key: "logs", name: "서비스 로그", role: "infra" },
  { key: "infrastructure", name: "인프라 이벤트", role: "infra" },
  { key: "security", name: "보안 이벤트", role: "security" },
  { key: "attacks", name: "로그인 연속 실패 탐지", role: "security" },
] as const;

export function LogsView() {
  const access = useOpsAccess();
  const params = useSearchParams();
  const visible = tabs.filter(t => !t.role || access[t.role]);
  const source = params.get("source") || "saved";
  return <div className="mx-auto max-w-[1250px]">
    <nav className="mb-4 flex flex-wrap gap-2 text-sm" aria-label="로그 종류">
      {visible.map(t => <Link key={t.key} aria-current={source === t.key ? "page" : undefined}
        className={source === t.key ? "rounded-md bg-(--wn-navy) px-3 py-1.5 text-white" : button}
        href={t.key === "saved" ? "/watch/logs" : "/watch/logs?source=" + t.key}>{t.name}</Link>)}
    </nav>
    {source === "saved" ? <LocalSecurityLogsView /> : visible.some(t => t.key === source)
      ? <OpsLogs key={source} source={source} /> : <Card><p role="alert">조회할 수 없는 로그입니다.</p></Card>}
  </div>;
}

function OpsLogs({ source }: { source: string }) {
  const [day, setDay] = useState(todayKst);
  const [severity, setSeverity] = useState("");
  return <>
    <div className="mb-4 flex flex-wrap items-center gap-3 text-sm">
      <label>조회일 (KST) <input type="date" className={button} max={todayKst()} value={day}
        onChange={e => { if (e.target.value) setDay(e.target.value); }} /></label>
      {source === "logs" && <label>등급 <select className={button} value={severity} onChange={e => setSeverity(e.target.value)}>
        <option value="">전체</option>{["DEBUG","INFO","WARN","ERROR","CRITICAL"].map(level => <option key={level}>{level}</option>)}
      </select></label>}
      <p className="text-xs text-(--wn-muted)">통합 API · 조회 이력이 기록됩니다.</p>
    </div>
    {source === "attacks" && <p className="mb-3 text-sm">연속 실패로 탐지된 이벤트만 표시합니다. 전체 로그인 실패 건수는 운영 지표에서 확인하세요.</p>}
    <PageRows key={day + severity} source={source} day={day} severity={severity} />
  </>;
}

function PageRows({ source, day, severity }: { source: string; day: string; severity: string }) {
  const [cursors, setCursors] = useState<string[]>([]);
  const [trace, setTrace] = useState<string>();
  const isLog = source === "logs";
  const start = new Date(day + "T00:00:00+09:00");
  const params: Record<string, string> = { start: start.toISOString(), end: new Date(+start + 86_400_000).toISOString() };
  if (cursors.length) params.cursor = cursors[cursors.length - 1];
  if (severity) params.severity = severity;
  if (!isLog) params.area = source === "attacks" ? "security" : source;
  if (source === "attacks") params.event_name = "auth.login_failed";
  const query = useOps<LogPage | Events>(isLog ? "logs" : "events", params);
  const next = query.data?.next_cursor;
  return <>
    <Card className="text-sm">
      {query.isPending ? <p role="status">조회 중</p> : query.isError ? <p role="alert">{opsError(query.error)}</p> :
        "logs" in query.data ? <LogTable data={query.data} onTrace={setTrace} /> :
        query.data.events.length === 0 ? <p role="status" className="py-10 text-center text-(--wn-muted)">이벤트 없음</p> :
        <ul className="divide-y divide-(--wn-line)">
          {query.data.events.map(({ event, incident_ids, received_at }) => <li key={event.event_id} className="py-3">
            <div className="flex flex-wrap items-center gap-3">
              <time>{kst(event.timestamp)}</time><Pill tone={event.level === "ERROR" ? "danger" : "info"}>{event.level}</Pill>
              <strong>{event.event_name}</strong><span>{event.service}</span><span>{incident_ids.join(" · ")}</span>
            </div>
            <p className="mt-1 text-xs break-all text-(--wn-muted)">원본 수신 {kst(received_at)} · {event.event_id}</p>
          </li>)}
        </ul>}
      {query.isSuccess && <div className="mt-4 flex items-center justify-end gap-3">
        <button className={button} disabled={!cursors.length} onClick={() => { setTrace(undefined); setCursors(cursors.slice(0, -1)); }}>이전</button>
        <span>{cursors.length + 1}쪽</span>
        <button className={button} disabled={!next} onClick={() => { if (next) { setTrace(undefined); setCursors([...cursors, next]); } }}>다음</button>
      </div>}
    </Card>
    {trace && <Trace id={trace} close={() => setTrace(undefined)} />}
  </>;
}

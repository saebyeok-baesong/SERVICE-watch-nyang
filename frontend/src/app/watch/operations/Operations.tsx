"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";

import { Card } from "../_components/Shell";
import { errors, kst, MetricPanel, type Bucket, type Summary } from "./Panels";
import { Trace } from "./Trace";
import { button, link, opsError, todayKst, useOps, useOpsAccess } from "./useOps";

type Incident = { incident_id: string; display_id: string | null; status: string; alertname: string | null; alert_started_at: string | null };
type RequestSpan = { method: string | null; route: string | null; trace_id: string; request_id: string | null; duration_ms: number; status_code: number | null; start: string };
type Impact = {
  incident: Incident;
  metrics: { status: string; http: { incident: Bucket; before: Bucket; previous_day: Bucket } | null };
  traces: { expired: boolean; server_spans: number | null; error_spans: number | null; errors: RequestSpan[]; slowest: RequestSpan[] };
};
type Daily = {
  security?: { new_count: number } | null;
  incidents?: Incident[];
  traces?: { expired: boolean; routes: { method: string; route: string | null; requests: number; server_errors: number; error_rate: number; p95_ms: number }[] };
};

function Failure({ error, retry }: { error: unknown; retry: () => void }) {
  return <Card className="flex flex-wrap items-center justify-between gap-3 text-sm">
    <p role="alert">{opsError(error)}</p><button className={button} onClick={retry}>다시 조회</button>
  </Card>;
}

export function Operations() {
  const params = useSearchParams();
  const initial = params.get("day");
  const current = todayKst();
  const access = useOpsAccess();
  const [period, setPeriod] = useState(initial ? "day" : "1");
  const [day, setDay] = useState(initial && /^\d{4}-\d{2}-\d{2}$/.test(initial) ? initial : current);
  const daily = period === "day";
  const metrics = useOps<Summary | null>(daily ? "daily/" + day + "/metrics" : "metrics",
    daily ? {} : { hours: period }, true, !daily);
  return <div className="mx-auto max-w-[1250px] space-y-4 pb-8">
    <div className="flex flex-wrap items-center gap-2">
      {[["1", "최근 1시간"], ["24", "최근 24시간"], ["day", "일일 요약"]].map(([key, label]) =>
        <button key={key} aria-pressed={period === key} className={period === key ? "rounded-md bg-(--wn-navy) px-3 py-1.5 text-sm text-white" : button}
          onClick={() => setPeriod(key)}>{label}</button>)}
      {daily ? <input aria-label="보고 기준일" className={button} type="date" value={day} max={current}
        onChange={e => { if (e.target.value) setDay(e.target.value); }} /> :
        <p className="text-xs text-(--wn-muted)">1분마다 갱신</p>}
      {access.security && <Link href="/watch/logs?source=attacks" className={"ml-auto text-sm " + link}>로그인 연속 실패 탐지 보기</Link>}
    </div>
    {metrics.isError ? <Failure error={metrics.error} retry={() => void metrics.refetch()} /> :
      metrics.isPending ? <Card><p role="status">운영 지표 조회 중</p></Card> :
      metrics.data ? <MetricPanel data={metrics.data} /> : <Card>해당 날짜에 저장한 HTTP 지표가 없습니다.</Card>}
    {daily ? <DayReview key={day} day={day} incident={initial === day ? params.get("incident") : null} /> :
      access.infra && <Today key={current} day={current} />}
  </div>;
}

function Today({ day }: { day: string }) {
  const incidents = useOps<Incident[]>("incidents", { day }, true, true);
  if (incidents.isError) return <Failure error={incidents.error} retry={() => void incidents.refetch()} />;
  if (incidents.isPending) return <p role="status">장애 목록 조회 중</p>;
  return <Incidents items={incidents.data} day={day} />;
}

function DayReview({ day, incident }: { day: string; incident: string | null }) {
  const query = useOps<Daily>("daily/" + day);
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  if (query.isPending) return <p role="status">일일 요약 조회 중</p>;
  const { traces, security, incidents } = query.data;
  return <>
    {"security" in query.data && <Card><h2 className="font-semibold">보안 일일 요약</h2>
      <p className="mt-2 text-sm">{security ? "신규 " + security.new_count + "건 · 전날 09시부터 당일 09시까지" : "등록된 보안 요약이 없습니다."}</p></Card>}
    {traces && <Card>
      <h2 className="mb-3 font-semibold">경로별 트레이스</h2>
      {traces.expired ? <p>보관 기간 지남</p> : !traces.routes.length ? <p>요청 없음</p> :
        <div className="overflow-x-auto"><table className="w-full text-left text-sm">
          <thead><tr>{["경로", "요청", "5xx 오류율 · 건수", "응답 시간 p95"].map(s => <th key={s} className="p-2 whitespace-nowrap">{s}</th>)}</tr></thead>
          <tbody>{traces.routes.map(r => <tr className="border-t border-(--wn-line)" key={r.method + r.route}>
            <td className="p-2 font-mono">{r.method} {r.route ?? "미지정"}</td>
            <td className="p-2">{r.requests}건</td><td className="p-2 whitespace-nowrap">{errors(r)}</td><td className="p-2">{r.p95_ms} ms</td>
          </tr>)}</tbody>
        </table></div>}
    </Card>}
    {incidents && <Incidents items={incidents} day={day} initial={incident} />}
  </>;
}

function Incidents({ items, day, initial }: { items: Incident[]; day: string; initial?: string | null }) {
  const [selected, setSelected] = useState(initial ? items.find(i => i.display_id === initial)?.incident_id : undefined);
  return <Card>
    <h2 className="mb-3 font-semibold">인프라 장애 <span className="text-sm font-normal text-(--wn-muted)">{day} 시작 기준</span></h2>
    {initial && !items.some(i => i.display_id === initial) && <p role="status">이 날짜에 {initial}과 일치하는 장애가 없습니다.</p>}
    {!items.length ? <p className="text-sm text-(--wn-muted)">조회된 장애가 없습니다.</p> :
      <ul className="divide-y divide-(--wn-line)">
        {items.map(item => <li key={item.incident_id}>
          <button aria-expanded={item.incident_id === selected}
            className="flex w-full flex-wrap items-center gap-3 py-3 text-left text-sm hover:bg-(--wn-paper)"
            onClick={() => setSelected(item.incident_id === selected ? undefined : item.incident_id)}>
            <span className={link}>{item.display_id || "번호 배정 전"}</span>
            <span>{item.alert_started_at && kst(item.alert_started_at)}</span>
            <strong>{item.alertname}</strong><span className="ml-auto">{item.incident_id === selected ? "접기" : "영향과 요청 보기"}</span>
          </button>
          {item.incident_id === selected && <IncidentDetail id={item.incident_id} />}
        </li>)}
      </ul>}
  </Card>;
}

function IncidentDetail({ id }: { id: string }) {
  const query = useOps<Impact>("incidents/" + id);
  const [trace, setTrace] = useState<string>();
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  if (query.isPending) return <p role="status">장애 영향 조회 중</p>;
  const { incident, metrics, traces } = query.data;
  const periods = [["incident", "장애 구간"], ["before", "직전 1시간"], ["previous_day", "전날 같은 시간"]] as const;
  return <div className="space-y-3 bg-(--wn-paper) p-4 text-sm">
    <p>{incident.display_id} · {incident.status} · {metrics.status === "final" ? "집계 완료" : "집계 중"}</p>
    {metrics.http ? <dl className="grid gap-4 sm:grid-cols-3">{periods.map(([key, label]) => {
      const b = metrics.http![key];
      return <div key={key}><dt className="text-xs text-(--wn-muted)">{label}</dt><dd className="mt-1 font-semibold">
        {b.requests ? "총 " + b.requests + "건 · 5xx " : ""}{errors(b)}
      </dd></div>;
    })}</dl> : <p>HTTP 측정 대상이 아닙니다.</p>}
    {traces.expired ? <p>트레이스 보관 기간 지남</p> : traces.server_spans == null ? <p>트레이스 데이터 없음</p> :
      <><p>요청 {traces.server_spans}건 · 오류 {traces.error_spans}건</p>
        {(["errors", "slowest"] as const).map(kind => <div key={kind}>
          <h3 className="font-semibold">{kind === "errors" ? "오류 요청" : "가장 느린 요청"}</h3>
          {!traces[kind].length ? <p>요청 없음</p> : traces[kind].map((s,i) =>
            <button className="block py-1 text-left break-all" key={s.trace_id + i} onClick={() => setTrace(s.trace_id)}>
              <span className={link}>{s.method} {s.route ?? "경로 미지정"}</span> · {kst(s.start)} · {s.status_code ?? "—"} · {s.duration_ms} ms · 요청 ID {s.request_id ?? "없음"}
            </button>)}
        </div>)}
        {trace && <Trace id={trace} close={() => setTrace(undefined)} />}</>}
  </div>;
}

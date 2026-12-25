import { CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

const formatter = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
export const kst = (date: string) => formatter.format(new Date(date));
const count = (n: number) => n.toLocaleString("ko-KR") + "건";

export type Bucket = { start: string; end: string; requests: number | null; server_errors: number | null; error_rate: number | null };
export type Summary = {
  start: string; end: string; step_sec: number; total: Bucket; series: Bucket[];
  expired: boolean; login_failures: number | null; computed_at: string;
};

export function errors(b: Pick<Bucket, "requests" | "server_errors" | "error_rate">) {
  if (b.requests === 0) return "요청 없음";
  if (b.requests == null || b.server_errors == null || b.error_rate == null) return "데이터 없음";
  return (b.error_rate * 100).toLocaleString("ko-KR", { maximumFractionDigits: 2 }) + "% · " + count(b.server_errors);
}

export function MetricPanel({ data }: { data: Summary }) {
  const total = data.total;
  const missing = total.requests == null;
  const values = [
    ["전체 요청", missing ? "데이터 없음" : total.requests === 0 ? "요청 없음" : count(total.requests!), "HTTP 요청"],
    ["서버 오류율", errors(total), "5xx 응답 기준"],
    ["로그인 실패", missing || data.login_failures == null ? "데이터 없음" : count(data.login_failures), "로그인 요청의 401 응답"],
  ];
  const points = data.series.map(b => ({ ...b, label: kst(b.start).slice(-5) }));
  return <div className="space-y-4">
    <p className="text-xs text-(--wn-muted)">{kst(data.start)} ~ {kst(data.end)} KST · 집계 {kst(data.computed_at)}</p>
    {data.expired && <p role="status">보관 기간이 지나 일부 데이터가 없을 수 있습니다.</p>}
    <dl className="grid gap-3 sm:grid-cols-3">
      {values.map(([name, value, note]) => <div className="wn-card-surface border border-(--wn-line) bg-white p-5" key={name}>
        <dt className="text-sm text-(--wn-muted)">{name}</dt>
        <dd className="my-2 text-2xl font-bold tracking-tight text-(--wn-navy) tabular-nums">{value}</dd>
        <dd className="text-xs text-(--wn-muted)">{note}</dd>
      </div>)}
    </dl>
    <section className="wn-card-surface border border-(--wn-line) bg-white p-5">
      <div className="mb-5 flex flex-wrap items-baseline justify-between gap-3">
        <h2 className="font-semibold">시간대별 요청과 오류 <span className="text-xs font-normal text-(--wn-muted)">{data.step_sec / 60}분 간격</span></h2>
        <div className="flex gap-4 text-xs"><span className="text-(--wn-navy)">● 전체 요청</span><span className="text-(--wn-danger)">● 5xx 오류</span></div>
      </div>
      {missing ? <p className="py-10 text-center text-sm text-(--wn-muted)">데이터 없음</p> :
        <div className="h-56 min-w-0 text-xs" aria-label="시간대별 전체 요청 및 5xx 오류 건수">
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={points} margin={{ right: 14, top: 8 }}>
              <CartesianGrid vertical={false} stroke="var(--wn-line)" strokeDasharray="3 4" />
              <XAxis dataKey="label" minTickGap={28} tickMargin={8} axisLine={false} tickLine={false} />
              <YAxis width={44} allowDecimals={false} axisLine={false} tickLine={false} />
              <Tooltip filterNull={false} content={({ active, payload }) => {
                const b = payload?.[0]?.payload as Bucket | undefined;
                return active && b ? <div className="rounded-md border border-(--wn-line) bg-white p-3 shadow-sm">
                  <p>{kst(b.start)} KST</p><p>요청 {b.requests === null ? "데이터 없음" : count(b.requests)}</p>
                  <p>5xx {errors(b)}</p></div> : null;
              }} />
              <Line dataKey="requests" name="전체 요청" stroke="var(--wn-navy)" dot={false} strokeWidth={2} isAnimationActive={false} />
              <Line dataKey="server_errors" name="5xx 오류" stroke="var(--wn-danger)" dot={false} strokeWidth={2} isAnimationActive={false} />
            </ComposedChart>
          </ResponsiveContainer>
        </div>}
      <p className="mt-2 text-xs text-(--wn-muted)">표본이 없는 구간은 선을 끊어 표시합니다.</p>
    </section>
  </div>;
}

export type LogPage = {
  logs: { log_id: string; time: string; severity: string; logger: string; request_id: string | null; trace_id: string | null }[];
  next_cursor: string | null; expired: boolean;
};

export function LogTable({ data, onTrace }: { data: LogPage; onTrace: (id: string) => void }) {
  return <>
    {data.expired && <p className="mb-3 text-(--wn-warn)">보관 기간 지남 · 일부 기록이 없을 수 있습니다.</p>}
    {!data.logs.length ? <p role="status" className="py-10 text-center text-(--wn-muted)">로그 없음</p> :
      <div className="overflow-x-auto"><table className="w-full text-left text-sm" aria-label="통합 API 서비스 로그">
        <thead className="bg-(--wn-paper)"><tr>{["시각 (KST)", "등급", "로거", "로그 ID", "요청 ID", "트레이스"].map(t => <th className="p-3 whitespace-nowrap" key={t}>{t}</th>)}</tr></thead>
        <tbody>{data.logs.map(row => <tr key={row.log_id} className="border-t border-(--wn-line)">
          <td className="p-3 whitespace-nowrap">{kst(row.time)}</td><td className="p-3">{row.severity}</td>
          <td className="p-3">{row.logger}</td><td className="p-3">{row.log_id}</td>
          <td className="p-3 font-mono text-xs">{row.request_id || "—"}</td>
          <td className="p-3">{row.trace_id ? <button className="whitespace-nowrap text-(--wn-navy) underline" onClick={() => onTrace(row.trace_id!)}>흐름 보기</button> : "—"}</td>
        </tr>)}</tbody>
      </table></div>}
  </>;
}

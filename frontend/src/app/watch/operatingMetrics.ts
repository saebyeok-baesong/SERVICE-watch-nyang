export type MetricValue = string | number | null;

export function previousDay(day: string) {
  const previous = new Date(`${day}T00:00:00Z`);
  previous.setUTCDate(previous.getUTCDate() - 1);
  return previous.toISOString().slice(0, 10);
}

export type CollectionStatus = "scheduled" | "waiting" | "running" | "complete" | "check" | "failed" | "unconfigured";

// The service DB may be in demo mode while OPS still serves real daily totals.
export function dashboardDays(overview?: { target_date: string; status: CollectionStatus }) {
  const basisDay = overview?.target_date ?? null;
  return {
    basisDay,
    comparisonDay: basisDay ? previousDay(basisDay) : null,
    serviceDay: overview?.status === "unconfigured" ? null : basisDay,
  };
}

export const OPERATING_METRICS = [
  { key: "request_count", name: "전체 요청 수", unit: "건" },
  { key: "http_5xx_rate", name: "서버 오류율 (5xx)", unit: "%" },
  { key: "login_failure_count", name: "로그인 실패", unit: "건", security: true },
] as const;

export function metricText(value: MetricValue | undefined, unit: "건" | "%") {
  if (value == null) return null;
  const number = Number(value);
  if (!Number.isFinite(number)) return null;
  const precision = unit === "%" ? { minimumFractionDigits: 2, maximumFractionDigits: 2 } : undefined;
  return number.toLocaleString("ko-KR", precision) + unit;
}

export type DashboardMetrics = {
  report_date: string;
  source: "ops_daily" | "ops_api";
  request_count: number | null;
  http_5xx_count: number | null;
  http_5xx_rate: number | null;
  login_failure_count?: number | null;
};

export function dashboardValue(data: DashboardMetrics, metric: typeof OPERATING_METRICS[number]) {
  if (metric.key === "http_5xx_rate" && data.request_count === 0) return "요청 없음";
  return metricText(data[metric.key], metric.unit) ?? "데이터 없음";
}

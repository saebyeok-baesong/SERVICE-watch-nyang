import { useQuery } from "@tanstack/react-query";
import { isAxiosError } from "axios";

import { readWatch } from "./_components/readAccess";

export type HomeCollection = {
  target: "infrastructure" | "security" | "security_incident";
  status: "complete" | "check";
  count: number | null;
  last_received_at: string | null;
};

type HomeCollectionOverview = {
  basis_date: string | null;
  target_date: string;
  status: "scheduled" | "waiting" | "running" | "complete" | "check" | "failed";
  collections: HomeCollection[];
};

export function useHomeCollectionOverview(enabled = true) {
  return useQuery({
    queryKey: ["watch", "home3", "collection-overview"],
    queryFn: async ({ signal }) => {
      const result = await readWatch<HomeCollectionOverview>("/home3", {
        signal, params: { collection_overview: true },
      });
      if (!Array.isArray(result.collections) || !result.target_date) {
        throw new Error("수집 현황 조회 결과가 없습니다.");
      }
      return result;
    },
    enabled,
    retry: false,
    refetchInterval: 30_000,
  });
}

export type HomeIncident = {
  incident_id: string;
  title: string;
  domain: "security" | "infrastructure";
  severity: string | null;
  status: "investigating" | "mitigating" | "resolved" | "closed";
  detected_at: string;
  earlier: boolean;
};

export type HomeIncidents = { open_incidents: HomeIncident[]; completed_incidents: HomeIncident[] };

export type MetricValue = string | number | null;
type HomeMetric = {
  metric_name: string;
  value: MetricValue;
  status: "available" | "unavailable";
  numerator: MetricValue;
  denominator: MetricValue;
};

export type HomeMetricComparison = { metrics: HomeMetric[]; previous_metrics: HomeMetric[] };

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

export function useOperatingMetricComparison(day: string | null) {
  return useQuery({
    queryKey: ["watch", "home3", "metrics", day],
    queryFn: async ({ signal }) => {
      const result = await readWatch<HomeMetricComparison>("/home3", {
        signal,
        params: { metrics_date: day },
      });
      if (!Array.isArray(result.metrics) || !Array.isArray(result.previous_metrics)) {
        throw new Error("운영 지표 비교 결과가 없습니다.");
      }
      return result;
    },
    enabled: day !== null,
    retry: false,
    refetchInterval: query => isHomeDatabaseUnavailable(query.state.error) ? 30_000 : false,
  });
}

export function isHomeDatabaseUnavailable(error: unknown) {
  return isAxiosError(error) && error.response?.status === 503
    && error.response.headers["x-watch-error"] === "DB_UNAVAILABLE";
}

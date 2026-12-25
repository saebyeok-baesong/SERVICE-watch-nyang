import { useQuery } from "@tanstack/react-query";
import { isAxiosError } from "axios";

import { readReport, useWatchReadAccess } from "./_components/readAccess";
import { homeOpsRetry } from "./homeOpsRetry";
import type { CollectionStatus, DashboardMetrics, MetricValue } from "./operatingMetrics";

export type HomeCollection = {
  target: "infrastructure" | "security" | "security_incident";
  status: "complete" | "check";
  count: number | null;
  last_received_at: string | null;
};

type HomeCollectionOverview = {
  target_date: string;
  status: CollectionStatus;
  collections: HomeCollection[];
};

export function useHomeCollectionOverview(enabled = true) {
  const access = useWatchReadAccess();
  return useQuery({
    queryKey: ["watch", "home3", "operational-overview", access.scope],
    queryFn: async ({ signal }) => {
      const result = await readReport<HomeCollectionOverview>("/dashboard/overview", { signal });
      if (!Array.isArray(result.collections) || !result.target_date) {
        throw new Error("수집 현황 조회 결과가 없습니다.");
      }
      return result;
    },
    enabled: enabled && access.canRead,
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

export type HomeIncidents = { report_date: string; open_incidents: HomeIncident[]; completed_incidents: HomeIncident[] };

type OpsIncidents = {
  report_date: string;
  infra_open?: number;
  infra_resolved?: number;
  at_limit?: boolean;
  security_new?: number | null;
};

export function useHomeOpsIncidents(day: string | null) {
  const access = useWatchReadAccess();
  return useQuery({
    queryKey: ["watch", "home3", "ops-incidents", access.scope, day],
    queryFn: async ({ signal }) => {
      const data = await readReport<OpsIncidents>("/dashboard/ops-incidents", { params: { day }, signal });
      if (data.report_date !== day) throw new Error("사건 조회 날짜가 다릅니다.");
      return data;
    },
    enabled: day !== null && access.canRead,
    staleTime: 60_000,
    refetchInterval: query => query.state.error ? false : 60_000,
    ...homeOpsRetry,
  });
}

type HomeMetric = {
  metric_name: string;
  value: MetricValue;
  status: "available" | "unavailable";
  numerator: MetricValue;
  denominator: MetricValue;
};

export type HomeMetricComparison = { metrics: HomeMetric[]; previous_metrics: HomeMetric[] };

export function useHomeOpsMetrics(day: string | null, enabled = true) {
  const access = useWatchReadAccess();
  return useQuery({
    queryKey: ["watch", "home3", "ops-metrics", access.scope, day],
    queryFn: async ({ signal }) => {
      const data = await readReport<DashboardMetrics>("/dashboard/ops-metrics", { params: { day }, signal });
      if (data.report_date !== day) throw new Error("운영 지표 조회 날짜가 다릅니다.");
      return data;
    },
    enabled: enabled && day !== null && access.canRead,
    staleTime: 5 * 60_000,
    // Once the daily worker has saved its snapshot, the total is fixed for this date.
    refetchInterval: query => query.state.data?.source === "ops_api" && !query.state.error ? 5 * 60_000 : false,
    ...homeOpsRetry,
  });
}

export function useReportMetricComparison(day: string | null) {
  const access = useWatchReadAccess();
  return useQuery({
    queryKey: ["watch", "report-metrics", access.scope, day],
    queryFn: async ({ signal }) => {
      const options = { signal, params: { metrics_date: day } };
      const result = await readReport<HomeMetricComparison>("/dashboard", options);
      if (!Array.isArray(result.metrics) || !Array.isArray(result.previous_metrics)) {
        throw new Error("운영 지표 비교 결과가 없습니다.");
      }
      return result;
    },
    enabled: day !== null && access.canRead,
    retry: false,
    refetchInterval: query => isHomeDatabaseUnavailable(query.state.error) ? 30_000 : false,
  });
}

export function isHomeDatabaseUnavailable(error: unknown) {
  return isAxiosError(error) && error.response?.status === 503
    && error.response.headers["x-watch-error"] === "DB_UNAVAILABLE";
}

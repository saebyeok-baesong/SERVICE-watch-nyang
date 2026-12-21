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

export function isHomeDatabaseUnavailable(error: unknown) {
  return isAxiosError(error) && error.response?.status === 503
    && error.response.headers["x-watch-error"] === "DB_UNAVAILABLE";
}

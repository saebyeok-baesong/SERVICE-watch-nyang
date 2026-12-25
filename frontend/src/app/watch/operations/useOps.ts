"use client";

import { useQuery } from "@tanstack/react-query";
import axios from "axios";

import { readReport, useWatchReadAccess } from "../_components/readAccess";

export function useOpsAccess() {
  const { isAdmin, user } = useWatchReadAccess();
  return {
    infra: isAdmin || !!user?.roles.some(r => r.name === "WATCH_INFRA"),
    security: isAdmin || !!user?.roles.some(r => r.name === "WATCH_SECURITY"),
  };
}

export function useOps<T>(path: string, params: Record<string, string> = {}, enabled = true, live = false) {
  const access = useWatchReadAccess();
  return useQuery<T>({
    queryKey: ["watch", "ops", access.scope, path, params],
    enabled: enabled && access.canRead,
    queryFn: ({ signal }) => readReport<T>("/ops/" + path, { params, signal }),
    retry: false, gcTime: 0, staleTime: 60_000, refetchOnWindowFocus: false,
    refetchInterval: live ? 60_000 : false,
  });
}

export function opsError(error: unknown) {
  const data = axios.isAxiosError(error) ? error.response?.data : null;
  return typeof data?.detail === "string" && data.code?.startsWith("OPS_")
    ? data.detail : "운영 데이터를 불러오지 못했습니다. 조회 조건과 권한을 확인해 주세요.";
}

export function todayKst() {
  return new Date(Date.now() + 9 * 3600_000).toISOString().slice(0, 10);
}

export const button = "rounded-md border border-(--wn-line) bg-white px-3 py-1.5 text-sm text-(--wn-navy) hover:bg-(--wn-cream) disabled:opacity-40";
export const link = "font-medium text-(--wn-navy) underline underline-offset-4";

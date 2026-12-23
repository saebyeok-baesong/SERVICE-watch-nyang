"use client";

import type { AxiosRequestConfig } from "axios";

import { api, useAuth } from "@/meerkit";

export function useWatchReadAccess() {
  const auth = useAuth();
  return {
    isLoading: auth.isLoading,
    needsLogin: !auth.isAuthenticated,
    accountUnavailable: !auth.user,
    canRead: !auth.isLoading && auth.isAuthenticated && !!auth.user,
    // 같은 계정의 권한이 바뀌어도 이전 범위의 조회 결과를 재사용하지 않는다.
    scope: auth.user && [auth.user.id, auth.user.roles.map(role => role.name).sort()],
    user: auth.user,
    isAdmin: auth.isAdmin,
  };
}

export async function readReport<T>(path: string, options: AxiosRequestConfig): Promise<T> {
  return (await api.get<T>("/watch" + path, options)).data;
}


export async function writeReport<T>(path: string, command: object): Promise<T> {
  if (!path.endsWith("/approval")) {
    throw new Error("지원하지 않는 보고서 작업입니다.");
  }
  // The logged-in server determines the actor from the authenticated account.
  const payload = { ...command } as Record<string, unknown>;
  delete payload.actor;
  return (await api.post<T>(`/watch${path}`, payload)).data;
}

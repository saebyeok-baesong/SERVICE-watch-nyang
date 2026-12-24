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

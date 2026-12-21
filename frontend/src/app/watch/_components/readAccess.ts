"use client";

import axios, { type AxiosRequestConfig } from "axios";

import { api, useAuth } from "@/meerkit";

export const localReadOnlyPreview = process.env.NODE_ENV === "development"
  && process.env.NEXT_PUBLIC_WATCH_LOCAL_READ_ONLY === "1";

export function useWatchReadAccess({ adminOnly = false } = {}) {
  const auth = useAuth();
  return {
    isLoading: !localReadOnlyPreview && auth.isLoading,
    needsLogin: !localReadOnlyPreview && !auth.isAuthenticated,
    accountUnavailable: !localReadOnlyPreview && !auth.user,
    canRead: localReadOnlyPreview
      || (!auth.isLoading && auth.isAuthenticated && !!auth.user && (!adminOnly || auth.isAdmin)),
    scope: localReadOnlyPreview ? "local-read-only" : auth.user?.id,
    user: auth.user,
    isAdmin: auth.isAdmin,
  };
}

export async function readWatch<T>(path: string, options: AxiosRequestConfig): Promise<T> {
  const result = localReadOnlyPreview
    ? await axios.get<T>(`/api/watch-demo${path}`, options)
    : await api.get<T>(`/watch-demo${path}`, options);
  return result.data;
}

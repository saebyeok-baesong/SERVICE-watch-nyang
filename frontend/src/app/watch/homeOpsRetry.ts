import { isAxiosError } from "axios";

// Only for the dashboard's read-only OPS requests. A 502/503 can also mean
// invalid data, credentials or a rate limit, so prefer the service error code.
export const homeOpsRetry = {
  retry(failureCount: number, error: unknown) {
    if (failureCount >= 1 || !isAxiosError(error)) return false;
    if (!error.response) {
      return error.code === "ERR_NETWORK" || error.code === "ETIMEDOUT" || error.code === "ECONNABORTED";
    }
    const { status, data, headers } = error.response;
    if (![502, 503, 504].includes(status) || headers["x-watch-error"] || headers["retry-after"]) return false;
    // A gateway can return a plain error page without an application code.
    return !data?.code || ["OPS_NETWORK", "OPS_TIMEOUT", "OPS_UNAVAILABLE"].includes(data.code);
  },
  retryDelay: 1_000,
};

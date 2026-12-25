import assert from "node:assert/strict";
import test from "node:test";

import { QueryClient } from "@tanstack/react-query";
import { AxiosError } from "axios";

import { homeOpsRetry } from "../src/app/watch/homeOpsRetry.ts";

function failure(status, code, headers = {}) {
  return new AxiosError("test", "ERR_BAD_RESPONSE", undefined, undefined, { status, data: { code }, headers });
}

test("시간 초과 후 같은 날짜를 자동 재조회하고 성공하면 중단한다", async () => {
  const client = new QueryClient();
  const days = [];
  const result = await client.fetchQuery({
    ...homeOpsRetry,
    queryKey: ["ops-metrics", "2026-12-25"],
    queryFn: async ({ queryKey }) => {
      days.push(queryKey[1]);
      if (days.length === 1) throw failure(504, "OPS_TIMEOUT");
      return { report_date: queryKey[1], request_count: 0 };
    },
  });
  assert.deepEqual(days, ["2026-12-25", "2026-12-25"]);
  assert.equal(result.request_count, 0);
  client.clear();
});

test("서비스 연결 오류가 지속되면 최초 요청과 자동 재조회 한 번만 실행한다", async () => {
  const client = new QueryClient();
  let attempts = 0;
  const error = failure(503, "OPS_NETWORK");
  await assert.rejects(client.fetchQuery({
    ...homeOpsRetry,
    retryDelay: 0,
    queryKey: ["ops-incidents", "2026-12-25"],
    queryFn: async () => { attempts += 1; throw error; },
  }), error);
  assert.equal(attempts, 2);
  client.clear();
});

test("네트워크 오류와 일시 중단만 재시도하고 권한·DB·호출 한도·응답 검증 실패는 즉시 알린다", () => {
  for (const error of [new AxiosError("offline", "ERR_NETWORK"), failure(503, "OPS_UNAVAILABLE"), failure(502)]) {
    assert.equal(homeOpsRetry.retry(0, error), true);
    assert.equal(homeOpsRetry.retry(1, error), false);
  }
  for (const error of [
    new Error("wrong date"), new AxiosError("cancel", "ERR_CANCELED"), failure(401), failure(403), failure(429),
    failure(502, "OPS_AUTH"), failure(502, "OPS_FORBIDDEN"), failure(502, "OPS_RESPONSE"),
    failure(503, "OPS_CONFIG"), failure(503, "OPS_RATE_LIMIT"), failure(503, undefined, { "retry-after": "60" }),
    failure(503, undefined, { "x-watch-error": "DB_UNAVAILABLE" }),
  ]) {
    assert.equal(homeOpsRetry.retry(0, error), false);
  }
});

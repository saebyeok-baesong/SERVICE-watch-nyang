import assert from "node:assert/strict";
import test from "node:test";

import { loginHref, watchReturnPath } from "../src/app/login/returnPath.ts";

const origin = "https://watchnyang.test";

test("종합 현황과 직접 접속한 로그인 화면의 기본 경로", () => {
  assert.equal(loginHref(new URL("/watch", origin)), "/login");
  assert.equal(watchReturnPath(null), "/watch");
  assert.equal(watchReturnPath(""), "/watch");
});

test("로그인 후 처음 요청한 경로, 중복 검색 조건, 인코딩과 해시를 복원한다", () => {
  for (const path of [
    "/watch?day=2026-12-21#home-metrics-title",
    "/watch/reports/RPT-D-20261221/read?version=001#evidence",
    "/watch/logs?area=security&tag=a%2Bb&tag=%ED%99%95%EC%9D%B8&filter=x%26y%3Dz",
  ]) {
    const login = new URL(loginHref(new URL(path, origin)), origin);
    assert.equal(login.pathname, "/login");
    assert.equal(watchReturnPath(login.searchParams.get("returnTo")), path);
  }
});

test("외부 주소, 로그인 재진입, 와치냥 경로를 벗어나는 복귀 주소는 무시한다", () => {
  for (const path of [
    "https://example.org/watch", "//example.org/watch", "javascript:void(0)",
    "/login", "/api/users/me", "/watchlist", "/watch/../login",
    "/watch/%2e%2e/api", "/watch/..\\login", "/watch/..//example.org",
  ]) {
    assert.equal(watchReturnPath(path), "/watch", path);
  }
});

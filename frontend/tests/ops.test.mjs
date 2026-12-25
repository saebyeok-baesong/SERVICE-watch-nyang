import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import test from "node:test";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";
import { dashboardDays, dashboardValue, OPERATING_METRICS, previousDay } from "../src/app/watch/operatingMetrics.ts";

// Compile the same component Next.js uses, without starting a server or requiring credentials.
const hooks = registerHooks({
  load(url, context, next) {
    if (!url.endsWith("/operations/Panels.tsx")) return next(url, context);
    const { outputText } = ts.transpileModule(readFileSync(new URL(url), "utf8"), {
      compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext, jsx: ts.JsxEmit.ReactJSX },
    });
    return { format: "module", source: outputText, shortCircuit: true };
  },
});
const { MetricPanel, LogTable, errors } = await import("../src/app/watch/operations/Panels.tsx");
hooks.deregister();

const fixture = name => JSON.parse(readFileSync(new URL("../../backend/tests/features/fixtures/ops/" + name + ".json", import.meta.url), "utf8"));
const render = (view, data) => renderToStaticMarkup(createElement(view, { data }));

test("종합 현황의 비교일은 한국 달력의 연도 경계와 윤일을 따른다", () => {
  assert.equal(previousDay("2027-01-01"), "2026-12-31");
  assert.equal(previousDay("2028-03-01"), "2028-02-29");
});

test("수집 시각 전이나 수집 실패 시에도 보고서와 사건은 운영 기준일을 유지한다", () => {
  const overview = { target_date: "2027-01-01", basis_date: "2026-12-21" };
  for (const status of ["scheduled", "waiting", "running", "failed", "check", "complete"]) {
    assert.deepEqual(dashboardDays({ ...overview, status }), {
      basisDay: "2027-01-01", comparisonDay: "2026-12-31", serviceDay: "2027-01-01",
    });
  }
});

test("시연 설정에서는 통합 API만 조회하고 기준일을 확인하기 전에는 조회하지 않는다", () => {
  assert.deepEqual(dashboardDays({ target_date: "2026-12-24", status: "unconfigured" }), {
    basisDay: "2026-12-24", comparisonDay: "2026-12-23", serviceDay: null,
  });
  assert.deepEqual(dashboardDays(), { basisDay: null, comparisonDay: null, serviceDay: null });
});

test("종합 현황의 오류율은 이미 백분율이며 0건과 미수집은 구분한다", () => {
  const values = data => OPERATING_METRICS.map(metric => dashboardValue(data, metric));
  assert.deepEqual(values({ request_count: 2500, http_5xx_rate: 1.92, login_failure_count: 0 }), ["2,500건", "1.92%", "0건"]);
  assert.deepEqual(values({ request_count: 5, http_5xx_rate: 0, login_failure_count: 2 }), ["5건", "0.00%", "2건"]);
  assert.deepEqual(values({ request_count: 0, http_5xx_rate: null, login_failure_count: 0 }), ["0건", "요청 없음", "0건"]);
  assert.deepEqual(values({ request_count: null, http_5xx_rate: null }), ["데이터 없음", "데이터 없음", "데이터 없음"]);
});

test("SPEC 시간별 예시를 한국 시각과 5xx 건수·비율로 표시한다", () => {
  const data = fixture("hours");
  const html = render(MetricPanel, { ...data, login_failures: 9 });
  for (const label of ["52건", "1.92% · 1건", "9건", "00:00", "05:00", "시간대별 요청과 오류"]) {
    assert.ok(html.includes(label), label);
  }
  assert.equal(errors(data.series[0]), "요청 없음");
  assert.equal(errors(data.series.at(-1)), "데이터 없음");
  assert.equal(errors(data.series[2]), "0% · 0건");
});

test("데이터 없는 구간의 요청과 오류율을 0으로 표시하지 않는다", () => {
  const html = render(MetricPanel, { ...fixture("no-data"), login_failures: null });
  assert.match(html, /데이터 없음/);
  assert.doesNotMatch(html, /0%|0건/);
});

test("서비스 로그에 원본 ID와 트레이스 링크를 표시하고 빈 목록과 만료를 구분한다", () => {
  const line = render(LogTable, fixture("error-line"));
  assert.match(line, /184467/);
  assert.match(line, /13:12/);
  assert.match(line, /흐름 보기/);
  assert.doesNotMatch(line, /exception.message|KeyError/);
  const empty = render(LogTable, { logs: [], expired: false });
  assert.match(empty, /로그 없음/);
  assert.doesNotMatch(empty, /보관 기간 지남/);
  assert.match(render(LogTable, fixture("expired")), /보관 기간 지남/);
});

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import test from "node:test";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";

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

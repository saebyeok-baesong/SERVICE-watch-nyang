"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";

import { Card, Pill } from "../_components/Shell";
import { LOGS, kst, type Category, type LogEvent } from "../_data";

const CATS: { v: Category | "all"; l: string }[] = [
  { v: "all", l: "전체" },
  { v: "security", l: "보안" },
  { v: "audit", l: "감사" },
  { v: "application", l: "서비스" },
  { v: "infrastructure", l: "인프라" },
];
const LEVELS = ["all", "INFO", "WARN", "ERROR"] as const;
const REASONS = ["장애 대응 확인", "보안 사건 조사", "보고서 근거 검증", "기타(직접 입력)"];

const levelTone = (l: string) => (l === "ERROR" || l === "FATAL" ? "danger" : l === "WARN" ? "warn" : "mute");

export function LogsView() {
  const params = useSearchParams();
  const incident = params.get("incident");
  const [cat, setCat] = useState<Category | "all">("all");
  const [level, setLevel] = useState<(typeof LEVELS)[number]>("all");
  const [q, setQ] = useState("");
  const [selected, setSelected] = useState<string | null>(params.get("event"));

  const rows = useMemo(
    () =>
      LOGS.filter((l) => (cat === "all" ? true : l.category === cat))
        .filter((l) => (level === "all" ? true : l.level === level))
        .filter((l) => (incident ? l.incident_id === incident : true))
        .filter((l) => (q ? [l.event_name, l.event_id, l.ip_ref, l.actor_ref, l.incident_id].join(" ").toLowerCase().includes(q.toLowerCase()) : true))
        .sort((a, b) => b.timestamp.localeCompare(a.timestamp)),
    [cat, level, q, incident],
  );
  const current = LOGS.find((l) => l.event_id === selected) ?? null;

  return (
    <>

      {incident ? (
        <p className="mb-3 flex items-center gap-2 text-sm">
          <Pill tone="info">{incident}</Pill> 근거 로그만 보는 중
          <Link href="/watch/logs" className="text-xs underline underline-offset-2">
            필터 해제
          </Link>
        </p>
      ) : null}

      <Card className="mb-4 flex flex-wrap items-end gap-3">
        <fieldset>
          <legend className="mb-1 text-xs text-(--wn-muted)">영역</legend>
          <div className="flex flex-wrap gap-1">
            {CATS.map((c) => (
              <button
                key={c.v}
                type="button"
                aria-pressed={cat === c.v}
                onClick={() => setCat(c.v)}
                className={`rounded border px-3 py-1 text-xs ${cat === c.v ? "border-(--wn-navy) bg-(--wn-navy) text-(--wn-cream)" : "border-(--wn-line) bg-white"}`}
              >
                {c.l}
              </button>
            ))}
          </div>
        </fieldset>
        <label className="text-xs text-(--wn-muted)">
          심각도
          <select value={level} onChange={(e) => setLevel(e.target.value as (typeof LEVELS)[number])} className="mt-1 block rounded border border-(--wn-line) bg-white px-2 py-1.5 text-sm text-(--wn-ink)">
            {LEVELS.map((l) => (
              <option key={l} value={l}>
                {l === "all" ? "전체" : l}
              </option>
            ))}
          </select>
        </label>
        <label className="min-w-48 flex-1 text-xs text-(--wn-muted)">
          검색 (이벤트 이름·event_id·토큰·장애 번호)
          <input value={q} onChange={(e) => setQ(e.target.value)} className="mt-1 block w-full rounded border border-(--wn-line) bg-white px-3 py-1.5 text-sm text-(--wn-ink)" placeholder="예: login_failed" />
        </label>
      </Card>

      <div className="grid gap-4 xl:grid-cols-5">
        <Card className="overflow-x-auto p-0 xl:col-span-3">
          <table className="w-full text-left text-sm">
            <caption className="sr-only">로그 목록</caption>
            <thead className="border-b border-(--wn-line) bg-(--wn-cream)/50 text-xs text-(--wn-muted)">
              <tr>
                <th scope="col" className="px-3 py-2 font-medium">시각(KST)</th>
                <th scope="col" className="px-3 py-2 font-medium">이벤트</th>
                <th scope="col" className="px-3 py-2 font-medium">심각도</th>
                <th scope="col" className="px-3 py-2 font-medium">결과</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((l) => (
                <tr key={l.event_id} className={`border-b border-(--wn-line) last:border-0 ${selected === l.event_id ? "bg-(--wn-peri)/10" : ""}`}>
                  <td className="whitespace-nowrap px-3 py-2 tabular-nums text-xs">{kst(l.timestamp)}</td>
                  <td className="px-3 py-2">
                    <button type="button" onClick={() => setSelected(l.event_id)} className="text-left font-medium text-(--wn-navy) underline-offset-2 hover:underline">
                      {l.event_name}
                    </button>
                    <p className="text-xs text-(--wn-muted)">{l.category}{l.incident_id ? ` · ${l.incident_id}` : ""}</p>
                  </td>
                  <td className="px-3 py-2">
                    <Pill tone={levelTone(l.level)}>{l.level}</Pill>
                  </td>
                  <td className="px-3 py-2 text-xs">{l.outcome}</td>
                </tr>
              ))}
              {rows.length === 0 ? (
                <tr>
                  <td colSpan={4} className="px-3 py-10 text-center text-sm text-(--wn-muted)">
                    조건에 맞는 로그가 없습니다.
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </Card>

        <div className="xl:col-span-2">{current ? <Detail key={current.event_id} log={current} onClose={() => setSelected(null)} /> : <Card className="text-sm text-(--wn-muted)">로그를 선택하세요.</Card>}</div>
      </div>
    </>
  );
}

function Row({ k, v }: { k: string; v?: string | number | null }) {
  if (v === undefined) return null;
  return (
    <div className="flex gap-3 border-b border-(--wn-line) py-1.5 text-sm last:border-0">
      <dt className="w-32 shrink-0 font-mono text-xs text-(--wn-muted)">{k}</dt>
      <dd className="min-w-0 break-all">{v === null ? <span className="text-(--wn-muted)">null</span> : v}</dd>
    </div>
  );
}

function Detail({ log, onClose }: { log: LogEvent; onClose: () => void }) {
  const [asking, setAsking] = useState(false);
  const [reason, setReason] = useState(REASONS[0]);
  const [done, setDone] = useState(false);
  return (
    <Card>
      <div className="mb-2 flex items-start justify-between gap-2">
        <h2 className="text-base font-semibold">{log.event_name}</h2>
        <button type="button" onClick={onClose} className="text-xs text-(--wn-muted) underline">닫기</button>
      </div>
      {log.note ? <p className="mb-2 rounded bg-(--wn-cream) px-3 py-2 text-xs text-(--wn-navy)">{log.note}</p> : null}
      <dl>
        <Row k="event_id" v={log.event_id} />
        <Row k="timestamp" v={log.timestamp} />
        <Row k="(KST)" v={kst(log.timestamp)} />
        <Row k="service" v={log.service} />
        <Row k="environment" v={log.environment} />
        <Row k="source" v={log.source} />
        <Row k="category" v={log.category} />
        <Row k="level" v={log.level} />
        <Row k="outcome" v={log.outcome} />
        <Row k="actor.ref" v={log.actor_ref} />
        <Row k="ip.ref" v={log.ip_ref} />
        <Row k="http" v={log.http ? `${log.http.method} ${log.http.route} → ${log.http.status_code} (${log.http.duration_ms}ms)` : undefined} />
        <Row k="error.code" v={log.error_code} />
        <Row k="rule_id" v={log.rule_id} />
        <Row k="resource.ref" v={log.resource_ref} />
        <Row k="incident_id" v={log.incident_id} />
      </dl>

      <div className="mt-4 rounded border border-(--wn-line) p-3">
        <p className="text-sm font-medium">가려진 값 원문 보기</p>
        <p className="mt-1 text-xs text-(--wn-muted)">보안·인프라 담당만 가능. 사유를 고르면 조회 기록이 남습니다.</p>
        {!asking && !done ? (
          <button type="button" onClick={() => setAsking(true)} className="mt-2 rounded border border-(--wn-navy) px-3 py-1.5 text-xs font-medium text-(--wn-navy)">
            사유 선택하고 보기
          </button>
        ) : null}
        {asking && !done ? (
          <div className="mt-2 flex flex-wrap items-end gap-2">
            <label className="text-xs text-(--wn-muted)">
              사유
              <select value={reason} onChange={(e) => setReason(e.target.value)} className="mt-1 block rounded border border-(--wn-line) bg-white px-2 py-1.5 text-sm text-(--wn-ink)">
                {REASONS.map((r) => (
                  <option key={r}>{r}</option>
                ))}
              </select>
            </label>
            <button type="button" onClick={() => { setDone(true); setAsking(false); }} className="rounded bg-(--wn-navy) px-3 py-1.5 text-xs font-medium text-(--wn-cream)">
              조회 기록 남기고 보기
            </button>
          </div>
        ) : null}
        {done ? <p className="mt-2 text-xs text-(--wn-ok)">조회 기록을 남겼습니다. 사유: {reason}</p> : null}
      </div>
    </Card>
  );
}

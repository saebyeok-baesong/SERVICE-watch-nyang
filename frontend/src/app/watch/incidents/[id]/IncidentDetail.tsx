"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import Link from "next/link";

import { errorMessage } from "@/meerkit";

import { Card } from "../../_components/Shell";
import { readReport, useWatchReadAccess } from "../../_components/readAccess";
import { kst } from "../../_data";
import type { HomeIncident } from "../../homeData";
import { localLogsHref } from "../../logs/paths";

type Entry = { time: string; role: string; summary: string };
type Evidence = Entry & { source_id: string; event: string };
type Detail = Omit<HomeIncident, "earlier" | "status"> & {
  status: HomeIncident["status"] | "unknown";
  service: string; occurred_at: string | null; resolved_at: string | null;
  recovery_confirmed: boolean; impact: string; history: Entry[]; events: Evidence[];
};

const statusName = { investigating: "조사 중", mitigating: "조치 중", resolved: "복구 완료", closed: "종결", unknown: "확인 필요" };
const severityName: Record<string, string> = { critical: "심각", high: "높음", medium: "보통", low: "낮음" };
const entryName: Record<string, string> = {
  detection: "탐지", action: "조치", recovery: "복구 확인", evidence: "근거", context: "관련 기록",
  analysis: "분석", note: "메모", update: "경과", recovery_check: "복구 점검",
};
const link = "font-medium text-(--wn-navy) underline underline-offset-2";
const muted = "text-sm text-(--wn-muted)";

function Timeline({ incident }: { incident: Detail }) {
  const items = [...incident.history];
  for (const event of incident.events) {
    if (!["detection", "action", "recovery", "recovery_check"].includes(event.role)) continue;
    if (!items.some(item => item.role === event.role && item.summary === event.summary && Date.parse(item.time) === Date.parse(event.time))) {
      items.push(event);
    }
  }
  const grouped = new Map<string, Entry[]>();
  for (const item of items.sort((a, b) => Date.parse(a.time) - Date.parse(b.time))) {
    const at = kst(item.time);
    grouped.set(at, [...(grouped.get(at) ?? []), item]);
  }
  return (
    <section className="border-t border-(--wn-line) pt-4">
      <h3 className="mb-2 text-base font-semibold">탐지·조치 이력</h3>
      {grouped.size ? <ol className="divide-y divide-(--wn-line)">
        {Array.from(grouped, ([at, entries]) => (
          <li key={at} className="grid gap-2 py-2.5 sm:grid-cols-[10.5rem_1fr]">
            <time className="text-sm tabular-nums text-(--wn-muted)">{at}</time>
            <div className="space-y-2">
              {entries.map((entry, index) => (
                <div key={index} className="grid grid-cols-[4.5rem_1fr] gap-2 text-sm">
                  <span className={entry.role === "recovery" ? "font-medium text-(--wn-ok)" : "font-medium text-(--wn-navy)"}>
                    {entryName[entry.role] ?? "기록"}
                  </span>
                  <p className="wrap-anywhere">{entry.summary}</p>
                </div>
              ))}
            </div>
          </li>
        ))}
      </ol> : <p className={muted}>등록된 이력이 없습니다.</p>}
    </section>
  );
}

function EvidenceList({ incident }: { incident: Detail }) {
  return (
    <Card>
      <header className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="font-semibold">근거 로그 <span className={muted}>{incident.events.length}건</span></h3>
        <Link href={localLogsHref(incident.incident_id, incident.domain)} className={`text-sm ${link}`}>
          {incident.domain === "security" ? "보안" : "인프라"} 로그에서 보기
        </Link>
      </header>
      {incident.events.length ? <ul className="mt-2 divide-y divide-(--wn-line)">
        {incident.events.map(event => (
          <li key={event.source_id} className="py-2.5">
            <details>
              <summary className="cursor-pointer text-sm">
                <time dateTime={event.time} className="mr-3 tabular-nums text-(--wn-muted)">{kst(event.time)}</time>
                <span className="wrap-anywhere">{event.summary}</span>
              </summary>
              <p className="mt-1 ml-4 text-xs break-all text-(--wn-muted)">이벤트명 {event.event} · 이벤트 ID {event.source_id}</p>
            </details>
          </li>
        ))}
      </ul> : <p className={`mt-3 ${muted}`}>연결된 근거 로그가 없습니다.</p>}
    </Card>
  );
}

export function IncidentDetail({ number }: { number: string }) {
  const access = useWatchReadAccess();
  const query = useQuery({
    queryKey: ["watch", "incident", access.scope, number],
    queryFn: ({ signal }) => readReport<Detail>("/incidents/" + encodeURIComponent(number), { signal }),
    enabled: access.canRead,
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
  const incident = access.canRead && query.isSuccess ? query.data : null;
  const back = <Link href="/watch?incidents=open#home-incident-list"
    className={`mb-4 inline-flex items-center gap-1.5 hover:underline ${muted}`}><ArrowLeft size={15} />사건 목록으로 돌아가기</Link>;
  if (!incident) return <>{back}<Card className="text-sm">
    {query.isError ? <div role="alert">{errorMessage(query.error)}
        <button className={`ml-3 ${link}`} onClick={() => void query.refetch()}>다시 조회</button></div>
      : access.accountUnavailable ? "계정 정보를 확인할 수 없습니다." : "사건을 조회하고 있습니다."}
  </Card></>;

  const fields = [
    ["서비스", incident.service], ["심각도", incident.severity && (severityName[incident.severity] ?? incident.severity)],
    ["발생 시각", incident.occurred_at && kst(incident.occurred_at)], ["탐지 시각", kst(incident.detected_at)],
    ["복구 시각", incident.resolved_at && kst(incident.resolved_at)], ["복구 근거", incident.recovery_confirmed ? "확인 완료" : "미확인"],
  ];
  return <>
    {back}
    <div className="space-y-4">
      <Card className="space-y-4">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className={muted}>{incident.domain === "security" ? "보안 사건" : "인프라 장애"} · {incident.incident_id}</p>
            <h2 className="mt-1 text-lg font-semibold wrap-anywhere">{incident.title}</h2>
          </div>
          <strong className={incident.recovery_confirmed ? "text-(--wn-ok)" : "text-(--wn-warn)"}>{statusName[incident.status]}</strong>
        </header>
        <dl className="grid gap-x-8 gap-y-3 border-t border-(--wn-line) pt-4 text-sm sm:grid-cols-2">
          {fields.map(([label, value]) => <div className="grid grid-cols-[5.5rem_1fr] gap-2" key={label}>
            <dt className="text-(--wn-muted)">{label}</dt><dd className="tabular-nums wrap-anywhere">{value || "미기록"}</dd>
          </div>)}
          <div className="grid grid-cols-[5.5rem_1fr] gap-2 sm:col-span-2">
            <dt className="text-(--wn-muted)">영향 범위</dt><dd className="wrap-anywhere">{incident.impact || "확인 필요"}</dd>
          </div>
        </dl>
        <Timeline incident={incident} />
      </Card>
      <EvidenceList incident={incident} />
    </div>
  </>;
}

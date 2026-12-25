import { isAxiosError } from "axios";
import { ChevronDown } from "lucide-react";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";

import { docNo } from "../../_data";
import { metricText, OPERATING_METRICS, useOperatingMetricComparison } from "../../homeData";
import { homeReportStatus } from "../../HomeReports";
import { reportDisplayTitle } from "../../reportTitle";
import type { ReportEvidence } from "./ReportAnalysis";

type IncidentInfoData = {
  incident_id: string;
  domain: "security" | "infrastructure";
  target: string;
  status: string;
  severity: string | null;
  detected_at: string;
  resolved_at: string | null;
};

export type ReportDocumentData = {
  report_no: string;
  kind: "daily" | "incident";
  report_date: string | null;
  revision_no: number;
  title: string;
  status: string;
  pending_step: number | null;
  resubmitted?: boolean;
  report_stage: string | null;
  approved_at?: string;
  can_download?: boolean;
  rejection_reason?: string | null;
  source_type?: string;
  body_markdown: string;
  appendix_markdown: string | null;
  incident_info?: IncidentInfoData | null;
};

export type TimelineLayout = "standard" | "incident";

const STAGES: Record<string, string> = { initial: "1보", progress: "경과보", final: "최종보" };
const INCIDENT_STATUS: Record<string, string> = {
  investigating: "조사 중", mitigating: "조치 중", resolved: "복구 완료", closed: "종결", unknown: "확인 필요",
};
const INCIDENT_TIME_KST = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul", month: "long", day: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
const INCIDENT_HEADINGS: Record<string, string> = {
  요약: "사건 개요",
  "사건 요약": "사건 개요",
  "장애 요약": "사건 개요",
  "핵심 이슈": "발생 경위 및 주요 이슈",
  "조치 결과": "대응 조치 및 결과",
  "조치 및 복구 확인": "대응 조치 및 복구 확인",
};
const DAILY_BODY_HEADINGS = ["요약", "핵심 이슈", "조치 결과", "확인 필요"] as const;
const URGENT_ANALYSIS_HEADINGS = ["탐지", "분석 판단", "영향 범위", "조치와 복구 확인"] as const;
type DailyBodyHeading = (typeof DAILY_BODY_HEADINGS)[number];
const DAILY_BODY_LABELS = new Map<string, DailyBodyHeading>([
  ["요약", "요약"],
  ["핵심이슈", "핵심 이슈"],
  ["조치", "조치 결과"],
  ["조치결과", "조치 결과"],
  ["확인사항", "확인 필요"],
  ["확인필요", "확인 필요"],
  ["추가확인사항", "확인 필요"],
  ["담당자확인사항", "확인 필요"],
  ["사람판단필요사항", "확인 필요"],
]);
const PAPER = "wn-card-surface border border-(--wn-line) bg-white px-5 py-7 sm:px-10 sm:py-9 lg:px-14";

function headingKey(heading: string) {
  return heading.replace(/\s+/g, "");
}

function incidentTime(timestamp: string | null) {
  if (!timestamp) return null;
  const date = new Date(timestamp);
  return Number.isNaN(date.getTime()) ? null : <time dateTime={timestamp}>{INCIDENT_TIME_KST.format(date)} KST</time>;
}

function IncidentInfo({ incident }: { incident: IncidentInfoData }) {
  const fields = [
    { name: "사건 번호", value: <span className="font-mono text-xs">{incident.incident_id}</span> },
    { name: "영역", value: incident.domain === "security" ? "보안" : "인프라" },
    { name: "대상", value: incident.target },
    { name: "등급", value: incident.severity },
    { name: "최초 탐지", value: incidentTime(incident.detected_at) },
    { name: "복구 확인", value: incidentTime(incident.resolved_at) },
  ];

  return <section aria-labelledby="report-incident-title" className="py-5 sm:py-6">
    <div className="wn-card-surface border border-(--wn-line) bg-white px-4 py-3">
      <div className="mb-3 flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h2 id="report-incident-title" className="text-lg font-semibold tracking-tight sm:text-xl">사건 정보</h2>
        <span className={`text-xs font-semibold ${incident.status === "resolved" ? "text-(--wn-ok)" : "text-(--wn-muted)"}`}>
          {INCIDENT_STATUS[incident.status] ?? "확인 필요"}
        </span>
      </div>
      <dl className="grid grid-cols-2 gap-x-3 text-sm sm:gap-x-6">
        {fields.map(({ name, value }) => (
          <div key={name} className="grid min-w-0 items-baseline gap-x-2 gap-y-0.5 border-t border-(--wn-line) py-2 sm:grid-cols-[5.5rem_minmax(0,1fr)]">
            <dt className="font-medium text-(--wn-muted)">{name}</dt>
            <dd className="min-w-0 wrap-anywhere">{value ?? "—"}</dd>
          </div>
        ))}
      </dl>
    </div>
  </section>;
}

function bodySections(markdown: string, redundantTitles: Set<string>) {
  const sections: { heading: string; lines: string[] }[] = [{ heading: "", lines: [] }];
  let current = sections[0];
  for (const line of markdown.split(/\r?\n/)) {
    const heading = /^(#{1,2})\s+(.+?)\s*$/.exec(line);
    if (heading) {
      if (heading[1] === "#" && redundantTitles.has(heading[2])) continue;
      current = { heading: heading[2], lines: [] };
      sections.push(current);
    } else {
      current.lines.push(line);
    }
  }
  return sections.map(({ heading, lines }) => ({ heading, text: lines.join("\n").trim() }))
    .filter(section => section.heading || section.text);
}

function dailyBodySections(sections: ReturnType<typeof bodySections>) {
  const paragraphs = new Map<DailyBodyHeading, string[]>(DAILY_BODY_HEADINGS.map(heading => [heading, []]));
  for (const { heading, text } of sections) {
    if (!text) continue;
    const label = heading ? DAILY_BODY_LABELS.get(headingKey(heading)) : "요약";
    paragraphs.get(label ?? "핵심 이슈")?.push(label ? text : `### ${heading}\n${text}`);
  }
  return DAILY_BODY_HEADINGS.map(heading => ({ heading, text: paragraphs.get(heading)?.join("\n\n") ?? "" }));
}

function DailyReportMetrics({ reportDate, citationLabels }: { reportDate: string; citationLabels: string[] }) {
  const metrics = useOperatingMetricComparison(reportDate, "report");
  const previous = new Date(`${reportDate}T00:00:00Z`);
  previous.setUTCDate(previous.getUTCDate() - 1);
  const previousDate = previous.toISOString().slice(0, 10);

  return (
    <section aria-labelledby="report-metrics-title" className="pt-5 sm:pt-6">
      <div className="mb-3 flex flex-wrap items-baseline gap-x-4 gap-y-2">
        <h2 id="report-metrics-title" className="text-lg font-semibold tracking-tight sm:text-xl">운영 지표</h2>
        {citationLabels.length > 0 ? (
          <nav aria-label="운영 지표 관련 근거" className="flex flex-wrap gap-1.5">
            {citationLabels.map(label => (
              <a key={label} href={`#${label}`} className="rounded bg-[#f2ece4] px-1.5 py-0.5 text-xs font-medium whitespace-nowrap text-(--wn-navy) hover:underline">
                {label}
              </a>
            ))}
          </nav>
        ) : null}
      </div>
      {metrics.isPending ? <p role="status" className="pb-5 text-sm text-(--wn-muted) sm:pb-6">운영지표를 불러오고 있습니다.</p>
        : metrics.isError ? <div className="pb-5 text-sm sm:pb-6">
          <p role="alert" className="text-(--wn-danger)">
            {isAxiosError(metrics.error) && metrics.error.response?.headers["x-watch-error"] === "SOURCE_NOT_CONFIGURED"
              ? "운영 지표 조회 연동 전입니다. 저장된 보고서와 인용 근거는 확인할 수 있습니다."
              : "운영지표를 불러오지 못했습니다."}
          </p>
          <button type="button" onClick={() => { void metrics.refetch(); }} className="mt-2 text-(--wn-navy) underline">다시 불러오기</button>
        </div>
        : <table aria-labelledby="report-metrics-title" className="w-full table-fixed border-collapse text-sm">
          <thead className="border-b border-(--wn-line) bg-(--wn-paper) text-(--wn-muted)">
            <tr>
              <th scope="col" className="w-2/5 px-2 py-2 text-left font-medium sm:px-3">지표</th>
              <th scope="col" className="px-1 py-2 text-center font-medium">
                <time dateTime={reportDate} className="block text-xs tabular-nums">{reportDate}</time>
              </th>
              <th scope="col" className="px-1 py-2 text-center font-medium">
                <time dateTime={previousDate} className="block text-xs tabular-nums">{previousDate}</time>
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-(--wn-line)">
            {OPERATING_METRICS.map(({ key, name, unit }) => {
              const earlier = metrics.data.previous_metrics.find(row => row.metric_name === key && row.status === "available");
              const latest = metrics.data.metrics.find(row => row.metric_name === key && row.status === "available");
              return <tr key={key}>
                <th scope="row" className="px-2 py-2.5 text-left font-medium sm:px-3">{name}</th>
                <td className="px-1 py-2.5 text-center font-semibold tabular-nums">{metricText(latest?.value, unit) ?? "—"}</td>
                <td className="px-1 py-2.5 text-center tabular-nums">{metricText(earlier?.value, unit) ?? "—"}</td>
              </tr>;
            })}
          </tbody>
        </table>}
    </section>
  );
}

function EvidenceSection({ evidence, renderEvidence }: {
  evidence: ReportEvidence[];
  renderEvidence: (item: ReportEvidence) => ReactNode;
}) {
  const list = useRef<HTMLUListElement>(null);
  const listId = useId();
  const [expanded, setExpanded] = useState(false);
  const hasDetails = evidence.some(item => item.detail);

  useEffect(() => {
    const node = list.current;
    if (!node || !hasDetails) return;
    // Native details toggle events do not bubble. Keep the group button in sync with individual changes.
    const sync = () => setExpanded(!node.querySelector("details:not([open])"));
    node.addEventListener("toggle", sync, true);
    return () => node.removeEventListener("toggle", sync, true);
  }, [hasDetails]);

  function toggleAll() {
    const next = !expanded;
    list.current?.querySelectorAll("details").forEach(detail => { detail.open = next; });
    setExpanded(next);
  }

  return (
    <section id="report-evidence" aria-labelledby="report-evidence-title" className={`${PAPER} mt-5 scroll-mt-4`}>
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 border-b border-(--wn-line) pb-3">
        <h2 id="report-evidence-title" className="text-xl font-semibold">인용 근거</h2>
        <span className="text-sm text-(--wn-muted)">{evidence.length}건</span>
        {hasDetails && (
          <button type="button" aria-controls={listId} aria-expanded={expanded} onClick={toggleAll}
            className="ml-auto inline-flex items-center gap-1 rounded px-2 py-1 text-xs font-medium text-(--wn-navy) hover:bg-(--wn-paper)">
            {expanded ? "전체 접기" : "자세히 보기"}
            <ChevronDown className={`size-3.5 ${expanded ? "rotate-180" : ""}`} aria-hidden />
          </button>
        )}
      </div>
      {evidence.length ? (
        <ul ref={list} id={listId}
          className="grid gap-x-8 lg:grid-cols-2 [&>li]:border-(--wn-line) [&>li+li]:border-t lg:[&>li:nth-child(2)]:border-t-0">
          {evidence.map(renderEvidence)}
        </ul>
      ) : <p className="mt-4 text-sm text-(--wn-muted)">이 문서에 저장된 인용 근거가 없습니다.</p>}
    </section>
  );
}

export function ReportDocument({ report, evidence, approvedTime, alignNavigationWithTabs, renderText, renderEvidence }: {
  report: ReportDocumentData;
  evidence: ReportEvidence[];
  approvedTime?: string;
  alignNavigationWithTabs: boolean;
  renderText: (text: string, references: Set<string>, timeline?: TimelineLayout) => ReactNode;
  renderEvidence: (item: ReportEvidence) => ReactNode;
}) {
  const daily = report.kind === "daily";
  const hasIncidentTimeline = !daily && report.report_stage === "final";
  const incidentInfo = hasIncidentTimeline ? report.incident_info : null;
  const kind = daily ? "일일 종합 보고서" : "긴급 장애 조치 보고서";
  const stage = report.report_stage ? STAGES[report.report_stage] : null;
  const incidentNo = /^RPT-I-((?:INC|INF|SEC)-\d{8}-\d{3})$/.exec(report.report_no)?.[1];
  const number = docNo(report.report_no, report.revision_no);
  const status = report.status === "approved" ? "결재 완료" : homeReportStatus(report);
  const references = new Set(evidence.map(item => item.ref_label));
  const displayTitle = reportDisplayTitle(report);
  const redundantTitles = new Set([report.title, displayTitle, kind]);
  const storedSections = bodySections(report.body_markdown, redundantTitles);
  const reportDate = daily ? report.report_date : null;
  const isMetricsSection = ({ heading }: { heading: string }) => reportDate !== null && headingKey(heading) === "운영지표";
  const isRejectionSection = ({ heading }: { heading: string }) => daily && headingKey(heading) === "반려사유";
  const visibleSections = storedSections.filter(section => !isMetricsSection(section) && !isRejectionSection(section));
  const hasIncidentAnalysis = hasIncidentTimeline
    && URGENT_ANALYSIS_HEADINGS.every((heading, index) =>
      visibleSections[index]?.heading === heading && Boolean(visibleSections[index]?.text));
  const analysisSections = hasIncidentAnalysis ? visibleSections.slice(0, URGENT_ANALYSIS_HEADINGS.length) : [];
  const sections = daily ? dailyBodySections(visibleSections) : visibleSections.slice(analysisSections.length);
  const rejected = report.status === "rejected";
  const legacyReason = rejected ? storedSections.filter(isRejectionSection).map(section => section.text).join("\n\n").trim() : "";
  const metricCitations = new Set<string>();
  for (const section of storedSections.filter(isMetricsSection)) {
    for (const [, label] of section.text.matchAll(/\[(근거-\d+)\]/g)) {
      if (references.has(label)) metricCitations.add(label);
    }
  }
  const appendix = report.appendix_markdown?.trim() ?? "";

  return <div className="max-w-[980px]">
    <nav aria-label="문서 내 이동"
      className={`mb-3 flex flex-wrap gap-x-5 gap-y-2 text-sm font-medium text-(--wn-navy) ${alignNavigationWithTabs ? "ps-3" : ""}`}>
      <a className="underline-offset-4 hover:underline" href="#report-body">본문</a>
      {appendix ? <a className="underline-offset-4 hover:underline" href="#report-appendix">
        {hasIncidentTimeline ? "사건 타임라인" : "별첨"}
      </a> : null}
      <a className="underline-offset-4 hover:underline" href="#report-evidence">인용 근거 {evidence.length}건</a>
    </nav>

    <article id="report-body" aria-labelledby="report-document-title"
      className={`${PAPER} scroll-mt-4 border-t-4 border-t-(--wn-navy)`}>
      <header className="border-b border-(--wn-line) pb-5 sm:pb-6">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <p className="text-sm font-semibold text-(--wn-navy)">{kind}{stage ? ` · ${stage}` : ""}</p>
          <span className={`rounded border px-2 py-0.5 text-xs font-semibold ${report.status === "rejected"
            ? "border-[#eac5be] bg-[#fff1ef] text-(--wn-danger)"
            : "border-(--wn-line) bg-(--wn-paper) text-(--wn-ink)"}`}>
            {status}
          </span>
        </div>
        <h1 id="report-document-title" className="mt-2 text-base leading-tight font-bold tracking-tight wrap-anywhere break-keep sm:text-2xl">
          {displayTitle}
        </h1>
        <dl className="mt-4 grid gap-x-10 gap-y-2 text-sm sm:grid-cols-2">
          <div className="flex flex-wrap items-baseline gap-x-3">
            <dt className="font-medium text-(--wn-muted)">문서 번호</dt>
            <dd className="font-mono text-xs wrap-anywhere">{number}</dd>
          </div>
          {daily && report.report_date ? <div className="flex flex-wrap items-baseline gap-x-3">
            <dt className="font-medium text-(--wn-muted)">집계 기준일</dt>
            <dd><time dateTime={report.report_date}>{report.report_date}</time> <span className="text-xs text-(--wn-muted)">00:00~23:59 (KST)</span></dd>
          </div> : null}
          {!daily && incidentNo && !incidentInfo ? <div className="flex flex-wrap items-baseline gap-x-3">
            <dt className="font-medium text-(--wn-muted)">사건 번호</dt>
            <dd className="font-mono text-xs wrap-anywhere">{incidentNo}</dd>
          </div> : null}
          {report.approved_at && approvedTime ? <div className="flex flex-wrap items-baseline gap-x-3">
            <dt className="font-medium text-(--wn-muted)">승인 시각</dt>
            <dd><time dateTime={report.approved_at}>{approvedTime}</time></dd>
          </div> : null}
        </dl>
      </header>
      <div className="divide-y divide-(--wn-line)">
        {reportDate ? <DailyReportMetrics reportDate={reportDate} citationLabels={[...metricCitations]} /> : null}
        {incidentInfo ? <IncidentInfo incident={incidentInfo} /> : null}
        {hasIncidentAnalysis ? <section aria-labelledby="report-analysis-title" className="py-5 sm:py-6">
          <h2 id="report-analysis-title" className="mb-3 text-lg font-semibold tracking-tight sm:text-xl">사건 요약 및 분석</h2>
          <div className="wn-card-surface grid divide-y divide-(--wn-line) border border-(--wn-line) bg-(--wn-paper) md:grid-cols-2 md:divide-y-0">
            {analysisSections.map(({ heading, text }) => (
              <section key={heading} className="min-w-0 border-(--wn-line) px-4 py-3 md:odd:border-r md:[&:nth-child(-n+2)]:border-b">
                <h3 className="mb-1 text-sm font-semibold text-(--wn-navy)">{heading}</h3>
                {renderText(text, references)}
              </section>
            ))}
          </div>
        </section> : null}
        {sections.map(({ heading, text }, index) => (
          <section key={index} className="py-5 last:pb-0 sm:py-6">
            {heading ? <h2 className="mb-2.5 text-lg leading-snug font-semibold tracking-tight text-(--wn-ink) sm:text-xl">
              {daily ? heading : INCIDENT_HEADINGS[heading] ?? heading}
            </h2> : null}
            {text ? renderText(text, references) : daily ? <p className="text-sm text-(--wn-muted)">기록된 내용이 없습니다.</p> : null}
          </section>
        ))}
        {rejected ? (
          <section aria-labelledby="report-rejection-title" className="py-5 last:pb-0 sm:py-6">
            <h2 id="report-rejection-title" className="mb-2.5 text-lg font-semibold tracking-tight text-(--wn-danger) sm:text-xl">반려 사유</h2>
            {report.rejection_reason
              ? <p className="text-sm leading-7 wrap-anywhere whitespace-pre-wrap">{report.rejection_reason}</p>
              : legacyReason ? renderText(legacyReason, references)
                : <p className="text-sm text-(--wn-muted)">저장된 반려 사유가 없습니다.</p>}
          </section>
        ) : null}
        {!daily && storedSections.length === 0 ? <p className="pt-5 text-sm text-(--wn-muted)">저장된 본문이 없습니다.</p> : null}
      </div>
    </article>

    {appendix ? <section id="report-appendix" aria-labelledby="report-appendix-title" className={`${PAPER} mt-5 scroll-mt-4`}>
      <h2 id="report-appendix-title" className="mb-4 border-b border-(--wn-line) pb-3 text-xl font-semibold">
        {daily ? "별첨 · 상세 기록" : hasIncidentTimeline ? "별첨 · 사건 타임라인" : "별첨 · 사건 경과"}
      </h2>
      {renderText(appendix.replace(/^#{1,2}\s+별첨[^\S\n]*\r?\n/, ""), references, hasIncidentTimeline ? "incident" : "standard")}
    </section> : null}

    <EvidenceSection key={number} evidence={evidence} renderEvidence={renderEvidence} />
  </div>;
}

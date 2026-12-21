"use client";

import { useQuery } from "@tanstack/react-query";
import { isAxiosError } from "axios";
import Link from "next/link";
import { useRef, useState, type ReactNode } from "react";

import { useAuthDialog } from "@/meerkit";
import { IncidentColumns } from "./_components/IncidentColumns";
import { PreviewBar } from "./_components/PreviewBar";
import { localReadOnlyPreview, readWatch, useWatchReadAccess } from "./_components/readAccess";
import { useRole } from "./_components/Shell";
import { ROLES, ROLE_AREA, docNo, type Role } from "./_data";
import { isHomeDatabaseUnavailable, useHomeCollectionOverview, type HomeIncident, type HomeIncidents, type HomeMetricComparison, type MetricValue } from "./homeData";
import { groupHomeReports, HomeReportProgress, homeReportHref, homeReportStatus, homeReportTitle, type HomeReport } from "./HomeReports";

const COLLECTION_TARGETS = [
  { key: "infrastructure", name: "인프라 로그" },
  { key: "security", name: "보안 로그" },
  { key: "security_incident", name: "보안 사건" },
] as const;
const COLLECTION_STATUS = {
  complete: { label: "조회 완료", tone: "text-(--wn-ok)", border: "border-[#c8dfd2] bg-[#eaf5ef]" },
  check: { label: "확인 필요", tone: "text-[#885321]", border: "border-[#ead7be] bg-[#fcf1e3]" },
  failed: { label: "조회 실패", tone: "text-(--wn-danger)", border: "border-[#eac5be] bg-[#fff1ef]" },
  pending: { label: "상태 확인 중", tone: "text-(--wn-muted)", border: "border-(--wn-line) bg-(--wn-paper)" },
  scheduled: { label: "조회 예정", tone: "text-(--wn-muted)", border: "border-(--wn-line) bg-(--wn-paper)" },
  waiting: { label: "조회 대기", tone: "text-(--wn-muted)", border: "border-(--wn-line) bg-(--wn-paper)" },
  running: { label: "조회 중", tone: "text-(--wn-navy)", border: "border-(--wn-line) bg-(--wn-paper)" },
} as const;
const receivedKst = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});

const INCIDENT_AREA = { security: "보안", infrastructure: "인프라" } as const;
const INCIDENT_STATUS = { investigating: "조사 중", mitigating: "조치 중", resolved: "복구 완료", closed: "종결" } as const;
const INCIDENT_SEVERITY: Record<string, string> = { critical: "심각", high: "높음", medium: "보통", low: "낮음" };
const HOME_METRICS = [
  { key: "request_count", name: "전체 요청 수", unit: "건" },
  { key: "http_5xx_rate", name: "서버 오류율 (5xx)", unit: "%" },
  { key: "login_failure_count", name: "로그인 실패", unit: "건", security: true },
] as const;

function metricText(value: MetricValue | undefined, unit: "건" | "%") {
  if (value == null) return null;
  const number = Number(value);
  if (!Number.isFinite(number)) return null;
  const precision = unit === "%" ? { minimumFractionDigits: 2, maximumFractionDigits: 2 } : undefined;
  return number.toLocaleString("ko-KR", precision) + unit;
}

const outlineButton = "rounded border border-(--wn-line) bg-white px-3 py-1 text-xs text-(--wn-navy) hover:bg-(--wn-paper)";
const textLink = "text-(--wn-navy) underline underline-offset-2";
const summaryItem = "min-w-0 px-4 py-3";
const summaryLabel = "mb-1 text-xs text-(--wn-muted)";

export function HomeView() {
  const { role: previewRole, setRole } = useRole();
  const access = useWatchReadAccess();
  const openAuth = useAuthDialog(state => state.openDialog);
  const reportPreviewRole = localReadOnlyPreview ? previewRole : undefined;
  const collection = useHomeCollectionOverview();
  const basisDay = collection.data?.basis_date ?? null;
  const basisMessage = collection.isPending ? "집계 기준일 확인 중"
    : collection.isError ? "집계 기준일을 확인하지 못했습니다." : "조회 완료된 데이터가 없습니다.";
  const reports = useQuery({
    queryKey: ["watch", "home3", "reports", access.scope, reportPreviewRole, basisDay],
    queryFn: ({ signal }) => readWatch<{ reports: HomeReport[]; daily_missing: boolean | null }>("/home3/reports", {
      signal,
      params: { preview_role: reportPreviewRole, daily_date: basisDay ?? undefined },
    }),
    enabled: access.canRead,
    retry: false,
    refetchInterval: 30_000,
  });
  const metrics = useQuery({
    queryKey: ["watch", "home3", "metrics", basisDay],
    queryFn: async ({ signal }) => {
      const result = await readWatch<HomeMetricComparison>("/home3", {
        signal,
        params: { metrics_date: basisDay },
      });
      if (!Array.isArray(result.metrics) || !Array.isArray(result.previous_metrics)) {
        throw new Error("운영 지표 비교 결과가 없습니다.");
      }
      return result;
    },
    enabled: basisDay !== null,
    retry: false,
    refetchInterval: query => isHomeDatabaseUnavailable(query.state.error) ? 30_000 : false,
  });
  const incidents = useQuery({
    queryKey: ["watch", "home3", "incidents", basisDay, access.scope],
    queryFn: async ({ signal }) => {
      const result = await readWatch<HomeIncidents>("/home3", {
        signal,
        params: { incidents_date: basisDay },
      });
      if (!Array.isArray(result.open_incidents) || !Array.isArray(result.completed_incidents)) {
        throw new Error("사건 조회 결과가 없습니다.");
      }
      return result;
    },
    enabled: access.canRead && basisDay !== null,
    retry: false,
    refetchInterval: 30_000,
  });
  const [casesOpen, setCasesOpen] = useState(false);
  const [collectionOpen, setCollectionOpen] = useState(false);
  const collectionDetails = useRef<HTMLDetailsElement>(null);
  const collectionDisconnected = isHomeDatabaseUnavailable(collection.error);
  const metricsDisconnected = isHomeDatabaseUnavailable(metrics.error);
  const incidentsDisconnected = access.canRead && isHomeDatabaseUnavailable(incidents.error);
  const reportsDisconnected = access.canRead && isHomeDatabaseUnavailable(reports.error);
  const disconnectedQueries = [
    ...(collectionDisconnected ? [collection] : []),
    ...(metricsDisconnected ? [metrics] : []),
    ...(incidentsDisconnected ? [incidents] : []),
    ...(reportsDisconnected ? [reports] : []),
  ];
  const collectionData = collection.isSuccess ? collection.data.collections : [];
  const collectionState = collection.isError ? "failed" : collection.data?.status ?? "pending";
  const metricsData = metrics.isSuccess ? metrics.data : undefined;
  const collectionRows = COLLECTION_TARGETS.map(target => {
    const result = collectionData.find(row => row.target === target.key);
    const status = result?.status ?? collectionState;
    return { ...target, result, status } as const;
  });
  const collectionStatus = COLLECTION_STATUS[collectionState];

  let role: Role | null = null;
  if (localReadOnlyPreview) role = previewRole;
  else if (access.isAdmin) role = "admin";
  else if (access.user?.roles.some(({ name }) => name === "WATCH_SECURITY")) role = "security";
  else if (access.user?.roles.some(({ name }) => name === "WATCH_INFRA")) role = "infra";
  const area = localReadOnlyPreview ? ROLE_AREA[previewRole] : "전체";
  const incidentData = access.canRead && incidents.isSuccess ? incidents.data : undefined;
  function visibleIncident(incident: HomeIncident) {
    return area === "전체" || INCIDENT_AREA[incident.domain] === area;
  }
  const openIncidents = incidentData?.open_incidents.filter(visibleIncident) ?? [];
  const completedIncidents = incidentData?.completed_incidents.filter(visibleIncident) ?? [];

  const incidentForbidden = isAxiosError(incidents.error) && incidents.error.response?.status === 403;
  const incidentMessage = access.isLoading ? "로그인 상태 확인 중"
    : access.needsLogin ? "로그인 후 사건을 조회할 수 있습니다."
      : !access.canRead ? "계정 정보를 확인하지 못했습니다."
        : !basisDay ? basisMessage
          : incidents.isPending ? "사건 조회 중"
            : incidentForbidden ? "사건을 조회할 권한이 없습니다." : "사건을 불러오지 못했습니다.";

  let reportMessage: string | null = null;
  let reportNotice: ReactNode = null;
  if (access.isLoading) reportMessage = "로그인 상태 확인 중";
  else if (access.needsLogin) {
    reportMessage = "로그인 후 조회할 수 있습니다.";
    reportNotice = <button type="button" className={outlineButton} onClick={() => openAuth("login")}>로그인</button>;
  } else if (!access.canRead) reportMessage = "계정 정보를 확인하지 못했습니다.";
  else if (reports.isError) {
    reportMessage = "보고서를 불러오지 못했습니다.";
    if (!reportsDisconnected) {
      reportNotice = <button type="button" className={outlineButton} onClick={() => { void reports.refetch(); }}>다시 불러오기</button>;
    }
  } else if (reports.isPending) reportMessage = "보고서 조회 중";

  const visibleReports = reportMessage ? [] : reports.data?.reports ?? [];
  const { current, earlier } = groupHomeReports(visibleReports, basisDay);
  const daily = current.find(report => report.kind === "daily");
  const dailyStatus = daily ? homeReportStatus(daily) : reportMessage ?? (!basisDay ? basisMessage
    : reports.data?.daily_missing === true ? "보고서 작성 전" : "조회 가능한 일일 보고서가 없습니다.");
  const tasks = visibleReports
    .filter(report => report.my_task === "approve" || report.my_task === "revise")
    .sort((a, b) => Number(b.my_task === "approve") - Number(a.my_task === "approve"));
  const urgentApprovals = tasks.filter(report =>
    report.kind === "incident" && report.status === "approval_pending" && report.my_task === "approve"
  );

  return (
    <>
      {localReadOnlyPreview ? (
        <PreviewBar label="역할 미리보기">
          {ROLES.map(r => (
            <button key={r.v} type="button" aria-pressed={role === r.v} onClick={() => setRole(r.v)}
              className={`rounded border px-3 py-1 ${role === r.v ? "border-(--wn-navy) bg-(--wn-navy) text-white" : "border-(--wn-line) bg-white text-(--wn-ink)"}`}>
              {r.l}
            </button>
          ))}
        </PreviewBar>
      ) : null}
      {disconnectedQueries.length > 0 ? (
        <div className="wn-card-surface mb-4 flex flex-wrap items-center gap-x-3 gap-y-1 border border-[#eac5be] bg-[#fff7f4] px-3 py-2 text-sm">
          <span role="alert" className="font-semibold text-(--wn-danger)">DB 연결 실패</span>
          <button type="button" className={outlineButton} disabled={disconnectedQueries.some(query => query.isFetching)}
            onClick={() => { void Promise.all(disconnectedQueries.map(query => query.refetch())); }}>다시 연결</button>
        </div>
      ) : null}
      {urgentApprovals.length > 0 ? (
        <section aria-label="긴급 보고서 승인 알림" className="mb-4 wn-card-surface border border-[#eac5be] bg-[#fff7f4]">
          <ul className="divide-y divide-[#eac5be]">
            {urgentApprovals.map(report => (
              <li key={report.report_no}>
                <Link
                  href={homeReportHref(report)} target="_blank" rel="noopener"
                  className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 px-3 py-2 text-sm text-(--wn-danger) hover:bg-[#fff1ef]"
                >
                  <span className="font-semibold underline underline-offset-2">{homeReportTitle(report)}</span>
                  <span className="text-xs font-semibold">{homeReportStatus(report)}</span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <dl aria-label="오늘 현황" className="mb-4 grid divide-y divide-(--wn-line) wn-card-surface border border-(--wn-line) bg-white lg:grid-cols-3 lg:divide-x lg:divide-y-0">
        <div className={summaryItem}>
          <dt className={summaryLabel}>보고서 데이터 수집 현황</dt>
          <dd>
            <button type="button" aria-expanded={collectionOpen} aria-controls="home-collection-details"
              onClick={() => { const details = collectionDetails.current; if (details) details.open = !details.open; }}
              className={`rounded border px-2 py-0.5 text-xs font-semibold ${collectionStatus.border} ${collectionStatus.tone}`}>
              {collectionStatus.label} <span aria-hidden>{collectionOpen ? "▴" : "▾"}</span>
            </button>
          </dd>
          <dd className="mt-1.5 text-xs text-(--wn-muted)">
            <span className="inline-block whitespace-nowrap">
              <strong className="text-(--wn-ink)">조회 대상</strong>{" "}
              {collection.data?.target_date ? `${collection.data.target_date} 00:00~23:59` : collection.isError ? "확인 실패" : "확인 중"}
            </span>{" · "}
            <span className="inline-block whitespace-nowrap">매일 오전 8:30 조회 (KST)</span>
          </dd>
          <dd className="mt-1 text-xs text-(--wn-muted)">
            <details ref={collectionDetails} id="home-collection-details" onToggle={event => setCollectionOpen(event.currentTarget.open)}>
              <summary className="cursor-pointer text-(--wn-navy)">대상별 조회 결과</summary>
              <div className="overflow-x-auto">
                <table aria-label="대상별 조회 결과" className="mt-1 w-full whitespace-nowrap">
                  <thead className="border-b border-(--wn-line) text-left">
                    <tr><th scope="col" className="py-1 font-normal">대상</th><th scope="col" className="pl-1 font-normal">조회 상태</th><th scope="col" className="pl-1 text-right font-normal">조회 건수</th><th scope="col" className="pl-1 text-right font-normal">마지막 수신 (KST)</th></tr>
                  </thead>
                  <tbody className="divide-y divide-(--wn-line)">
                    {collectionRows.map(({ key, name, status, result }) => (
                      <tr key={key}>
                        <th scope="row" className="py-1 text-left font-normal text-(--wn-ink)">{name}</th>
                        <td className={`pl-1 ${COLLECTION_STATUS[status].tone}`}>{COLLECTION_STATUS[status].label}</td>
                        <td className="pl-1 text-right tabular-nums">{result?.count == null ? "—" : `${result.count.toLocaleString("ko-KR")}건`}</td>
                        <td className="pl-1 text-right tabular-nums">{result?.last_received_at ? receivedKst.format(new Date(result.last_received_at)) : "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {collection.isError && !collectionDisconnected ? (
                <button type="button" className={`mt-2 ${outlineButton}`} onClick={() => { void collection.refetch(); }}>
                  다시 불러오기
                </button>
              ) : null}
            </details>
          </dd>
        </div>

        <div className={summaryItem}>
          <dt className={summaryLabel}>진행 중인 사건</dt>
          {incidentData ? (
            <>
              <dd>
                <button type="button" aria-expanded={casesOpen} aria-controls="home-incident-list" aria-label={"진행 중인 사건 " + openIncidents.length + "건"}
                  onClick={() => setCasesOpen(open => !open)} className={"font-semibold tabular-nums " + textLink}>
                  {openIncidents.length}건 <span aria-hidden>{casesOpen ? "▴" : "▾"}</span>
                </button>
              </dd>
              <dd className="mt-1 text-xs text-(--wn-muted)">기준일 완료 {completedIncidents.length}건</dd>
            </>
          ) : (
            <dd className="flex flex-wrap items-center gap-2 text-xs text-(--wn-muted)">
              <span role="status">{incidentMessage}</span>
              {incidents.isError && !incidentForbidden && !incidentsDisconnected ? (
                <button type="button" className={outlineButton} onClick={() => { void incidents.refetch(); }}>다시 불러오기</button>
              ) : null}
            </dd>
          )}
        </div>

        <div className={summaryItem}>
          <dt className={summaryLabel}>일일 종합 보고서</dt>
          <dd className="text-sm font-semibold">{dailyStatus}</dd>
          {daily ? (
            <dd className="mt-1 text-xs break-all">
              <Link href={homeReportHref(daily)} target="_blank" rel="noopener" className={textLink}>{docNo(daily.report_no, daily.revision_no)}</Link>
            </dd>
          ) : null}
        </div>
      </dl>

      <section id="home-incident-list" aria-labelledby="home-incident-title" hidden={!incidentData || !casesOpen} className="mb-4 wn-card-surface border border-(--wn-line) bg-white p-4">
        <h2 id="home-incident-title" className="mb-2 text-base font-semibold">사건 목록</h2>
        <IncidentColumns
          openBasis="기준일 이전 사건 포함"
          incidents={[...openIncidents, ...completedIncidents].map(incident => ({
            id: incident.incident_id,
            title: incident.title,
            detectedAt: incident.detected_at,
            area: INCIDENT_AREA[incident.domain],
            status: INCIDENT_STATUS[incident.status],
            completed: incident.status === "resolved" || incident.status === "closed",
            meta: [
              incident.severity ? INCIDENT_SEVERITY[incident.severity] ?? incident.severity : null,
              !incident.earlier || incident.status === "resolved" || incident.status === "closed" ? null : "기준일 이전",
            ].filter(Boolean).join(" · "),
          }))}
        />
      </section>

      <HomeReportProgress current={current} earlier={earlier} basisDay={basisDay} notice={reportMessage ? (
        <div className="flex flex-wrap items-center gap-2 py-2 text-sm text-(--wn-muted)">
          <p role="status">{reportMessage}</p>
          {reportNotice}
        </div>
      ) : null} />

      <div className="grid divide-y divide-(--wn-line) wn-card-surface border border-(--wn-line) bg-white lg:grid-cols-[minmax(0,1.55fr)_minmax(0,1fr)] lg:divide-x lg:divide-y-0">
        <section aria-labelledby="home-metrics-title" className={summaryItem}>
          <h2 id="home-metrics-title" className="mb-2 text-base font-semibold">운영 지표</h2>
          {metricsData ? (
            <dl className="flex flex-wrap gap-x-4 gap-y-2">
              {HOME_METRICS.filter(metric => !("security" in metric) || role === "admin" || role === "security").map(metric => {
                const currentMetric = metricsData.metrics.find(row => row.metric_name === metric.key && row.status === "available");
                const previousMetric = metricsData.previous_metrics.find(row => row.metric_name === metric.key && row.status === "available");
                const value = metricText(currentMetric?.value, metric.unit);
                const previous = metricText(previousMetric?.value, metric.unit);
                const errors = metric.key === "http_5xx_rate" ? metricText(currentMetric?.numerator, "건") : null;
                const requests = metric.key === "http_5xx_rate" ? metricText(currentMetric?.denominator, "건") : null;
                return (
                  <div key={metric.key} className="min-w-27 flex-1">
                    <dt className="text-xs text-(--wn-muted)">{metric.name}</dt>
                    <dd className="mt-0.5 flex flex-wrap items-baseline gap-x-2 text-lg font-bold tabular-nums">
                      {value ?? "—"} <span className="text-xs font-normal text-(--wn-muted)">(전날 {previous ?? "집계 없음"})</span>
                    </dd>
                    {errors && requests ? <dd className="text-xs text-(--wn-muted)">{errors} / {requests}</dd> : null}
                  </div>
                );
              })}
            </dl>
          ) : metrics.isError ? (
            <div className="flex flex-wrap items-center gap-2 text-sm text-(--wn-muted)">
              <p role="alert">운영 지표를 불러오지 못했습니다.</p>
              {!metricsDisconnected ? <button type="button" className={outlineButton} onClick={() => { void metrics.refetch(); }}>다시 불러오기</button> : null}
            </div>
          ) : <p role="status" className="text-sm text-(--wn-muted)">{basisDay ? "운영 지표 조회 중" : basisMessage}</p>}
        </section>
        <section aria-labelledby="home-tasks-title" className={summaryItem}>
          <div className="mb-2 flex items-baseline justify-between gap-2">
            <h2 id="home-tasks-title" className="text-base font-semibold">내가 할 일</h2>
            {role ? <span className="text-xs text-(--wn-muted)">{ROLES.find(item => item.v === role)?.l}</span> : null}
          </div>
          {reportMessage ? (
            <div className="flex flex-wrap items-center gap-2 text-sm text-(--wn-muted)">
              <p role="status">{reportMessage}</p>
              {reportNotice}
            </div>
          ) : tasks.length ? (
            <ul className="divide-y divide-(--wn-line)">
              {tasks.map(report => (
                <li key={report.report_no} className="py-2 first:pt-0 last:pb-0">
                  <Link href={homeReportHref(report)} target="_blank" rel="noopener" className={`block text-sm font-semibold ${textLink}`}>
                    {homeReportTitle(report)}
                  </Link>
                  <p className="mt-0.5 text-xs break-words text-(--wn-muted)">
                    {report.my_task === "approve" ? homeReportStatus(report) : "반려 보고서 수정"}
                    {" · "}{docNo(report.report_no, report.revision_no)}
                  </p>
                </li>
              ))}
            </ul>
          ) : <p className="py-2 text-sm text-(--wn-muted)">처리할 일이 없습니다.</p>}
        </section>
      </div>
    </>
  );
}

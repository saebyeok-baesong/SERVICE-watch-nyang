export type ApprovedReport = {
  report_no: string;
  revision_no: number;
  title: string;
  kind: "daily" | "incident";
  approved_at: string;
  can_read: boolean;
  can_download: boolean;
};

export type ApprovalFilters = {
  start: string;
  end: string;
  kind: ApprovedReport["kind"] | "all";
  title: string;
};

const DAY = 86_400_000;
const kstDay = (time: number) => new Date(time + 9 * 3_600_000).toISOString().slice(0, 10);

export function recentWeek(now = Date.now()): ApprovalFilters {
  return { start: kstDay(now - 6 * DAY), end: kstDay(now), kind: "all", title: "" };
}

export function approvalLists(reports: ApprovedReport[]) {
  const all = [...reports].sort((a, b) => Date.parse(b.approved_at) - Date.parse(a.approved_at)
    || b.report_no.localeCompare(a.report_no));
  return { all, recent: all.slice(0, 3) };
}

export function filterApprovals(reports: ApprovedReport[], filters: ApprovalFilters) {
  const title = filters.title.trim().toLowerCase();
  return reports.filter(report => {
    const day = kstDay(Date.parse(report.approved_at));
    return (!filters.start || day >= filters.start) && (!filters.end || day <= filters.end)
      && (filters.kind === "all" || report.kind === filters.kind)
      && report.title.toLowerCase().includes(title);
  });
}

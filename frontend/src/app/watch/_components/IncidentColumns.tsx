import Link from "next/link";
import type { ReactNode } from "react";

type IncidentDisplay = {
  id: string;
  href?: string;
  title: string;
  area: string;
  detectedAt: string;
  status: string;
  completed: boolean;
  meta?: string;
  detail?: ReactNode;
};

const detectedKst = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});

function detectedTime(timestamp: string) {
  const { month, day, hour, minute } = Object.fromEntries(
    detectedKst.formatToParts(new Date(timestamp)).map(part => [part.type, part.value]),
  );
  return `${month}월 ${day}일 ${hour}시 ${minute}분`;
}

export function IncidentColumns({ incidents, openBasis = "기준일", completedBasis = "기준일" }: {
  incidents: IncidentDisplay[];
  openBasis?: string;
  completedBasis?: string;
}) {
  const groups = [
    { title: "진행 중", basis: openBasis, completed: false, empty: "현재 조회 영역에 진행 중인 사건이 없습니다." },
    { title: "완료", basis: completedBasis, completed: true, empty: "현재 조회 영역에 기준일 완료 사건이 없습니다." },
  ];

  return (
    <div className="grid divide-y divide-(--wn-line) lg:grid-cols-2 lg:divide-x lg:divide-y-0">
      {groups.map(group => {
        const rows = incidents.filter(incident => incident.completed === group.completed);
        return (
          <section key={group.title} aria-label={group.title}
            className="min-w-0 first:pb-3 last:pt-3 lg:first:pb-0 lg:first:pr-4 lg:last:pt-0 lg:last:pl-4">
            <div className="mb-1 flex flex-wrap items-baseline gap-x-2 gap-y-1">
              <h3 className="text-sm font-semibold">{group.title}</h3>
              <span className="text-xs text-(--wn-muted)">{group.basis}</span>
              <span className="text-xs font-semibold">{rows.length}건</span>
            </div>
            {rows.length ? (
              <div className="overflow-x-auto">
                <table className="w-full min-w-79 table-fixed text-left text-sm">
                  <thead className="border-b border-(--wn-line) text-xs text-(--wn-muted)">
                    <tr>
                      <th scope="col" className="py-1.5 font-medium">사건</th>
                      <th scope="col" className="w-31 py-1.5 text-center font-medium">탐지 (KST)</th>
                      <th scope="col" className="w-11 py-1.5 text-center font-medium">영역</th>
                      <th scope="col" className="w-16 py-1.5 text-center font-medium">상태</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-(--wn-line)">
                    {rows.map(incident => (
                      <tr key={incident.id}>
                        <td className="py-1.5 pr-1">
                          <p className="font-semibold">{incident.title}</p>
                          <p className="text-xs break-all text-(--wn-muted)">
                            {incident.href ? <Link href={incident.href} prefetch={false}
                              className="font-medium text-(--wn-navy) underline underline-offset-2">{incident.id}</Link> : incident.id}
                            {incident.meta ? ` · ${incident.meta}` : ""}
                          </p>
                          {incident.detail ? <div className="mt-1 text-xs text-(--wn-muted)">{incident.detail}</div> : null}
                        </td>
                        <td className="py-1.5 text-center text-xs whitespace-nowrap tabular-nums">
                          <time dateTime={incident.detectedAt}>{detectedTime(incident.detectedAt)}</time>
                        </td>
                        <td className="py-1.5 text-center">{incident.area}</td>
                        <td className={`py-1.5 text-center ${group.completed ? "text-(--wn-ok)" : "text-(--wn-warn)"}`}>{incident.status}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : <p className="py-2 text-sm text-(--wn-muted)">{group.empty}</p>}
          </section>
        );
      })}
    </div>
  );
}

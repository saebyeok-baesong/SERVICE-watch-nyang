"use client";

import { useQuery } from "@tanstack/react-query";

import { api, errorMessage } from "@/meerkit";

import { Card } from "../_components/Shell";
import { kst } from "../_data";
import { peopleKey, peoplePath, roleName } from "./peopleData";

type RoleInfo = {
  code: string;
  name: string;
  label: string;
  description: string;
  account_count: number;
};
type Task = { task: string; rule: string; allowed: string[]; conditional: string[] };
type Guide = { roles: RoleInfo[]; tasks: Task[] };
type History = {
  total: number;
  items: {
    seq: number;
    occurred_at: string;
    account: string | null;
    changed_by: string | null;
    initial: boolean;
    added: string[];
    removed: string[];
  }[];
};

const head = "border-y border-(--wn-line) bg-(--wn-paper) text-xs text-(--wn-muted)";
const th = "whitespace-nowrap px-3 py-2.5 font-medium";
const td = "px-3 py-3";
const button = "rounded-md border border-(--wn-line) px-3 py-1.5 text-sm text-(--wn-navy) hover:bg-(--wn-paper) disabled:opacity-50";
const pageSize = 10;

function Retry({ error, reload }: { error: unknown; reload: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center gap-3 py-4 text-sm">
      {errorMessage(error) ?? "자료를 불러오지 못했습니다."}
      <button type="button" className={button} onClick={reload}>다시 조회</button>
    </div>
  );
}

function RoleCatalog({ roles }: { roles: RoleInfo[] }) {
  return (
    <Card>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-semibold">권한 종류와 역할 설명
          <span className="ml-2 text-sm font-normal text-(--wn-muted)">{roles.length}종</span>
        </h2>
        <p className="text-xs text-(--wn-muted)">한 계정에 여러 권한이 있으면 각각 집계합니다.</p>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <caption className="sr-only">등록된 권한과 역할별 보유 계정 수</caption>
          <thead className={head}>
            <tr>{["권한명", "권한 코드", "보유 계정", "역할 설명"].map(label => (
              <th key={label} scope="col" className={th}>{label}</th>
            ))}</tr>
          </thead>
          <tbody className="divide-y divide-(--wn-line)">
            {roles.map(role => (
              <tr key={role.code}>
                <th scope="row" className={`${td} whitespace-nowrap font-medium`}>{role.name}</th>
                <td className={`${td} font-mono text-xs text-(--wn-navy)`}>{role.code}</td>
                <td className={`${td} text-center tabular-nums`}>{role.account_count}명</td>
                <td className={`${td} min-w-72 break-keep leading-relaxed`}>{role.description}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

const marks = {
  allowed: { symbol: "○", label: "가능", color: "text-(--wn-ok)" },
  conditional: { symbol: "△", label: "조건부", color: "text-(--wn-navy)" },
  denied: { symbol: "×", label: "불가", color: "text-(--wn-muted)" },
};

function TaskMatrix({ roles, tasks }: Guide) {
  return (
    <Card>
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-semibold">업무별 권한표</h2>
        <div className="flex gap-4 text-xs">
          {Object.values(marks).map(mark => <span key={mark.label}>
            <strong className={`mr-1 text-sm ${mark.color}`}>{mark.symbol}</strong>{mark.label}
          </span>)}
        </div>
      </div>
      <p className="mb-3 text-xs leading-relaxed text-(--wn-muted)">
        각 권한을 단독으로 보유한 경우입니다. 결재는 배정된 차례에만 가능하며 본인이 상신한 보고서는 결재할 수 없습니다.
        보고서 번호는 끝 세 자리로 표시합니다.
      </p>
      <div className="overflow-x-auto">
        <table className="w-full text-center text-sm">
          <caption className="sr-only">업무별 권한과 적용 조건</caption>
          <thead className={head}>
            <tr>
              <th scope="col" className={`${th} sticky left-0 bg-(--wn-paper) text-left`}>업무</th>
              {roles.map(role => <th key={role.code} scope="col" title={`${role.name} · ${role.code}`}
                className="min-w-14 break-keep px-1 py-2.5 font-medium">{role.label}</th>)}
              <th scope="col" className={`${th} text-left`}>적용 기준</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-(--wn-line)">
            {tasks.map(row => (
              <tr key={row.task} className="group hover:bg-(--wn-paper)">
                <th scope="row" className={`${td} sticky left-0 whitespace-nowrap bg-white text-left font-medium group-hover:bg-(--wn-paper)`}>{row.task}</th>
                {roles.map(role => {
                  const mark = row.allowed.includes(role.code) ? marks.allowed
                    : row.conditional.includes(role.code) ? marks.conditional : marks.denied;
                  return (
                    <td key={role.code} className={`px-1 py-2 text-base font-medium ${mark.color}`}
                      title={`${role.name} · ${row.task} · ${mark.label}`}>
                      <span aria-hidden="true">{mark.symbol}</span>
                      <span className="sr-only">{mark.label}</span>
                    </td>
                  );
                })}
                <td className="min-w-64 break-keep px-3 py-2.5 text-left text-[13px] leading-relaxed">{row.rule}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function HistoryTable({ data, roles, page, setPage }: {
  data: History; roles: RoleInfo[]; page: number; setPage: (page: number) => void;
}) {
  const pages = Math.max(1, Math.ceil(data.total / pageSize));
  const list = (codes: string[]) => codes.map(code => roleName(roles, code)).join(", ") || "—";
  return (
    <>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <caption className="sr-only">권한 변경 이력, 최근 변경순</caption>
          <thead className={head}>
            <tr>{["변경 시각 (KST)", "대상 계정", "추가한 권한", "회수한 권한", "변경자"].map(label => (
              <th key={label} scope="col" className={th}>{label}</th>
            ))}</tr>
          </thead>
          <tbody className="divide-y divide-(--wn-line)">
            {data.items.map(item => (
              <tr key={item.seq}>
                <td className={`${td} whitespace-nowrap tabular-nums`}><time dateTime={item.occurred_at}>{kst(item.occurred_at)}</time></td>
                <th scope="row" className={`${td} font-medium`}>{item.account ?? "계정 확인 불가"}</th>
                <td className={`${td} min-w-36 break-keep ${item.added.length ? "text-(--wn-ok)" : "text-(--wn-muted)"}`}>{list(item.added)}</td>
                <td className={`${td} min-w-36 break-keep ${item.removed.length ? "text-(--wn-danger)" : "text-(--wn-muted)"}`}>{list(item.removed)}</td>
                <td className={`${td} whitespace-nowrap`}>{item.initial ? "초기 설정" : item.changed_by ?? "확인 불가"}</td>
              </tr>
            ))}
            {!data.items.length ? <tr><td colSpan={5} className="py-8 text-center text-(--wn-muted)">기록된 권한 변경이 없습니다.</td></tr> : null}
          </tbody>
        </table>
      </div>
      {pages > 1 || page > 1 ? (
        <nav aria-label="권한 변경 이력 페이지" className="mt-3 flex items-center justify-end gap-3 text-sm">
          <button type="button" className={button} disabled={page === 1} onClick={() => setPage(page - 1)}>이전</button>
          <span>{page} / {pages}</span>
          <button type="button" className={button} disabled={page >= pages} onClick={() => setPage(page + 1)}>다음</button>
        </nav>
      ) : null}
    </>
  );
}

export function PermissionDetails({ adminId, page, setPage }: {
  adminId: number; page: number; setPage: (page: number) => void;
}) {
  const guide = useQuery({
    queryKey: [...peopleKey, adminId, "permissions"],
    queryFn: async ({ signal }) => (await api.get<Guide>(`${peoplePath}/permissions`, { signal })).data,
    retry: false,
    gcTime: 0,
  });
  const history = useQuery({
    queryKey: [...peopleKey, adminId, "history", page],
    queryFn: async ({ signal }) => (await api.get<History>(`${peoplePath}/history`, {
      signal, params: { page, size: pageSize },
    })).data,
    retry: false,
    gcTime: 0,
  });

  return (
    <>
      {guide.isPending ? <Card><p role="status" className="text-sm">권한 종류와 업무별 권한표를 불러오고 있습니다.</p></Card>
        : guide.isError ? <Card><h2 className="font-semibold">권한 종류와 업무별 권한표</h2>
          <Retry error={guide.error} reload={() => void guide.refetch()} /></Card>
        : <>
          <RoleCatalog roles={guide.data.roles} />
          <TaskMatrix roles={guide.data.roles} tasks={guide.data.tasks} />
        </>}
      <Card>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-semibold">권한 변경 이력
            {history.isSuccess ? <span className="ml-2 text-sm font-normal text-(--wn-muted)">{history.data.total}건</span> : null}
          </h2>
          <p className="text-xs text-(--wn-muted)">감사 기록에 남은 초기 배정과 권한 변경을 최신순으로 표시합니다.</p>
        </div>
        {history.isPending ? <p role="status" className="py-4 text-sm">변경 이력을 불러오고 있습니다.</p>
          : history.isError ? <Retry error={history.error} reload={() => void history.refetch()} />
          : <HistoryTable data={history.data} roles={guide.isSuccess ? guide.data.roles : []} page={page} setPage={setPage} />}
      </Card>
    </>
  );
}

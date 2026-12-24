"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { api, errorMessage } from "@/meerkit";

import { Card } from "../_components/Shell";
import { kst } from "../_data";

const groups = { all: "전체", revision: "보고서 버전", approval: "결재", role: "권한" };
const actions = {
  draft: ["revision", "000판 생성"],
  create: ["revision", "버전 추가"],
  delete: ["revision", "버전 삭제"],
  submit: ["approval", "상신"],
  resubmit: ["approval", "재상신"],
  forward: ["approval", "2차 결재 요청"],
  approve: ["approval", "승인"],
  reject: ["approval", "반려"],
  grant: ["role", "권한 추가"],
  revoke: ["role", "권한 회수"],
} as const;

type Entry = {
  occurred_at: string;
  audit_no: string | null;
  actor: string | null;
  target: string | null;
  revision_no: number | null;
  step_no: number | null;
  action: keyof typeof actions;
  added: string[];
  removed: string[];
  initial: boolean;
  preview: boolean;
};
type Result = { total: number; items: Entry[]; role_names: Record<string, string> };

const field = "min-w-0 rounded-md border border-(--wn-line) bg-white px-2.5 py-2 text-sm";
const button = "rounded-md border border-(--wn-line) px-3 py-2 text-sm text-(--wn-navy) hover:bg-(--wn-paper) disabled:opacity-50";
const initial = { group: "all", action: "", q: "", start: "", end: "", page: 1 };
const size = 20;

function actionLabel(item: Entry) {
  if (item.action === "approve") return item.step_no === 1 ? "1차 전결" : "2차 최종 승인";
  if (item.action === "forward") return "1차 검토 · 2차 결재 요청";
  if (item.action === "reject") return `${item.step_no}차 반려`;
  if (item.initial) return "권한 추가 · 최초 배정";
  if (item.added.length && item.removed.length) return "권한 추가·회수";
  return actions[item.action][1];
}

function AuditRow({ item, roles }: { item: Entry; roles: Result["role_names"] }) {
  const stamp = kst(item.occurred_at);
  const danger = item.removed.length > 0 || ["reject", "delete"].includes(item.action);
  const source = actions[item.action][0] === "revision" ? "버전 이력" : "결재 이력";
  const names = (codes: string[]) => codes.map(code => roles[code] ?? code).join(", ");
  return (
    <tr className="hover:bg-(--wn-paper)/60">
      <td className="whitespace-nowrap px-3 py-3 tabular-nums">
        <time dateTime={item.occurred_at}>{stamp.slice(0, 10)}<span className="block text-xs text-(--wn-muted)">{stamp.slice(11)}</span></time>
      </td>
      <td className="px-3 py-3">
        <span className={`font-medium ${danger ? "text-(--wn-danger)" : item.action === "approve" ? "text-(--wn-ok)" : "text-(--wn-navy)"}`}>{actionLabel(item)}</span>
      </td>
      <td className="max-w-48 break-all px-3 py-3">
        {item.actor ?? (item.initial ? "초기 설정" : item.action === "draft" ? "시스템" : "확인 불가")}
        {item.preview && <span className="block text-xs text-(--wn-muted)">역할 미리보기</span>}
      </td>
      <td className="min-w-56 px-3 py-3">
        <span className="break-all">{item.target ?? "계정 확인 불가"}</span>
        {item.revision_no !== null && <span className="ml-2 whitespace-nowrap font-medium tabular-nums text-(--wn-navy)">{String(item.revision_no).padStart(3, "0")}판</span>}
        {!!item.added.length && <div className="mt-1 text-xs"><span className="mr-2 text-(--wn-ok)">추가</span>{names(item.added)}</div>}
        {!!item.removed.length && <div className="mt-1 text-xs"><span className="mr-2 text-(--wn-danger)">회수</span>{names(item.removed)}</div>}
      </td>
      <td className="whitespace-nowrap px-3 py-3 text-xs tabular-nums text-(--wn-muted)">{item.audit_no ?? source}</td>
    </tr>
  );
}

export function AuditHistory({ adminId }: { adminId: number }) {
  const [filters, setFilters] = useState(initial);
  const [search, setSearch] = useState("");
  const invalidPeriod = !!(filters.start && filters.end && filters.start > filters.end);
  const { data, isError, error, isFetching, refetch } = useQuery({
    queryKey: ["watch", "settings", "audit", adminId, filters],
    queryFn: async ({ signal }) => (await api.get<Result>("/watch/settings/audit", {
      signal, params: {
        ...filters, size, action: filters.action || undefined, start: filters.start || undefined, end: filters.end || undefined,
      },
    })).data,
    enabled: !invalidPeriod,
    retry: false,
    gcTime: 0,
    refetchOnMount: "always",
  });
  const pages = Math.max(1, Math.ceil((data?.total ?? 0) / size));
  const update = (change: Partial<typeof initial>) => setFilters({ ...filters, page: 1, ...change });

  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="font-semibold">감사로그
          <span aria-live="polite" className="ml-2 text-sm font-normal text-(--wn-muted)">
            {data && !invalidPeriod && !isError ? `${data.total.toLocaleString("ko-KR")}건` : ""}
          </span>
        </h2>
        <div className="flex flex-wrap gap-1" role="group" aria-label="업무 구분">
          {Object.entries(groups).map(([key, label]) => (
            <button type="button" key={key} aria-pressed={filters.group === key}
              className={`rounded-md px-3 py-1.5 text-sm ${filters.group === key ? "bg-(--wn-navy) text-white" : "hover:bg-(--wn-paper)"}`}
              onClick={() => update({ group: key, action: "" })}>{label}</button>
          ))}
        </div>
      </div>
      <form role="search" className="my-4 flex flex-wrap items-center gap-2" onSubmit={event => {
        event.preventDefault();
        if (invalidPeriod) return;
        if (filters.q === search.trim() && filters.page === 1) void refetch();
        else update({ q: search.trim() });
      }}>
        <select aria-label="처리 내용" className={field} value={filters.action} onChange={e => update({ action: e.target.value })}>
          <option value="">처리 내용 전체</option>
          {Object.entries(actions).map(([key, [group, label]]) =>
            filters.group === "all" || filters.group === group ? <option key={key} value={key}>{label}</option> : null)}
        </select>
        <div className="flex max-w-full items-center gap-1.5">
          <input className={field} type="date" aria-label="시작일" value={filters.start} onChange={e => update({ start: e.target.value })}/>
          <span aria-hidden="true">~</span>
          <input className={field} type="date" aria-label="종료일" value={filters.end} onChange={e => update({ end: e.target.value })}/>
        </div>
        <input className={`${field} grow basis-52`} type="search" aria-label="보고서 번호 또는 계정 ID"
          placeholder="보고서 번호 또는 계정 ID" maxLength={100} value={search} onChange={e => setSearch(e.target.value)}/>
        <button type="submit" className="rounded-md bg-(--wn-navy) px-4 py-2 text-sm text-white">조회</button>
        <button className={button} type="button" onClick={() => { setFilters(initial); setSearch(""); }}>초기화</button>
      </form>
      {invalidPeriod ? <p role="alert" className="text-sm text-(--wn-danger)">시작일은 종료일보다 늦을 수 없습니다.</p>
        : isError ? <div role="alert" className="flex items-center gap-3 text-sm">
          {errorMessage(error) ?? "감사로그를 불러오지 못했습니다."}
          <button type="button" className={button} onClick={() => void refetch()}>다시 조회</button>
        </div> : !data ? <p role="status" className="py-6 text-center text-sm">이력을 조회하고 있습니다.</p> : (
          <>
            <p className="mb-2 text-xs leading-relaxed text-(--wn-muted)">감사번호가 없는 기록은 ‘버전 이력’ 또는 ‘결재 이력’으로 표시합니다.</p>
            <div className="overflow-x-auto" aria-busy={isFetching}>
              <table className="w-full text-left text-sm">
                <caption className="sr-only">보고서 버전, 결재 및 계정 권한 변경 내역</caption>
                <thead className="border-y border-(--wn-line) bg-(--wn-paper) text-xs text-(--wn-muted)">
                  <tr>{["처리 시각 (KST)", "처리 내용", "처리자", "대상 및 변경 사항", "감사번호 · 출처"].map(label =>
                    <th key={label} scope="col" className="whitespace-nowrap px-3 py-2.5 font-medium">{label}</th>)}</tr>
                </thead>
                <tbody className="divide-y divide-(--wn-line)">
                  {data.items.map(item => <AuditRow key={item.audit_no ?? `${item.target}:${item.revision_no}:${item.action}:${item.occurred_at}`} item={item} roles={data.role_names} />)}
                </tbody>
              </table>
            </div>
            {!data.items.length && <p role="status" className="py-10 text-center text-sm text-(--wn-muted)">조회 조건에 맞는 이력이 없습니다.</p>}
            {(pages > 1 || filters.page > 1) && <div className="mt-4 flex items-center justify-end gap-3 text-sm">
              <button type="button" className={button} disabled={filters.page <= 1} onClick={() => update({ page: filters.page - 1 })}>이전</button>
              <span className="tabular-nums">{filters.page} / {pages}</span>
              <button type="button" className={button} disabled={filters.page >= pages} onClick={() => update({ page: filters.page + 1 })}>다음</button>
            </div>}
          </>
        )}
    </Card>
  );
}

"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { isAxiosError } from "axios";
import { useEffect, useRef, useState } from "react";

import { api, errorMessage } from "@/meerkit";

import { Card, Pill } from "../_components/Shell";
import { PermissionDetails } from "./PermissionDetails";
import { peopleKey, peoplePath as path, roleName, type Role } from "./peopleData";

type Account = {
  id: number;
  login_id: string;
  name: string;
  role_codes: string[];
  can_clear_roles: boolean;
  is_active: boolean;
  withdrawn: boolean;
};
type Directory = { items: Account[]; roles: Role[]; total: number };

const pageSize = 20;
const field = "min-w-0 rounded-md border border-(--wn-line) bg-white px-3 py-2 text-sm";
const button = "shrink-0 rounded-md border border-(--wn-line) bg-white px-3 py-1.5 text-sm font-medium text-(--wn-navy) hover:bg-(--wn-paper) disabled:opacity-50";
const primary = "rounded-md bg-(--wn-navy) px-4 py-2 text-sm font-medium text-white disabled:opacity-50";

function RoleEditor({ person, roles, close, saved }: {
  person: Account;
  roles: Role[];
  close: () => void;
  saved: (account: Account) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [selected, setSelected] = useState(person.role_codes);
  const missingRole = !selected.length && !person.can_clear_roles;
  const added = selected.filter(code => !person.role_codes.includes(code));
  const removed = person.role_codes.filter(code => !selected.includes(code));
  const labels = (codes: string[]) => codes.map(code => roleName(roles, code)).join(", ");
  const save = useMutation({
    mutationFn: async () => (await api.put<Account>(`${path}/${person.id}/roles`, {
      expected_roles: person.role_codes, roles: selected,
    })).data,
    onSuccess: saved,
    retry: false,
  });
  const status = isAxiosError(save.error) ? save.error.response?.status : undefined;
  const blocked = save.isPending || [401, 403, 404, 409].includes(status ?? 0);

  useEffect(() => {
    const node = dialog.current!;
    node.showModal();
    return () => node.close();
  }, []);

  return (
    <dialog ref={dialog} aria-labelledby="role-title" aria-describedby="role-account"
      onCancel={event => { event.preventDefault(); if (!save.isPending) close(); }}
      className="wn-card-surface m-auto max-h-[90dvh] w-[min(42rem,94vw)] overflow-auto border border-(--wn-line) bg-white text-(--wn-ink) shadow-lg backdrop:bg-black/35">
      <header className="border-b border-(--wn-line) px-5 py-4">
        <h2 id="role-title" className="text-lg font-bold">권한 변경</h2>
        <p id="role-account" className="mt-1 break-all text-sm">{person.name} · {person.login_id}</p>
      </header>
      <fieldset disabled={blocked} className="px-5 pt-4">
        <legend className="sr-only">저장할 권한 선택</legend>
        <p className="mb-3 text-sm text-(--wn-muted)">추가할 권한은 선택하고, 회수할 권한은 선택을 해제하세요.</p>
        <div className="grid gap-2 sm:grid-cols-2">
          {roles.map(role => {
            const checked = selected.includes(role.code);
            return (
              <label key={role.id} className={`flex cursor-pointer items-center gap-3 rounded-md border px-3 py-2 ${checked ? "border-(--wn-peri) bg-(--wn-peri)/5" : "border-(--wn-line)"}`}>
                <input type="checkbox" checked={checked} className="size-4 shrink-0 accent-(--wn-navy)"
                  onChange={() => {
                    save.reset();
                    setSelected(checked ? selected.filter(code => code !== role.code) : [...selected, role.code]);
                  }} />
                <span className="text-sm font-medium">{role.name}
                  <span className="mt-0.5 block break-all font-mono text-xs font-normal text-(--wn-muted)">{role.code}</span>
                </span>
              </label>
            );
          })}
        </div>
      </fieldset>
      <div aria-live="polite" className="space-y-1 px-5 py-4 text-sm">
        {added.length ? <p><strong className="mr-2 text-(--wn-ok)">추가</strong>{labels(added)}</p> : null}
        {removed.length ? <p><strong className="mr-2 text-(--wn-danger)">회수</strong>{labels(removed)}</p> : null}
        {selected.includes("WATCH_REPORT_FIRST_FINALIZE") ? (
          <p className={selected.includes("WATCH_REPORT_FIRST") ? "text-(--wn-muted)" : "text-(--wn-warn)"}>
            {selected.includes("WATCH_REPORT_FIRST")
              ? "본인에게 배정된 1차 결재를 전결할 수 있습니다."
              : "전결하려면 보고서 1차 결재자 권한도 필요합니다."}
            {" "}2차 결재자 후보가 되려면 2차 최종 결재자 권한이 필요합니다.
          </p>
        ) : null}
        {added.includes("MASTER") ? <p className="text-(--wn-warn)">시스템 관리자는 다른 계정의 권한도 변경할 수 있습니다.</p> : null}
        {missingRole ? <p className="text-(--wn-danger)">권한을 한 개 이상 선택해 주세요.</p> : null}
        {save.isError ? <p role="alert" className="text-(--wn-danger)">{errorMessage(save.error)}</p> : null}
      </div>
      <footer className="sticky bottom-0 flex justify-end gap-2 border-t border-(--wn-line) bg-white px-5 py-3">
        <button type="button" className={button} onClick={close} disabled={save.isPending}>{blocked && !save.isPending ? "닫기" : "취소"}</button>
        <button type="button" className={primary} disabled={blocked || missingRole || !(added.length || removed.length)}
          onClick={() => save.mutate()}>{save.isPending ? "저장 중…" : "변경 저장"}</button>
      </footer>
    </dialog>
  );
}

export function People({ adminId }: { adminId: number }) {
  const [historyPage, setHistoryPage] = useState(1);
  return (
    <div className="space-y-4">
      <AccountDirectory adminId={adminId} onSavedChange={() => setHistoryPage(1)} />
      <PermissionDetails adminId={adminId} page={historyPage} setPage={setHistoryPage} />
    </div>
  );
}

function AccountDirectory({ adminId, onSavedChange }: { adminId: number; onSavedChange: () => void }) {
  const client = useQueryClient();
  const [search, setSearch] = useState("");
  const [filters, setFilters] = useState({ q: "", role: "", page: 1 });
  const [editing, setEditing] = useState<Account | null>(null);
  const [notice, setNotice] = useState("");
  const { data, isPending, isFetching, isError, error, refetch } = useQuery({
    queryKey: [...peopleKey, adminId, filters],
    queryFn: async ({ signal }) => (await api.get<Directory>(path, { signal, params: {
      q: filters.q || undefined, role_id: filters.role || undefined, page: filters.page, size: pageSize,
    } })).data,
    retry: false,
    gcTime: 0,
    refetchOnMount: "always",
  });
  const pages = Math.max(1, Math.ceil((data?.total ?? 0) / pageSize));

  function onSaved(account: Account) {
    setEditing(null);
    onSavedChange();
    setNotice(`${account.name} (${account.login_id}) 계정의 권한을 저장했습니다.`);
    if (filters.page > 1 && data?.items.length === 1 && filters.role) {
      const role = data.roles.find(role => String(role.id) === filters.role);
      if (role && !account.role_codes.includes(role.code)) setFilters({ ...filters, page: filters.page - 1 });
    }
    void client.invalidateQueries({ queryKey: peopleKey });
    void client.invalidateQueries({ queryKey: ["meerkit", "admin", "members"] });
    void client.invalidateQueries({ queryKey: ["watch", "report-approval"] });
  }

  return (
    <Card>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-base font-semibold">계정별 권한
          {data && !isError ? <span className="ml-2 text-sm font-normal text-(--wn-muted)">{data.total}명</span> : null}
        </h2>
        <form role="search" className="flex w-full flex-wrap gap-2 lg:w-auto" onSubmit={event => {
          event.preventDefault();
          setNotice("");
          setFilters({ ...filters, q: search.trim(), page: 1 });
        }}>
          <input className={`${field} flex-1 basis-44`} type="search" value={search} maxLength={100}
            placeholder="이름 또는 아이디" aria-label="이름 또는 아이디" onChange={event => setSearch(event.target.value)} />
          <select aria-label="권한 필터" value={filters.role} className={`${field} max-w-full`}
            onChange={event => {
              setNotice("");
              setFilters({ q: search.trim(), role: event.target.value, page: 1 });
            }}>
            <option value="">전체 권한</option>
            {data?.roles.map(role => <option key={role.id} value={role.id}>{role.name}</option>)}
          </select>
          <button className={primary} type="submit">조회</button>
          <button type="button" className={button} onClick={() => {
            setNotice(""); setSearch(""); setFilters({ q: "", role: "", page: 1 });
          }}>초기화</button>
        </form>
      </div>
      {notice ? <p role="status" className="mb-3 break-words text-sm text-(--wn-ok)">{notice}</p> : null}
      {isPending ? <p role="status" className="py-8 text-center text-sm text-(--wn-muted)">계정과 권한을 불러오고 있습니다.</p>
        : isError ? <div role="alert" className="flex items-center gap-3 py-5 text-sm">
          <span>{errorMessage(error) ?? "계정과 권한을 불러오지 못했습니다."}</span>
          <button type="button" className={button} onClick={() => void refetch()}>다시 조회</button>
        </div> : <>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <caption className="sr-only">계정별 보유 권한</caption>
              <thead className="border-y border-(--wn-line) bg-(--wn-paper) text-xs text-(--wn-muted)">
                <tr>{["계정", "보유 권한", "상태", "관리"].map(title => (
                  <th key={title} scope="col" className="whitespace-nowrap px-3 py-2.5 font-medium">{title}</th>
                ))}</tr>
              </thead>
              <tbody className="divide-y divide-(--wn-line)">
                {data.items.map(person => (
                  <tr key={person.id}>
                    <th scope="row" className="w-1/4 min-w-44 px-3 py-3 font-medium">
                      {person.name}
                      {person.id === adminId ? <span className="ml-2 text-xs text-(--wn-muted)">본인</span> : null}
                      <span className="mt-0.5 block break-all text-xs font-normal text-(--wn-muted)">{person.login_id}</span>
                    </th>
                    <td className="min-w-48 px-3 py-3">
                      <div className="flex flex-wrap gap-1.5">
                        {person.role_codes.map(code => (
                          <span key={code} title={code} className="rounded bg-(--wn-peri)/10 px-2 py-1 text-xs font-medium text-(--wn-navy)">
                            {roleName(data.roles, code)}
                          </span>
                        ))}
                        {!person.role_codes.length ? <span className="text-(--wn-muted)">와치냥 권한 없음</span> : null}
                      </div>
                    </td>
                    <td className="w-28 px-3 py-3">
                      {person.withdrawn ? <Pill>탈퇴</Pill> : person.is_active ? <Pill tone="ok">사용 중</Pill> : <Pill>정지됨</Pill>}
                    </td>
                    <td className="w-32 whitespace-nowrap px-3 py-3">
                      {person.id === adminId || person.withdrawn ? <span className="text-xs text-(--wn-muted)">변경 불가</span> :
                        <button type="button" className={button} disabled={isFetching}
                          aria-label={`${person.login_id} 권한 변경`} onClick={() => { setEditing(person); setNotice(""); }}>권한 변경</button>}
                    </td>
                  </tr>
                ))}
                {!data.items.length ? <tr><td colSpan={4} className="py-8 text-center text-(--wn-muted)">조회된 계정이 없습니다.</td></tr> : null}
              </tbody>
            </table>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-(--wn-line) pt-3">
            <p className="text-xs text-(--wn-muted)">본인 계정의 권한은 변경할 수 없습니다. 저장한 변경 내용은 감사 기록에 남습니다.</p>
            {pages > 1 || filters.page > 1 ? <nav aria-label="계정 목록 페이지" className="flex items-center gap-3 text-sm">
              <button type="button" className={button} disabled={filters.page === 1}
                onClick={() => setFilters({ ...filters, page: filters.page - 1 })}>이전</button>
              <span>{filters.page} / {pages}</span>
              <button type="button" className={button} disabled={filters.page >= pages}
                onClick={() => setFilters({ ...filters, page: filters.page + 1 })}>다음</button>
            </nav> : null}
          </div>
          {editing ? <RoleEditor person={editing} roles={data.roles} saved={onSaved} close={() => {
            setEditing(null);
            void refetch();
          }} /> : null}
        </>}
    </Card>
  );
}

"use client";

import { useState } from "react";

import { Card, Pill, useRole } from "../_components/Shell";
import { PEOPLE, WN_ROLES, kst, type Person as WnPerson, type ReportKindKey, type WnRole } from "../_data";

type Person = WnPerson;

// 권한표 (2026-12-14 결정 반영). 화면 버튼만 숨기는 게 아니라 서버도 같은 검사를 한다는 가정
const MATRIX_HEAD = ["관리자", "보안 담당", "인프라 담당", "서비스 담당", "승인자", "수신자"];
const MATRIX: { task: string; cells: string[] }[] = [
  { task: "장애 확인·담당 지정·조치 기록", cells: ["○", "○", "○", "○", "✕", "✕"] },
  { task: "보고서 수정·승인 요청(승인자 선택)", cells: ["✕", "○", "○", "○", "✕", "✕"] },
  { task: "승인·반려, 다음 승인자 지정 (본인 승인 불가)", cells: ["✕", "✕", "✕", "✕", "○", "✕"] },
  { task: "최종 승인 시 수신자 골라 발송", cells: ["✕", "✕", "✕", "✕", "○", "✕"] },
  { task: "가려진 원문 보기 (사람별 허용 + 사유·기록)", cells: ["✕", "△", "△", "✕", "✕", "✕"] },
  { task: "감사 기록 보기 (누가 무엇을 승인·변경·조회)", cells: ["○", "○", "✕", "✕", "✕", "✕"] },
  { task: "받은 보고서 읽기 (로그인 후)", cells: ["○", "○", "○", "○", "○", "○"] },
  { task: "사람·역할·승인자 목록·채널·일정 설정", cells: ["○", "✕", "✕", "✕", "✕", "✕"] },
];

const TABS = ["사람·역할", "받는 곳·채널", "일정·보관", "연동 상태"] as const;

export function SettingsView() {
  const { role } = useRole();
  const [tab, setTab] = useState<(typeof TABS)[number]>("사람·역할");

  if (role !== "admin") {
    return (
      <>
        <Card className="text-sm"><strong>권한 없음.</strong> 설정은 관리자만 볼 수 있습니다. 위쪽 역할 미리 보기를 “관리자”로 바꾸면 화면을 볼 수 있어요(실제로는 서버가 막습니다).</Card>
      </>
    );
  }

  return (
    <>
      <div role="tablist" aria-label="설정" className="mb-4 flex flex-wrap gap-1">
        {TABS.map((t) => (
          <button key={t} role="tab" type="button" aria-selected={tab === t} onClick={() => setTab(t)} className={`rounded px-4 py-2 text-sm font-medium ${tab === t ? "bg-(--wn-navy) text-(--wn-cream)" : "border border-(--wn-line) bg-white"}`}>
            {t}
          </button>
        ))}
      </div>
      {tab === "사람·역할" ? <People /> : null}
      {tab === "받는 곳·채널" ? <Channels /> : null}
      {tab === "일정·보관" ? <Schedule /> : null}
      {tab === "연동 상태" ? <Links /> : null}
    </>
  );
}

function People() {
  const [people, setPeople] = useState<Person[]>(PEOPLE);
  const [log, setLog] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [adding, setAdding] = useState(false);
  const [draft, setDraft] = useState({ name: "", email: "", external: false });
  const now = () => kst(new Date().toISOString(), false);
  const record = (m: string) => setLog((l) => [`${now()} ${m}`, ...l]);
  const roleName = (r: WnRole) => WN_ROLES.find((x) => x.v === r)!.l;

  const update = (p: Person, next: Person, msg: string) => {
    const admins = people.filter((x) => x.active && x.roles.includes("admin")).length;
    const losesAdmin = p.active && p.roles.includes("admin") && (!next.active || !next.roles.includes("admin"));
    if (losesAdmin && admins <= 1) {
      setError("관리자가 0명이 되는 변경은 할 수 없습니다. 먼저 다른 관리자를 지정하세요.");
      return;
    }
    // 원문 보기는 보안·인프라 담당에게만, 승인 종류는 승인자에게만 남긴다
    if (!next.roles.some((r) => r === "security" || r === "infra")) next = { ...next, reveal: false };
    if (!next.roles.includes("approver")) next = { ...next, approverFor: [] };
    setError("");
    setPeople((ps) => ps.map((x) => (x.id === p.id ? next : x)));
    record(msg);
  };

  const toggleRole = (p: Person, r: WnRole, on: boolean) =>
    update(p, { ...p, roles: on ? [...p.roles, r] : p.roles.filter((x) => x !== r) }, `access.role_changed: ${p.name} ${roleName(r)} ${on ? "추가" : "제거"}`);
  const toggleKind = (p: Person, k: ReportKindKey, on: boolean) =>
    update(p, { ...p, approverFor: on ? [...p.approverFor, k] : p.approverFor.filter((x) => x !== k) }, `access.recipient_group_changed: ${p.name} ${k === "daily" ? "일일 종합" : "긴급 장애 조치"} 승인자 ${on ? "지정" : "해제"}`);

  const add = () => {
    if (!draft.name.trim() || !/^\S+@\S+\.\S+$/.test(draft.email)) {
      setError("이름과 올바른 이메일을 입력하세요.");
      return;
    }
    setError("");
    setPeople((ps) => [...ps, { id: Date.now(), name: draft.name.trim(), email: draft.email.trim(), roles: ["recipient"], approverFor: [], reveal: false, active: true, external: draft.external }]);
    record(`access.role_changed: ${draft.name.trim()} 추가 (수신자${draft.external ? ", 팀 밖 · 초대 메일 발송" : ""})`);
    setDraft({ name: "", email: "", external: false });
    setAdding(false);
  };

  const approversOf = (k: ReportKindKey) => people.filter((p) => p.active && p.approverFor.includes(k)).map((p) => p.name);

  return (
    <div className="space-y-4">
      <Card className="overflow-x-auto p-0">
        <div className="flex items-center justify-between px-4 pt-3">
          <h2 className="text-sm font-semibold">사람과 역할 (겸직 가능)</h2>
          <button type="button" onClick={() => setAdding((v) => !v)} className="rounded border border-(--wn-navy) px-3 py-1 text-xs font-medium text-(--wn-navy)">사람 추가</button>
        </div>
        {adding ? (
          <div className="flex flex-wrap items-end gap-2 px-4 pt-3 text-xs text-(--wn-muted)">
            <label>이름<input value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} className="mt-1 block rounded border border-(--wn-line) bg-white px-2 py-1.5 text-sm text-(--wn-ink)" /></label>
            <label>이메일<input value={draft.email} onChange={(e) => setDraft({ ...draft, email: e.target.value })} className="mt-1 block rounded border border-(--wn-line) bg-white px-2 py-1.5 text-sm text-(--wn-ink)" /></label>
            <label className="flex items-center gap-1 pb-2"><input type="checkbox" checked={draft.external} onChange={(e) => setDraft({ ...draft, external: e.target.checked })} />팀 밖 사람(경영진 등)</label>
            <button type="button" onClick={add} className="rounded bg-(--wn-navy) px-3 py-1.5 text-sm font-medium text-(--wn-cream)">추가(초대)</button>
          </div>
        ) : null}
        <table className="mt-3 w-full text-left text-sm">
          <caption className="sr-only">사람과 역할</caption>
          <thead className="border-y border-(--wn-line) bg-(--wn-cream)/50 text-xs text-(--wn-muted)">
            <tr>
              <th scope="col" className="px-3 py-2 font-medium">사람</th>
              {WN_ROLES.map((r) => <th key={r.v} scope="col" className="px-2 py-2 text-center font-medium">{r.l}</th>)}
              <th scope="col" className="px-3 py-2 font-medium">승인 보고서</th>
              <th scope="col" className="px-3 py-2 font-medium">원문 보기</th>
              <th scope="col" className="px-3 py-2 font-medium">상태</th>
            </tr>
          </thead>
          <tbody>
            {people.map((p) => (
              <tr key={p.id} className="border-b border-(--wn-line) last:border-0">
                <td className="px-3 py-2">
                  <p className="font-medium">{p.name}{p.external ? <span className="ml-1 text-xs text-(--wn-muted)">팀 밖</span> : null}</p>
                  <p className="text-xs text-(--wn-muted)">{p.email}</p>
                </td>
                {WN_ROLES.map((r) => (
                  <td key={r.v} className="px-2 py-2 text-center">
                    <input type="checkbox" aria-label={`${p.name} ${r.l}`} checked={p.roles.includes(r.v)} onChange={(e) => toggleRole(p, r.v, e.target.checked)} />
                  </td>
                ))}
                <td className="px-3 py-2 text-xs">
                  {p.roles.includes("approver") ? (
                    <div className="space-y-0.5">
                      {(["daily", "urgent"] as const).map((k) => (
                        <label key={k} className="flex items-center gap-1 whitespace-nowrap">
                          <input type="checkbox" checked={p.approverFor.includes(k)} onChange={(e) => toggleKind(p, k, e.target.checked)} />
                          {k === "daily" ? "일일 종합" : "긴급 장애 조치"}
                        </label>
                      ))}
                    </div>
                  ) : <span className="text-(--wn-muted)">—</span>}
                </td>
                <td className="px-3 py-2 text-xs">
                  {p.roles.some((r) => r === "security" || r === "infra") ? (
                    <label className="flex items-center gap-1"><input type="checkbox" checked={p.reveal} onChange={(e) => update(p, { ...p, reveal: e.target.checked }, `access.role_changed: ${p.name} 원문 보기 ${e.target.checked ? "허용" : "회수"}`)} />허용</label>
                  ) : <span className="text-(--wn-muted)">대상 아님</span>}
                </td>
                <td className="px-3 py-2">
                  <button type="button" onClick={() => update(p, { ...p, active: !p.active }, `access.role_changed: ${p.name} ${p.active ? "정지" : "사용 재개"}`)} className="text-xs">
                    <Pill tone={p.active ? "ok" : "mute"}>{p.active ? "사용 중" : "정지됨"}</Pill>
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="space-y-1 px-4 py-2 text-xs text-(--wn-muted)">
          <p>일일 종합 승인자: {approversOf("daily").join(", ") || "없음"} · 긴급 장애 조치 승인자: {approversOf("urgent").join(", ") || "없음"}</p>
          <p>담당자가 승인 요청할 때 이 목록에서 고르며, 본인은 목록에 나오지 않습니다. 관리자만으로는 승인·원문 보기를 할 수 없고 승인자를 겸해야 승인할 수 있습니다. 관리자 0명은 막습니다.</p>
        </div>
      </Card>
      {error ? <p role="alert" className="text-sm text-(--wn-danger)">{error}</p> : null}

      <Card className="overflow-x-auto p-0">
        <h2 className="px-4 pt-3 text-sm font-semibold">역할별 권한표</h2>
        <table className="mt-2 w-full text-left text-sm">
          <caption className="sr-only">역할별 권한표</caption>
          <thead className="border-y border-(--wn-line) bg-(--wn-cream)/50 text-xs text-(--wn-muted)">
            <tr><th scope="col" className="px-3 py-2 font-medium">할 일</th>{MATRIX_HEAD.map((h) => <th key={h} scope="col" className="px-3 py-2 font-medium">{h}</th>)}</tr>
          </thead>
          <tbody>
            {MATRIX.map((m) => (
              <tr key={m.task} className="border-b border-(--wn-line) last:border-0">
                <th scope="row" className="px-3 py-2 text-left font-normal">{m.task}</th>
                {m.cells.map((c, i) => <td key={i} className={`px-3 py-2 ${c === "✕" ? "text-(--wn-muted)" : ""}`}>{c}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
        <p className="px-4 py-2 text-xs text-(--wn-muted)">○ 가능 · △ 관리자가 사람별로 허용한 경우만 · ✕ 불가. 겸직이면 가진 역할의 권한을 합칩니다(단, 본인이 요청한 보고서를 본인이 승인할 수는 없음).</p>
      </Card>

      <Card>
        <h2 className="text-sm font-semibold">변경 기록(이 화면에서 바꾼 것)</h2>
        {log.length === 0 ? <p className="mt-1 text-xs text-(--wn-muted)">아직 변경 없음</p> : <ul className="mt-1 space-y-0.5 font-mono text-xs">{log.map((l, i) => <li key={i}>{l}</li>)}</ul>}
        <p className="mt-2 text-xs text-(--wn-muted)">실제로는 감사 로그에 남고, 관리자와 보안 담당만 볼 수 있습니다.</p>
      </Card>
    </div>
  );
}

function ReportTypes() {
  return <p className="mt-1 text-xs text-(--wn-muted)">보낼 보고서: 일일 · 긴급</p>;
}

function Channels() {
  const [email, setEmail] = useState(["sec-b@example.test", "infra-a@example.test"]);
  const [input, setInput] = useState("");
  const [msg, setMsg] = useState("");
  const addMail = () => {
    if (!input.endsWith("@example.test")) { setMsg("팀 내부 주소만 허용합니다."); return; }
    setEmail((e) => [...e, input]); setInput(""); setMsg("");
  };
  return (
    <div className="grid gap-4 md:grid-cols-3">
      <Card>
        <h2 className="text-sm font-semibold">Discord</h2>
        <p className="mt-1 text-xs text-(--wn-muted)">웹훅 주소: ●●●●●●●● (저장 후 다시 보이지 않음)</p>
        <ReportTypes />
        <button type="button" onClick={() => setMsg("시험 메시지는 실제 연결 후 보낼 수 있습니다.")} className="mt-3 rounded border border-(--wn-line) bg-white px-3 py-1.5 text-xs">시험 메시지 보내기</button>
      </Card>
      <Card>
        <h2 className="text-sm font-semibold">이메일</h2>
        <p className="mt-1 text-xs text-(--wn-muted)">받는 사람 {email.length}명 · 팀 내부 주소만 허용</p>
        <ul className="mt-1 text-xs">{email.map((m) => <li key={m}>{m}</li>)}</ul>
        <div className="mt-2 flex gap-1"><input aria-label="받는 사람 추가" value={input} onChange={(e) => setInput(e.target.value)} placeholder="name@example.test" className="min-w-0 flex-1 rounded border border-(--wn-line) px-2 py-1 text-xs" /><button type="button" onClick={addMail} className="rounded border border-(--wn-navy) px-2 text-xs text-(--wn-navy)">추가</button></div>
        <ReportTypes />
        <button type="button" onClick={() => setMsg("시험 메일은 실제 연결 후 보낼 수 있습니다.")} className="mt-3 rounded border border-(--wn-line) bg-white px-3 py-1.5 text-xs">시험 메일 보내기</button>
      </Card>
      <Card>
        <h2 className="text-sm font-semibold">서비스 내</h2>
        <p className="mt-1 text-xs text-(--wn-muted)">수신자 역할 전체 1명</p>
        <ReportTypes />
        <p className="mt-2 text-xs text-(--wn-muted)">알림 목록을 새로 만들어야 해서 부담이 큽니다(회의 검토 중).</p>
      </Card>
      {msg ? <p role="status" className="text-xs text-(--wn-muted) md:col-span-3">{msg}</p> : null}
    </div>
  );
}

function Schedule() {
  const [time, setTime] = useState("08:30");
  const [days, setDays] = useState<Record<string, boolean>>({ 월: true, 화: true, 수: true, 목: true, 금: true, 토: false, 일: false });
  const [keep, setKeep] = useState("합의 필요");
  return (
    <Card className="max-w-xl space-y-4">
      <label className="block text-sm">일일 종합 보고서 초안 만드는 시각(KST)
        <input type="time" value={time} onChange={(e) => setTime(e.target.value)} className="mt-1 block rounded border border-(--wn-line) px-2 py-1.5" />
        <span className="mt-1 block text-xs text-(--wn-muted)">운영 08:30 기준. 테스트 환경은 EKS가 평일 13:40–17:30에만 켜져 있어 이 안에 있어야 합니다.</span>
      </label>
      <fieldset>
        <legend className="text-sm">가동일</legend>
        <div className="mt-1 flex gap-3 text-sm">{Object.keys(days).map((d) => <label key={d} className="flex items-center gap-1"><input type="checkbox" checked={days[d]} onChange={(e) => setDays({ ...days, [d]: e.target.checked })} />{d}</label>)}</div>
      </fieldset>
      <label className="block text-sm">보고서·기록 보관 기간
        <select value={keep} onChange={(e) => setKeep(e.target.value)} className="mt-1 block rounded border border-(--wn-line) bg-white px-2 py-1.5"><option>합의 필요</option><option>1년</option><option>3년</option></select>
        <span className="mt-1 block text-xs text-(--wn-warn)">팀·보안 합의가 필요한 값입니다. 확정 전에는 기본값을 정하지 않았습니다.</span>
      </label>
      <p className="text-xs text-(--wn-muted)">화면 확인용이며 저장되지 않습니다.</p>
    </Card>
  );
}

function Links() {
  const rows: { name: string; ok: boolean; note?: string }[] = [
    { name: "보안 RDS (일일 로그)", ok: true },
    { name: "incident DB view", ok: true },
    { name: "OPS 알림 수신 API", ok: true },
    { name: "AI 모델 (LLM)", ok: false, note: "응답 느림" },
    { name: "token_vault (원문 복원)", ok: true },
  ];
  return (
    <Card className="overflow-x-auto p-0">
      <table className="w-full text-left text-sm">
        <caption className="sr-only">연동 상태</caption>
        <thead className="border-b border-(--wn-line) bg-(--wn-cream)/50 text-xs text-(--wn-muted)"><tr><th scope="col" className="px-3 py-2 font-medium">연결 대상</th><th scope="col" className="px-3 py-2 font-medium">상태</th><th scope="col" className="px-3 py-2 font-medium">마지막 성공</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.name} className="border-b border-(--wn-line) last:border-0">
              <td className="px-3 py-2">{r.name}</td>
              <td className="px-3 py-2"><Pill tone={r.ok ? "ok" : "warn"}>{r.ok ? "정상" : r.note}</Pill></td>
              <td className="px-3 py-2 text-xs tabular-nums">{kst("2026-12-11T23:30:00Z")} KST</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="px-4 py-2 text-xs text-(--wn-muted)">이 로컬 화면은 보안 RDS에 연결하지 않습니다. 위 상태는 가상 값입니다.</p>
    </Card>
  );
}

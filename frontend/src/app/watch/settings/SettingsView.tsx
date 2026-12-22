"use client";

import Link from "next/link";
import { useState } from "react";

import { Card, Pill, useRole } from "../_components/Shell";
import { localReadOnlyPreview, useWatchReadAccess } from "../_components/readAccess";
import { kst } from "../_data";
import { People } from "./People";

const TABS = ["사람·역할", "받는 곳·채널", "일정·보관", "연동 상태"] as const;

export function SettingsView() {
  const { role } = useRole();
  const access = useWatchReadAccess({ adminOnly: true });
  const [tab, setTab] = useState<(typeof TABS)[number]>("사람·역할");

  if (access.isLoading) return <Card><p role="status" className="text-sm">관리자 권한을 확인하고 있습니다.</p></Card>;
  if (access.needsLogin) return (
    <Card className="text-sm">설정은 관리자 계정으로 로그인한 뒤 이용할 수 있습니다.
      <Link href="/login" className="ml-3 text-(--wn-navy) underline underline-offset-4">로그인</Link>
    </Card>
  );
  if (!access.canRead || (localReadOnlyPreview && role !== "admin")) {
    return <Card className="text-sm">설정은 관리자만 볼 수 있습니다.</Card>;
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
      {tab === "사람·역할" ? localReadOnlyPreview ? (
        <Card className="text-sm">계정별 권한은 관리자 계정으로 로그인한 뒤 확인하고 변경할 수 있습니다.
          <a href="http://localhost:3000/watch/settings" className="ml-3 text-(--wn-navy) underline underline-offset-4">권한 관리 열기</a>
        </Card>
      ) : access.user ? <People key={access.user.id} adminId={access.user.id} /> : null : null}
      {tab === "받는 곳·채널" ? <Channels /> : null}
      {tab === "일정·보관" ? <Schedule /> : null}
      {tab === "연동 상태" ? <Links /> : null}
    </>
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
        <span className="mt-1 block text-xs text-(--wn-muted)">기본 조회 시각은 오전 8:30(KST)입니다.</span>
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
      <p className="px-4 py-2 text-xs text-(--wn-muted)">연결 상태는 예시입니다.</p>
    </Card>
  );
}

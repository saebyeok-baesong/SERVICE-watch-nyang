type CitationIssue = {
  section: string;
  slot: string;
  paragraph: number | null;
  reason: "missing" | "invalid" | "limit";
  invalid_refs: string[];
  allowed_refs: string[];
  redacted: boolean;
};

export type AnalysisAttempt = {
  id: string;
  mode: "original" | "retry" | "latest";
  attempted_at: string;
  input_no: number;
  log_count: number;
  status?: "running" | "failed" | "succeeded";
  error_code?: string | null;
  citation_errors?: CitationIssue[] | null;
};

const modes = { original: "최초 초안", retry: "같은 입력으로 재시도", latest: "최신 로그로 다시 분석" };
const statuses = { running: "분석 중", failed: "분석 실패", succeeded: "분석 완료" };
const sections: Record<string, string> = {
  detection: "탐지", judgment: "분석 판단", impact: "영향 범위", response: "조치와 복구 확인",
  review: "확인 필요", summary: "요약", findings: "핵심 이슈", actions: "조치 결과",
};
const errors: Record<string, string> = {
  URGENT_CITATION_NOT_FOUND: "입력에 없는 근거 코드를 인용했습니다.",
  REPORT_CITATION_NOT_FOUND: "입력에 없는 근거 코드를 인용했습니다.",
  URGENT_UNGROUNDED_CARD: "항목에 필요한 근거를 확인하지 못했습니다.",
  URGENT_TIMELINE_MISMATCH: "타임라인이 원본 기록과 일치하지 않습니다.",
  URGENT_INPUT_MISMATCH: "분석 입력과 저장된 근거 목록이 다릅니다.",
  REPORT_RECOVERY_CHANGED: "저장 직전에 복구 상태가 변경됐습니다.",
  LLM_TIMEOUT: "분석 응답 대기 시간이 초과됐습니다.",
  LLM_BAD_OUTPUT: "분석 응답 형식이 올바르지 않습니다.",
  LLM_PROVIDER_ERROR: "분석 서비스 요청에 실패했습니다.",
  APPLE_MODEL_ERROR: "기기 내 분석 요청에 실패했습니다.",
  ANALYSIS_INTERRUPTED: "분석 도중 실행이 중단됐습니다.",
};
const kst = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
});

function CitationFailure({ issue }: { issue: CitationIssue }) {
  const slot = issue.slot === "recovery_ref" ? "복구 확인" : issue.slot === "supporting_refs" ? "보조 근거"
    : issue.section === "response" && issue.slot === "ref_ids" ? "조치" : null;
  const invalid = [...issue.invalid_refs, ...(issue.redacted ? ["코드 외 입력은 비공개"] : [])];
  return <div className="mt-2 border-l-2 border-(--wn-line) pl-3">
    <p className="font-semibold">{sections[issue.section] ?? "근거 검증"}
      {issue.paragraph ? ` · ${issue.paragraph}번째 문단` : ""}{slot ? ` · ${slot}` : ""}</p>
    <dl className="mt-1 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1">
      <dt className="text-(--wn-muted)">인용 오류</dt>
      <dd className="font-semibold text-(--wn-danger)">{issue.reason === "missing" ? "필수 근거 누락"
        : issue.reason === "limit" ? "인용 개수 초과" : invalid.join(", ") || "잘못된 근거 형식"}</dd>
      <dt className="text-(--wn-muted)">허용된 근거 코드</dt>
      <dd className="max-h-32 overflow-y-auto break-words font-mono text-(--wn-navy)">
        {issue.allowed_refs.join(", ") || "해당하는 기록 없음"}
      </dd>
    </dl>
  </div>;
}

export function AnalysisAttempts({ attempts }: { attempts: AnalysisAttempt[] }) {
  return <ul className="mt-3 divide-y divide-(--wn-line) border-t border-(--wn-line) text-sm">
    {attempts.map(attempt => {
      const failed = attempt.status === "failed";
      const code = attempt.error_code;
      const issues = attempt.citation_errors;
      return <li key={attempt.id} className="py-3">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
          <span className="font-medium">{attempt.status ? `${attempt.id}차 · ` : ""}{modes[attempt.mode]}
            {attempt.status && <span className={failed ? "text-(--wn-danger)" : ""}> · {statuses[attempt.status]}</span>}
          </span>
          <span>입력 묶음 {attempt.input_no} · {attempt.log_count}건</span>
          <time className="text-(--wn-muted)" dateTime={attempt.attempted_at}>{kst.format(new Date(attempt.attempted_at))} KST</time>
        </div>
        {failed && <div className="mt-2">
          <p>{code && errors[code] || "분석을 완료하지 못했습니다."}
            {code && <code className="ml-2 break-all text-xs text-(--wn-muted)">{code}</code>}
          </p>
          {issues?.length ? <>
            {issues.map((issue, index) => <CitationFailure key={index} issue={issue} />)}
            <p className="mt-2 text-xs text-(--wn-muted)">분석 당시의 입력 코드입니다. 보고서의 근거 번호와 다를 수 있습니다.</p>
          </> : code && ["URGENT_CITATION_NOT_FOUND", "REPORT_CITATION_NOT_FOUND", "URGENT_UNGROUNDED_CARD"].includes(code)
            ? <p className="mt-1 text-(--wn-muted)">이 시도에는 실패한 항목과 근거 코드가 기록되지 않았습니다.</p> : null}
        </div>}
      </li>;
    })}
  </ul>;
}

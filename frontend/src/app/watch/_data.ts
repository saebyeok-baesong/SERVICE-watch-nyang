// 화면 확인용 가상 데이터입니다. 실제 로그·사용자·IP가 아니며, 값은 모두 지어낸 마스킹 토큰입니다.
// 필드 이름은 로그 합의 문서 v2.2(schema 1.0)를 따릅니다. 백엔드 연결 전까지 이 파일이 데이터 출처입니다.

export type Category = "security" | "audit" | "application" | "infrastructure";
export type Level = "DEBUG" | "INFO" | "WARN" | "ERROR" | "FATAL";
export type Outcome = "success" | "failure" | "unknown";

export type LogEvent = {
  event_id: string;
  timestamp: string; // UTC, 끝에 Z
  service: string;
  environment: "development" | "staging" | "production";
  source: "application" | "proxy" | "database" | "container" | "cloud" | "collector";
  category: Category;
  event_name: string;
  level: Level;
  outcome: Outcome;
  actor_ref: string | null;
  ip_ref?: string;
  http?: { method: string; route: string; status_code: number; duration_ms: number };
  error_code?: string;
  rule_id?: string;
  resource_ref?: string;
  incident_id?: string;
  note?: string; // 화면 설명용(실제 로그 필드 아님)
};

const id = (n: number) => `9b2e6c1a-${String(n).padStart(4, "0")}-4f00-a000-0000000000${String(n).padStart(2, "0")}`;

const base = { service: "watchnyang-api", environment: "production" as const };

// 한국 날짜 2026-12-11 = UTC 2026-12-10T15:00Z ~ 2026-12-11T15:00Z
export const LOGS: LogEvent[] = [
  { ...base, event_id: id(1), timestamp: "2026-12-10T17:10:03.000Z", source: "application", category: "security", event_name: "auth.login_failed", level: "WARN", outcome: "failure", actor_ref: null, ip_ref: "ip_tok_7f3a91", http: { method: "POST", route: "/api/auth/login", status_code: 401, duration_ms: 35 }, error_code: "AUTH_INVALID_CREDENTIALS", rule_id: "R-BRUTE-01" },
  { ...base, event_id: id(2), timestamp: "2026-12-10T17:10:09.000Z", source: "application", category: "security", event_name: "auth.login_failed", level: "WARN", outcome: "failure", actor_ref: null, ip_ref: "ip_tok_7f3a91", http: { method: "POST", route: "/api/auth/login", status_code: 401, duration_ms: 33 }, error_code: "AUTH_INVALID_CREDENTIALS", rule_id: "R-BRUTE-01" },
  { ...base, event_id: id(3), timestamp: "2026-12-10T17:10:14.000Z", source: "application", category: "security", event_name: "auth.login_failed", level: "WARN", outcome: "failure", actor_ref: null, ip_ref: "ip_tok_7f3a91", http: { method: "POST", route: "/api/auth/login", status_code: 401, duration_ms: 36 }, error_code: "AUTH_INVALID_CREDENTIALS", rule_id: "R-BRUTE-01" },
  { ...base, event_id: id(4), timestamp: "2026-12-10T17:11:02.000Z", source: "application", category: "security", event_name: "auth.login_failed", level: "WARN", outcome: "failure", actor_ref: null, ip_ref: "ip_tok_7f3a91", http: { method: "POST", route: "/api/auth/login", status_code: 401, duration_ms: 34 }, error_code: "AUTH_INVALID_CREDENTIALS", rule_id: "R-BRUTE-01" },
  { ...base, event_id: id(5), timestamp: "2026-12-10T17:12:40.000Z", source: "application", category: "security", event_name: "auth.login_failed", level: "ERROR", outcome: "failure", actor_ref: null, ip_ref: "ip_tok_7f3a91", http: { method: "POST", route: "/api/auth/login", status_code: 429, duration_ms: 12 }, error_code: "AUTH_LOCKED", rule_id: "R-BRUTE-01", note: "연속 5회 실패 → 5분 잠금(요청 제한)" },
  { ...base, event_id: id(6), timestamp: "2026-12-10T19:42:51.000Z", source: "application", category: "security", event_name: "access.denied", level: "WARN", outcome: "failure", actor_ref: "usr_tok_c41d02", ip_ref: "ip_tok_b20e55", http: { method: "GET", route: "/api/reports/{id}", status_code: 403, duration_ms: 18 }, error_code: "FORBIDDEN_ROLE", rule_id: "R-AUTHZ-02", resource_ref: "res_tok_rpt_0087" },
  { ...base, event_id: id(7), timestamp: "2026-12-10T22:05:17.000Z", source: "application", category: "security", event_name: "security.injection_flagged", level: "WARN", outcome: "failure", actor_ref: "usr_tok_e9a713", ip_ref: "ip_tok_44c8d0", rule_id: "R-INJ-03", resource_ref: "res_tok_doc_5521", note: "문서 업로드 내용이 탐지 규칙에 걸림(탐지 원문은 저장하지 않음)" },
  { ...base, event_id: id(8), timestamp: "2026-12-10T23:30:00.000Z", source: "application", category: "application", event_name: "auth.login_succeeded", level: "INFO", outcome: "success", actor_ref: "usr_tok_a07b66", ip_ref: "ip_tok_91d3f2", http: { method: "POST", route: "/api/auth/login", status_code: 200, duration_ms: 88 } },
  { ...base, event_id: id(9), timestamp: "2026-12-11T00:02:11.000Z", source: "application", category: "application", event_name: "upload.succeeded", level: "INFO", outcome: "success", actor_ref: "usr_tok_a07b66", ip_ref: "ip_tok_91d3f2", http: { method: "POST", route: "/api/documents", status_code: 201, duration_ms: 640 }, resource_ref: "res_tok_doc_5530" },
  { ...base, event_id: id(10), timestamp: "2026-12-11T01:18:44.000Z", source: "application", category: "application", event_name: "document.viewed", level: "INFO", outcome: "success", actor_ref: "usr_tok_c41d02", ip_ref: "ip_tok_b20e55", http: { method: "GET", route: "/api/documents/{id}", status_code: 200, duration_ms: 71 }, resource_ref: "res_tok_doc_5530" },
  { ...base, event_id: id(11), timestamp: "2026-12-11T03:10:00.000Z", source: "application", category: "audit", event_name: "report.created", level: "INFO", outcome: "success", actor_ref: null, resource_ref: "res_tok_rpt_0088", note: "RPT-D-20261210-000 AI 초안 생성(전날 보고서)" },
  { ...base, event_id: id(12), timestamp: "2026-12-11T03:44:20.000Z", source: "application", category: "audit", event_name: "report.approved", level: "INFO", outcome: "success", actor_ref: "usr_tok_sec001", resource_ref: "res_tok_rpt_0088", note: "RPT-D-20261210-002 승인(반려 뒤 다시 작성한 판)" },
  { ...base, event_id: id(13), timestamp: "2026-12-11T05:00:00.000Z", source: "container", category: "infrastructure", event_name: "infra.pod_restarted", level: "ERROR", outcome: "failure", actor_ref: null, resource_ref: "res_tok_pod_api2", error_code: "OOM_KILLED", incident_id: "INC-20261211-001", note: "이벤트 이름은 아직 합의 전(추가 검토 목록)" },
  { ...base, event_id: id(14), timestamp: "2026-12-11T05:01:30.000Z", source: "proxy", category: "application", event_name: "http.request_completed", level: "ERROR", outcome: "failure", actor_ref: "usr_tok_a07b66", ip_ref: "ip_tok_91d3f2", http: { method: "POST", route: "/api/documents/{id}/analyze", status_code: 503, duration_ms: 30012 }, error_code: "UPSTREAM_UNAVAILABLE", incident_id: "INC-20261211-001", note: "이벤트 이름은 아직 합의 전(추가 검토 목록)" },
  { ...base, event_id: id(15), timestamp: "2026-12-11T05:04:10.000Z", source: "proxy", category: "application", event_name: "http.request_completed", level: "ERROR", outcome: "failure", actor_ref: "usr_tok_e9a713", ip_ref: "ip_tok_44c8d0", http: { method: "POST", route: "/api/documents/{id}/analyze", status_code: 502, duration_ms: 1204 }, error_code: "UPSTREAM_UNAVAILABLE", incident_id: "INC-20261211-001" },
  { ...base, event_id: id(16), timestamp: "2026-12-11T05:25:00.000Z", source: "application", category: "audit", event_name: "incident.owner_assigned", level: "INFO", outcome: "success", actor_ref: "usr_tok_infra01", incident_id: "INC-20261211-001", note: "장애 조치 이벤트(추가 검토 목록)" },
  { ...base, event_id: id(17), timestamp: "2026-12-11T05:52:00.000Z", source: "application", category: "audit", event_name: "incident.auto_action_applied", level: "WARN", outcome: "success", actor_ref: null, incident_id: "INC-20261211-001", rule_id: "R-OPS-30MIN", note: "30분 초과 대기 → 직전 배포로 롤백(자동 조치, 사후 보고 대상)" },
  { ...base, event_id: id(18), timestamp: "2026-12-11T06:05:00.000Z", source: "application", category: "audit", event_name: "incident.recovered", level: "INFO", outcome: "success", actor_ref: "usr_tok_infra01", incident_id: "INC-20261211-001", note: "해결 확인: 분석 API 정상 응답" },
  { ...base, event_id: id(19), timestamp: "2026-12-11T07:30:12.000Z", source: "application", category: "security", event_name: "privacy.token_resolution_requested", level: "INFO", outcome: "success", actor_ref: "usr_tok_sec001", resource_ref: "res_tok_usr_c41d02", note: "원문 조회: 사유 코드 INCIDENT_REVIEW (조회 기록 남음)" },
  { ...base, event_id: id(20), timestamp: "2026-12-11T09:12:33.000Z", source: "application", category: "application", event_name: "upload.failed", level: "WARN", outcome: "failure", actor_ref: "usr_tok_e9a713", ip_ref: "ip_tok_44c8d0", http: { method: "POST", route: "/api/documents", status_code: 413, duration_ms: 95 }, error_code: "UPLOAD_TOO_LARGE" },
  { ...base, event_id: id(21), timestamp: "2026-12-11T11:00:00.000Z", source: "application", category: "security", event_name: "access.denied", level: "WARN", outcome: "failure", actor_ref: "usr_tok_c41d02", ip_ref: "ip_tok_b20e55", http: { method: "GET", route: "/api/reports/{id}", status_code: 403, duration_ms: 17 }, error_code: "FORBIDDEN_ROLE", rule_id: "R-AUTHZ-02", resource_ref: "res_tok_rpt_0087" },
  { ...base, event_id: id(22), timestamp: "2026-12-11T13:41:50.000Z", source: "application", category: "application", event_name: "auth.login_succeeded", level: "INFO", outcome: "success", actor_ref: "usr_tok_sec001", ip_ref: "ip_tok_5a6e10", http: { method: "POST", route: "/api/auth/login", status_code: 200, duration_ms: 92 } },
];

export const logById = (eventId: string) => LOGS.find((l) => l.event_id === eventId);

// ── 대시보드 ───────────────────────────────────────────────
export const REPORT_DATE = "2026-12-11"; // 한국 날짜

export const COLLECTION = {
  state: "수집 완료" as "수집 완료" | "일부 수집" | "수집 누락" | "비가동일",
  areas: [
    { name: "서비스(application)", last: "2026-12-11T14:59:58Z" },
    { name: "인프라(infrastructure)", last: "2026-12-11T14:59:41Z" },
    { name: "보안(security·audit)", last: "2026-12-11T14:59:52Z" },
  ],
};

export const METRICS = [
  { key: "requests", label: "요청 수", value: 48210, prev: 45870, unit: "건", worseWhenUp: false },
  { key: "err5xx", label: "5xx 비율", value: 0.42, prev: 0.18, unit: "%", worseWhenUp: true },
  { key: "p95", label: "p95 응답 시간", value: 412, prev: 380, unit: "ms", worseWhenUp: true },
  { key: "loginFail", label: "로그인 실패", value: 37, prev: 9, unit: "건", worseWhenUp: true },
  { key: "blocked", label: "차단", value: 12, prev: 0, unit: "건", worseWhenUp: true },
];

// 시간대별(한국 시간 0~23시) 요청 수와 오류 수. 규칙으로 만든 가짜 값
export const HOURLY = Array.from({ length: 24 }, (_, h) => {
  const wave = Math.sin(((h - 5) / 24) * Math.PI * 2) * 0.5 + 0.55;
  const requests = Math.round(900 + wave * 2400 + (h % 3) * 80);
  const errors = h === 14 ? 96 : h === 2 ? 22 : Math.round(requests * 0.0015);
  return { hour: h, requests, errors };
});

export type Incident = {
  incident_id: string;
  title: string;
  severity: "P1" | "P2" | "P3" | "P4";
  status: "처리 중" | "완료";
  area: "서비스" | "인프라" | "보안";
  owner: string;
  detected: string; // UTC
  resolved?: string; // UTC
  auto_action?: boolean;
  evidence: string[]; // event_id
};

export const INCIDENTS: Incident[] = [
  { incident_id: "INC-20261211-001", title: "문서 분석 API 5xx 급증 (Pod OOMKilled)", severity: "P2", status: "완료", area: "인프라", owner: "인프라 담당 A", detected: "2026-12-11T05:00:00Z", resolved: "2026-12-11T06:05:00Z", auto_action: true, evidence: [id(13), id(14), id(15), id(16), id(17), id(18)] },
  { incident_id: "SEC-20261211-001", title: "로그인 시도 급증 (동일 IP 토큰 반복 실패)", severity: "P3", status: "처리 중", area: "보안", owner: "보안 담당 B", detected: "2026-12-10T17:10:03Z", evidence: [id(1), id(2), id(3), id(4), id(5)] },
];

// ── 보고서 ─────────────────────────────────────────────────
export type ReportStatus = "초안" | "작성 완료" | "승인 대기" | "승인됨" | "반려됨" | "전달됨";

// 보고서 상태 표시 (헤더·목록 공통). 진행 중은 와치냥 남색, 끝나면 초록, 반려는 붉은색
export const STATUS_LABEL: Record<ReportStatus, string> = { 초안: "초안 작성 중", "작성 완료": "작성 완료", "승인 대기": "승인 대기", 승인됨: "승인", 반려됨: "반려", 전달됨: "전달 완료" };
export const STATUS_COLOR: Record<ReportStatus, string> = {
  초안: "text-(--wn-navy)",
  "작성 완료": "text-(--wn-navy)",
  "승인 대기": "text-(--wn-navy)",
  승인됨: "text-(--wn-navy)",
  반려됨: "text-(--wn-danger)",
  전달됨: "text-(--wn-ok)",
};

// 문서 번호 표기 = 고유 번호 + 판 3자리 (예 RPT-D-20261214-000). DB에는 둘을 따로 저장
export const pad3 = (n: number) => String(n).padStart(3, "0");
export const docNo = (id: string, version: number) => `${id}-${pad3(version)}`;

export type ReportRow = {
  report_id: string;
  // 보고서는 2가지: 하루 한 번 종합하는 일일 종합 보고서, 장애가 날 때마다 발행하는 긴급 장애 조치 보고서
  // 전날 긴급 장애 조치 보고서는 일일 종합 보고서 뒷장에 붙으므로 '일일 긴급 종합'은 따로 없다
  kind: "일일" | "긴급";
  title: string;
  period: string;
  status: ReportStatus;
  version: number;
  updated: string;
  waitingFor?: string; // 승인 대기일 때 지금 차례인 승인자
  step?: number; // 몇 차 승인 대기인지
};

export const REPORTS: ReportRow[] = [
  // 번호(2026-12-15 확정): 일일 RPT-D-YYYYMMDD, 긴급 RPT-I-{사건·장애 번호}. 화면에는 끝에 판 3자리를 붙여 보여 준다(AI 초안 000)
  { report_id: "RPT-D-20261211", kind: "일일", title: "2026-12-11 일일 종합 보고서", period: "2026-12-11", status: "초안", version: 0, updated: "2026-12-11T23:30:00Z" },
  { report_id: "RPT-I-INC-20261211-001", kind: "긴급", title: "INC-20261211-001 긴급 장애 조치 보고서 (최종보)", period: "2026-12-11", status: "승인 대기", version: 1, updated: "2026-12-11T06:20:00Z", waitingFor: "정팀장", step: 1 },
  { report_id: "RPT-D-20261210", kind: "일일", title: "2026-12-10 일일 종합 보고서 (반려 후 재작성)", period: "2026-12-10", status: "전달됨", version: 2, updated: "2026-12-10T23:44:00Z" },
  { report_id: "RPT-D-20261209", kind: "일일", title: "2026-12-09 일일 종합 보고서 (이슈 0건)", period: "2026-12-09", status: "전달됨", version: 1, updated: "2026-12-09T23:35:00Z" },
  { report_id: "RPT-D-20261208", kind: "일일", title: "2026-12-08 일일 종합 보고서 (수집 누락)", period: "2026-12-08", status: "반려됨", version: 1, updated: "2026-12-08T23:36:00Z" },
];

export type ReportItem = {
  no: number;
  heading: string;
  filledBy: "시스템" | "AI" | "시스템 + AI" | "AI + 검토자" | "AI + 담당자" | "담당자";
  body: string;
  evidence: string[]; // event_id 또는 장애 번호
  confidence?: number; // AI 판단 신뢰도(%)
};

// 일일 종합 보고서 양식 0~7. 모든 항목에 근거를 붙였고, 근거 없는 문장은 만들지 않았다.
export const DAILY_DRAFT: { id: string; version: number; model: string; generatedAt: string; items: ReportItem[] } = {
  id: "RPT-D-20261211",
  version: 0,
  model: "가상 데이터 시연용 초안(실제 AI 호출 전)",
  generatedAt: "2026-12-11T23:30:00Z",
  items: [
    { no: 0, heading: "수집 상태", filledBy: "시스템", body: "수집 완료. 3개 영역 모두 수신했습니다. 마지막 수신: 서비스 23:59:58, 인프라 23:59:41, 보안 23:59:52 (KST).", evidence: [] },
    { no: 1, heading: "한눈에 보기", filledBy: "시스템 + AI", body: "이슈 2건(P2 1건 완료, P3 1건 처리 중). 문서 분석 API 장애는 자동 조치(롤백) 뒤 복구됐고, 로그인 시도 급증은 계속 확인 중입니다.", evidence: ["INC-20261211-001", "SEC-20261211-001"], confidence: 88 },
    { no: 2, heading: "운영 지표", filledBy: "시스템", body: "요청 48,210건(전날 45,870), 5xx 0.42%(전날 0.18%), p95 412ms(전날 380ms), 로그인 실패 37건(전날 9건), 차단 12건(전날 0건).", evidence: [id(14), id(15)] },
    { no: 3, heading: "이슈 현황", filledBy: "시스템 + AI", body: "완료: INC-20261211-001 (P2, 감지~해결 65분, 자동 조치 포함). 처리 중: SEC-20261211-001 (P3, 보안 담당 B, 동일 IP 토큰의 반복 로그인 실패).", evidence: ["INC-20261211-001", "SEC-20261211-001", id(17), id(18)], confidence: 91 },
    { no: 4, heading: "보안 이벤트", filledBy: "AI", body: "동일 IP 토큰(ip_tok_7f3a91)에서 로그인 실패가 02:10~02:12 KST 사이 5회 이어져 계정 잠금(요청 제한)이 걸렸습니다. 권한 거부 2건(동일 사용자 토큰)과 인젝션 의심 1건도 있었습니다. 공격 의도로 단정할 근거는 부족합니다.", evidence: [id(1), id(5), id(6), id(21), id(7)], confidence: 54 },
    { no: 5, heading: "내일 이어서 볼 것", filledBy: "AI + 검토자", body: "SEC-20261211-001 진행 상황 확인. 롤백한 배포의 재배포 일정은 인프라 확인이 필요합니다(추후 업데이트).", evidence: ["SEC-20261211-001", "INC-20261211-001"], confidence: 72 },
    { no: 6, heading: "긴급 장애 조치 사후 보고", filledBy: "시스템", body: "이날 발행한 긴급 장애 조치 보고서 1건(RPT-I-INC-20261211-001, 자동 조치 1건)을 이 보고서 뒷장에 붙였습니다.", evidence: ["INC-20261211-001"] },
    { no: 7, heading: "승인", filledBy: "시스템", body: "승인자·승인 시각·승인 버전·수신처는 승인할 때 기록됩니다. 현재: 미승인(v1).", evidence: [] },
  ],
};

export const REJECT_REASONS = [
  { code: "EVIDENCE_MISSING", label: "근거가 부족하거나 맞지 않음" },
  { code: "WRONG_SEVERITY", label: "심각도 판단이 틀림" },
  { code: "WRONG_NUMBERS", label: "지표 숫자가 맞지 않음" },
  { code: "NEEDS_MORE_INFO", label: "추가 확인 필요" },
  { code: "OTHER", label: "기타(직접 입력)" },
];

export const SEVERITY_LABEL: Record<string, string> = { P1: "P1 치명", P2: "P2 높음", P3: "P3 보통", P4: "P4 낮음" };

export function kst(iso: string, withDate = true): string {
  const d = new Date(new Date(iso).getTime() + 9 * 3600 * 1000);
  const p = (n: number) => String(n).padStart(2, "0");
  const t = `${p(d.getUTCHours())}:${p(d.getUTCMinutes())}:${p(d.getUTCSeconds())}`;
  return withDate ? `${d.getUTCFullYear()}-${p(d.getUTCMonth() + 1)}-${p(d.getUTCDate())} ${t}` : t;
}

// ── 홈: 역할·영역·진행 상태 ─────────────────────────────────
export type Role = "security" | "infra" | "service" | "admin";
export const ROLES: { v: Role; l: string }[] = [
  { v: "security", l: "보안 담당" },
  { v: "infra", l: "인프라 담당" },
  { v: "service", l: "서비스 담당" },
  { v: "admin", l: "관리자" },
];
export type Area = "보안" | "인프라" | "서비스";
export const ROLE_AREA: Record<Role, Area | "전체"> = { security: "보안", infra: "인프라", service: "서비스", admin: "전체" };

// 영역별 어제 요약 (가상). 세 영역을 같은 모양으로 보여 준다
export const AREA_SUMMARY: { area: Area; lines: { label: string; value: string }[]; worst: "P1" | "P2" | "P3" | "P4" | null; open: number; done: number }[] = [
  { area: "보안", lines: [{ label: "로그인 실패", value: "37건" }, { label: "권한 거부", value: "2건" }, { label: "인젝션 의심", value: "1건" }], worst: "P3", open: 1, done: 0 },
  { area: "인프라", lines: [{ label: "Pod 재시작", value: "1건(OOM)" }, { label: "자동 조치", value: "1건(롤백)" }, { label: "수집 지연", value: "없음" }], worst: "P2", open: 0, done: 1 },
  { area: "서비스", lines: [{ label: "5xx 비율", value: "0.42%" }, { label: "p95 응답", value: "412ms" }, { label: "업로드 실패", value: "1건" }], worst: null, open: 0, done: 0 },
];

// 역할별 '내가 할 일' (가상). 같은 틀에서 이 목록만 달라진다
export const TASKS: Record<Role, { text: string; href: string; tag: string }[]> = {
  security: [
    { text: "RPT-D-20261211 일일 종합 보고서 작성 완료·승인 요청", href: "/watch/reports/RPT-D-20261211", tag: "초안" },
    { text: "SEC-20261211-001 로그인 시도 급증 확인", href: "/watch/logs?incident=SEC-20261211-001", tag: "처리 중" },
    { text: "RPT-D-20261208 반려 보고서 다시 작성(판 올리기)", href: "/watch/reports", tag: "반려됨" },
  ],
  infra: [
    { text: "INC-20261211-001 자동 조치(롤백) 결과 확인", href: "/watch/logs?incident=INC-20261211-001", tag: "사후 확인" },
    { text: "RPT-I-INC-20261211-001 긴급 장애 조치 보고서 수정 필요 여부 확인", href: "/watch/reports/RPT-I-INC-20261211-001", tag: "승인 대기" },
  ],
  service: [
    { text: "INC-20261211-001 원인 관련 코드 수정 요청 확인", href: "/watch/logs?incident=INC-20261211-001", tag: "수정 요청" },
    { text: "전달된 일일 종합 보고서 읽기", href: "/watch/reports/RPT-D-20261210/read", tag: "전달됨" },
  ],
  admin: [
    { text: "전달된 일일 종합 보고서 읽기", href: "/watch/reports/RPT-D-20261210/read", tag: "전달됨" },
    { text: "처리 중 이슈 1건 현황 확인", href: "/watch/logs?incident=SEC-20261211-001", tag: "처리 중" },
  ],
};

// 보고서 진행 단계: 초안 작성 중 → 승인 대기 → 승인 → 전달 완료 (반려는 따로)
export const STAGES = ["초안 작성 중", "승인 대기", "승인", "전달 완료"] as const;
export const stageOf = (s: ReportStatus): number => (s === "초안" ? 0 : s === "승인 대기" ? 1 : s === "승인됨" ? 2 : s === "전달됨" ? 3 : -1);

// 긴급 장애 조치 보고서(건별) 양식 0~11. 모든 항목에 근거(event_id·장애 번호)를 붙였다.
const INC = "INC-20261211-001";
export const URGENT_DRAFT: { id: string; stage: "1보" | "경과보" | "최종보"; version: number; generatedAt: string; items: ReportItem[] } = {
  id: "RPT-I-INC-20261211-001",
  stage: "최종보",
  version: 1,
  generatedAt: "2026-12-11T06:20:00Z",
  items: [
    { no: 0, heading: "수집 상태", filledBy: "시스템", body: "수집 완료. 서비스·인프라 영역 로그를 모두 수신했습니다(마지막 수신 15:19 KST).", evidence: [] },
    { no: 1, heading: "한눈에 보기", filledBy: "시스템", body: `${INC} 문서 분석 API 5xx 급증(Pod OOMKilled). 영역 인프라, 대상 서비스 watchnyang-api, 최종 심각도 P2.`, evidence: [INC] },
    { no: 2, heading: "시간", filledBy: "시스템", body: "발생 14:00:00 · 담당 지정 14:25:00 · 조치(자동 롤백) 14:52:00 · 해결 15:05:00 (KST). 해결까지 65분. 감지 시각은 알림 수신 기록이 있어야 계산할 수 있어 추후 업데이트합니다.", evidence: [id(13), id(16), id(17), id(18)] },
    { no: 3, heading: "감지 근거", filledBy: "시스템", body: "Pod 재시작(OOM_KILLED)과 분석 API 502·503 응답이 이어졌습니다. 감지 경로와 원본 알림은 OPS 알림 수신 기록 연결 뒤 채웁니다.", evidence: [id(13), id(14), id(15)] },
    { no: 4, heading: "AI 판단", filledBy: "AI", body: "판단 심각도 P2(최종 심각도와 같음). 추정 원인: 분석 API Pod의 메모리 한도 초과로 반복 재시작.", evidence: [id(13), id(14)], confidence: 82 },
    { no: 5, heading: "판단 근거", filledBy: "AI", body: "Pod 재시작 사유가 OOM_KILLED였고, 직후 분석 API가 502·503을 반환했습니다. 같은 시간대 다른 API의 오류는 적어 분석 API에 한정된 문제로 봤습니다.", evidence: [id(13), id(14), id(15)], confidence: 82 },
    { no: 6, heading: "유사 사례", filledBy: "AI", body: "비슷한 과거 사례 없음.", evidence: [] },
    { no: 7, heading: "제안 조치와 결정", filledBy: "AI + 담당자", body: "제안: 직전 배포로 롤백. 담당자 지정 후 30분 안에 결정이 없어 30분 규칙(R-OPS-30MIN)에 따라 선 조치했습니다. 담당자의 사후 결정(승인·수정·반려)은 아직 기록되지 않았습니다.", evidence: [id(16), id(17)], confidence: 58 },
    { no: 8, heading: "실제 조치", filledBy: "담당자", body: "자동 조치: 직전 배포로 롤백(규칙 R-OPS-30MIN). 14:52에 적용했고, 15:05에 분석 API 정상 응답으로 해결을 확인했습니다. 수정 PR은 아직 없습니다.", evidence: [id(17), id(18)] },
    { no: 9, heading: "영향", filledBy: "담당자", body: "영향 기능: 문서 분석. 영향 받은 사용자 수는 로그에서 확인되지 않아 추정 불가입니다. 데이터 유실·유출 징후를 나타내는 보안 이벤트는 같은 시간대에 없었습니다.", evidence: [id(14), id(15)], confidence: 55 },
    { no: 10, heading: "재발 방지", filledBy: "담당자", body: "메모리 한도 조정과 롤백한 배포의 재배포 일정은 담당·기한이 정해지지 않았습니다(추후 업데이트).", evidence: [INC] },
    { no: 11, heading: "승인", filledBy: "시스템", body: "승인자·승인 시각·승인 버전·수신처는 승인할 때 기록됩니다. 현재: 미승인(v1).", evidence: [] },
  ],
};

export const draftFor = (reportId: string) => (reportId === DAILY_DRAFT.id ? { kind: "daily" as const, draft: DAILY_DRAFT } : reportId === URGENT_DRAFT.id ? { kind: "urgent" as const, draft: URGENT_DRAFT } : null);

// ── 사람·역할·승인자 (가상) ─────────────────────────────────
// 와치냥 전용 역할 6개. 한 사람이 여러 역할을 가질 수 있다(겸직)
export type WnRole = "admin" | "security" | "infra" | "service" | "approver" | "recipient";
export const WN_ROLES: { v: WnRole; l: string }[] = [
  { v: "admin", l: "관리자" },
  { v: "security", l: "보안 담당" },
  { v: "infra", l: "인프라 담당" },
  { v: "service", l: "서비스 담당" },
  { v: "approver", l: "승인자" },
  { v: "recipient", l: "수신자" },
];
export const OWNER_ROLES: WnRole[] = ["security", "infra", "service"]; // 담당: 보고서 수정·승인 요청
export type ReportKindKey = "daily" | "urgent";
export const KIND_KEY: Record<ReportRow["kind"], ReportKindKey> = { 일일: "daily", 긴급: "urgent" };

export type Person = {
  id: number;
  name: string;
  email: string;
  roles: WnRole[];
  approverFor: ReportKindKey[]; // 승인자일 때 승인할 수 있는 보고서 종류
  reveal: boolean; // 원문 보기 사람별 허용 (보안·인프라 담당만 가능)
  active: boolean;
  external?: boolean; // 팀 밖 사람(경영진 등)
};

export const PEOPLE: Person[] = [
  { id: 1, name: "김보안", email: "sec-kim@example.test", roles: ["security", "approver"], approverFor: ["daily"], reveal: true, active: true },
  { id: 2, name: "박인프라", email: "infra-park@example.test", roles: ["infra"], approverFor: [], reveal: true, active: true },
  { id: 3, name: "최서비스", email: "svc-choi@example.test", roles: ["service"], approverFor: [], reveal: false, active: true },
  { id: 4, name: "이관리", email: "admin-lee@example.test", roles: ["admin", "approver"], approverFor: ["urgent"], reveal: false, active: true },
  { id: 5, name: "정팀장", email: "lead-jung@example.test", roles: ["approver"], approverFor: ["daily", "urgent"], reveal: false, active: true },
  { id: 6, name: "한경영", email: "ceo-han@example.test", roles: ["approver", "recipient"], approverFor: ["daily", "urgent"], reveal: false, active: true, external: true },
  { id: 7, name: "윤이사", email: "cfo-yoon@example.test", roles: ["recipient"], approverFor: [], reveal: false, active: true, external: true },
  { id: 8, name: "수신자 E", email: "recv-e@example.test", roles: ["recipient"], approverFor: [], reveal: false, active: false },
];

// 화면 미리 보기 역할 → 그 역할로 로그인한 가상 사람
export const PREVIEW_PERSON: Record<Role, number> = { security: 1, infra: 2, service: 3, admin: 4 };
export const personById = (id: number) => PEOPLE.find((p) => p.id === id)!;

// ── 홈2 (2026-12-16 대시보드 구성안 시안) ──────────────────────
// 전일 값과 소요 시간은 화면 확인용 가상 값. 실제로는 사건의 감지·1보 발행 시각으로 계산한다
export const HOME2_PREV = { issues: 1, avgDetectMin: 4, avgReportMin: 31 };
export const HOME2_TODAY = { avgDetectMin: 2, avgReportMin: 26 };

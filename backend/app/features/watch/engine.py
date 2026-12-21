"""WatchNyang v3 기본 룰셋(14종) 실시간 단건 평가 엔진.

로그가 1건 들어올 때마다:
1) Event-time 기준 슬라이딩 윈도우를 갱신하고
2) 14개 핵심 룰(AUTH-01~02, ACC-01~05, LLM-01~05, RPT-01~02)의 1차 임계값/2차 승격 조건을 판정하며
3) 알림 대상 등급(기본 P1·P2)에 도달하면 사건(Incident)을 생성·갱신하고 알림 발송 여부를 결정합니다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from app.features.watch.ruleset import default_notify_severities, get_default_rule
from app.features.watch.schemas import (
    PolicyAction,
    RuleEvaluationResult,
    SecurityEventIn,
    Severity,
)
from app.features.watch.state import KST, InMemoryRuleStateStore, RuleStateStore

_IGNORED_INTERNAL_EVENTS = frozenset(
    {
        "incident.opened",
        "incident.action_decided",
        "report.created",
        "report.approved",
        "report.delivery_attempted",
    }
)
_NON_GUESSING_LOGIN_ERRORS = frozenset({"WITHDRAWN_USER", "INACTIVE_USER"})


@dataclass
class _MatchDecision:
    rule_id: str
    severity: Severity
    severity_before: Severity | None
    threshold_crossed: bool
    escalated: bool
    reason_code: str
    group_key: str
    summary: str
    evidence_event_ids: list[str]
    policy_action: PolicyAction | None = None
    window_counts: dict[str, int] = field(default_factory=dict)


def _is_after_hours_kst(ts: datetime, start_hour: int = 21, end_hour: int = 6) -> bool:
    hour = ts.astimezone(KST).hour
    return hour >= start_hour or hour < end_hour


def _subject_key_for_auth(event: SecurityEventIn) -> str:
    if event.subject and event.subject.login_ref:
        return event.subject.login_ref
    if event.actor and event.actor.ref:
        return event.actor.ref
    if event.ip and event.ip.ref:
        return event.ip.ref
    return "unknown_subject"


def _actor_or_ip_key(event: SecurityEventIn) -> str:
    if event.actor and event.actor.ref:
        return event.actor.ref
    if event.ip and event.ip.ref:
        return event.ip.ref
    if event.subject and event.subject.login_ref:
        return event.subject.login_ref
    return "unknown_actor"


class DefaultRuleEngine:
    """14종 기본 룰셋을 로그 1건씩 평가하는 실시간 룰 엔진."""

    def __init__(
        self,
        state: RuleStateStore | None = None,
        *,
        notify_severities: frozenset[str] | None = None,
    ) -> None:
        self.state: RuleStateStore = state or InMemoryRuleStateStore()
        self.notify_severities: frozenset[str] = (
            notify_severities if notify_severities is not None else default_notify_severities()
        )

    def evaluate(
        self,
        event: SecurityEventIn,
        *,
        notify_severities: frozenset[str] | None = None,
    ) -> RuleEvaluationResult:
        """보안 이벤트 1건을 평가하여 룰 매칭·임계값 초과·사건화·알림 여부를 반환합니다."""
        if not self.state.mark_seen_if_new(event.event_id):
            return RuleEvaluationResult(
                event_id=event.event_id,
                service_id=event.service_id,
                event_name=event.event_name,
                occurred_at=event.timestamp,
                duplicate=True,
                matched=False,
                alert_suppressed_reason="DUPLICATE_EVENT_ID",
            )

        if event.event_name in _IGNORED_INTERNAL_EVENTS:
            return RuleEvaluationResult(
                event_id=event.event_id,
                service_id=event.service_id,
                event_name=event.event_name,
                occurred_at=event.timestamp,
                matched=False,
            )

        decision = self._match_rule(event)
        if decision is None:
            return RuleEvaluationResult(
                event_id=event.event_id,
                service_id=event.service_id,
                event_name=event.event_name,
                occurred_at=event.timestamp,
                matched=False,
            )

        rule_def = get_default_rule(decision.rule_id)
        active_notify = notify_severities if notify_severities is not None else self.notify_severities
        policy_action: PolicyAction = decision.policy_action or rule_def["policy_action"]
        recommended_actions: list[str] = list(rule_def.get("recommended_actions", []))

        incident_id: str | None = None
        incident_created = False
        should_notify = False
        alert_type = None
        suppressed_reason: str | None = None
        escalated = decision.escalated
        evidence_ids = list(dict.fromkeys(decision.evidence_event_ids))

        if decision.severity in active_notify:
            transition = self.state.upsert_incident(
                service_id=event.service_id,
                rule_id=decision.rule_id,
                rule_name=rule_def["name"],
                domain=rule_def["domain"],
                group_key=decision.group_key,
                severity=decision.severity,
                occurred_at=event.timestamp,
                evidence_event_ids=evidence_ids,
            )
            incident_id = transition.incident_id
            incident_created = transition.created
            should_notify = transition.should_notify
            alert_type = transition.alert_type
            suppressed_reason = transition.suppressed_reason
            evidence_ids = transition.evidence_event_ids
            if transition.escalated:
                escalated = True

        return RuleEvaluationResult(
            event_id=event.event_id,
            service_id=event.service_id,
            event_name=event.event_name,
            occurred_at=event.timestamp,
            matched=True,
            rule_id=decision.rule_id,
            rule_name=rule_def["name"],
            domain=rule_def["domain"],
            severity=decision.severity,
            severity_before=decision.severity_before,
            threshold_crossed=decision.threshold_crossed,
            escalated=escalated,
            reason_code=decision.reason_code,
            policy_action=policy_action,
            window_counts=decision.window_counts,
            incident_id=incident_id,
            incident_created=incident_created,
            should_notify=should_notify,
            alert_type=alert_type,
            alert_suppressed_reason=suppressed_reason,
            summary=decision.summary,
            evidence_event_ids=evidence_ids,
            recommended_actions=recommended_actions,
        )

    def _match_rule(self, event: SecurityEventIn) -> _MatchDecision | None:
        name = event.event_name
        if name == "auth.login_failed":
            return self._eval_auth_login_failed(event)
        if name == "auth.login_succeeded":
            post_burst = self._eval_auth_post_burst_success(event)
            if post_burst is not None:
                return post_burst
            return self._eval_after_hours(event)
        if name == "access.role_changed":
            return self._eval_role_changed(event)
        if name in {"access.after_hours_detected", "access.resource_accessed"}:
            return self._eval_after_hours(event)
        if name == "access.denied":
            return self._eval_access_denied(event)
        if name == "llm.output_blocked":
            return self._eval_llm_output_blocked(event)
        if name == "llm.injection_detected":
            return self._eval_llm_injection(event)
        if name == "llm.pii_detected":
            return self._eval_llm_pii(event)
        if name in {"llm.dos_detected", "llm.request_passed"}:
            return self._eval_llm_dos(event)
        if name in {"report.delivery_blocked", "report.rejected"}:
            return self._eval_report_rule(event)
        return None

    # ── 도메인 1: AUTH (AUTH-01, AUTH-02) ─────────────────────────────────

    def _eval_auth_login_failed(self, event: SecurityEventIn) -> _MatchDecision:
        err_code = event.error.code if event.error else None
        if err_code in _NON_GUESSING_LOGIN_ERRORS:
            return _MatchDecision(
                rule_id="AUTH-02",
                severity="P4",
                severity_before=None,
                threshold_crossed=False,
                escalated=False,
                reason_code="NON_GUESSING_LOGIN_FAILED",
                group_key=_subject_key_for_auth(event),
                summary=f"[{event.service_id}] 비활성/탈퇴 계정 로그인 실패 ({err_code})",
                evidence_event_ids=[event.event_id],
            )

        rule = get_default_rule("AUTH-01")
        th = rule["threshold"]
        esc = rule["escalation"]
        w_short = int(th["window_seconds"])  # 180s (3m)
        need_short = int(th["count"])  # 4
        w_long = int(esc["repeat_window_seconds"])  # 3600s (1h)
        need_long = int(esc["repeat_count"])  # 10

        subject_key = _subject_key_for_auth(event)
        ip_ref = event.ip.ref if event.ip and event.ip.ref else None

        self.state.record_window_event(
            event.service_id,
            "auth_fail_subject",
            subject_key,
            event.timestamp,
            event.event_id,
            retention_seconds=max(w_long, 3600),
            meta={"ip_ref": ip_ref or ""},
        )
        short_records = self.state.query_window(event.service_id, "auth_fail_subject", subject_key, event.timestamp, w_short)
        long_records = self.state.query_window(event.service_id, "auth_fail_subject", subject_key, event.timestamp, w_long)

        cnt_3m = len(short_records)
        cnt_1h = len(long_records)
        counts = {"attempts_3m": cnt_3m, "attempts_1h": cnt_1h}

        if cnt_1h >= need_long:
            if ip_ref:
                self.state.record_window_event(
                    event.service_id,
                    "auth01_burst_ip",
                    ip_ref,
                    event.timestamp,
                    event.event_id,
                    retention_seconds=int(esc["post_burst_login_success_window_seconds"]),
                    meta={"subject_key": subject_key},
                )
            return _MatchDecision(
                rule_id="AUTH-01",
                severity="P2",
                severity_before="P3",
                threshold_crossed=True,
                escalated=True,
                reason_code="SECOND_THRESHOLD_ESCALATED",
                group_key=subject_key,
                summary=(
                    f"[{event.service_id}] 단시간 로그인 연속 실패 2차 임계 초과 "
                    f"(1시간 {cnt_1h}회 / 3분 {cnt_3m}회 · P3→P2 승격)"
                ),
                evidence_event_ids=[r.event_id for r in long_records],
                policy_action="Audit",
                window_counts=counts,
            )

        if cnt_3m >= need_short:
            if ip_ref:
                self.state.record_window_event(
                    event.service_id,
                    "auth01_burst_ip",
                    ip_ref,
                    event.timestamp,
                    event.event_id,
                    retention_seconds=int(esc["post_burst_login_success_window_seconds"]),
                    meta={"subject_key": subject_key},
                )
            return _MatchDecision(
                rule_id="AUTH-01",
                severity="P3",
                severity_before=None,
                threshold_crossed=True,
                escalated=False,
                reason_code="FIRST_THRESHOLD_REACHED",
                group_key=subject_key,
                summary=f"[{event.service_id}] 단시간 로그인 연속 실패 1차 임계 도달 (3분 {cnt_3m}회 / 1시간 {cnt_1h}회)",
                evidence_event_ids=[r.event_id for r in short_records],
                policy_action="Audit",
                window_counts=counts,
            )

        return _MatchDecision(
            rule_id="AUTH-02",
            severity="P4",
            severity_before=None,
            threshold_crossed=False,
            escalated=False,
            reason_code="SINGLE_LOGIN_FAILED",
            group_key=subject_key,
            summary=f"[{event.service_id}] 단건 로그인 실패 (3분 {cnt_3m}회 / 1시간 {cnt_1h}회)",
            evidence_event_ids=[event.event_id],
            policy_action="Pass",
            window_counts=counts,
        )

    def _eval_auth_post_burst_success(self, event: SecurityEventIn) -> _MatchDecision | None:
        ip_ref = event.ip.ref if event.ip and event.ip.ref else None
        if not ip_ref:
            return None
        rule = get_default_rule("AUTH-01")
        post_window = int(rule["escalation"]["post_burst_login_success_window_seconds"])  # 1800s (30m)
        recent_bursts = self.state.query_window(event.service_id, "auth01_burst_ip", ip_ref, event.timestamp, post_window)
        if not recent_bursts:
            return None
        subject_key = recent_bursts[-1].meta.get("subject_key") or ip_ref
        evidence = [r.event_id for r in recent_bursts] + [event.event_id]
        return _MatchDecision(
            rule_id="AUTH-01",
            severity="P2",
            severity_before="P3",
            threshold_crossed=True,
            escalated=True,
            reason_code="POST_BURST_LOGIN_SUCCEEDED",
            group_key=subject_key,
            summary=f"[{event.service_id}] 로그인 버스트 직후 30분 내 동일 IP 로그인 성공 감지 (침투 의심 · P3→P2 승격)",
            evidence_event_ids=evidence,
            policy_action="Audit",
            window_counts={"prior_burst_events": len(recent_bursts)},
        )

    # ── 도메인 2: ACC (ACC-01 ~ ACC-05) ───────────────────────────────────

    def _eval_role_changed(self, event: SecurityEventIn) -> _MatchDecision | None:
        rule_acc01 = get_default_rule("ACC-01")
        privileged = {r.lower() for r in rule_acc01["threshold"]["privileged_roles"]}
        before_role = (event.change.before if event.change else None) or (event.actor.role if event.actor else None)
        after_role = event.change.after if event.change else None
        before_is_priv = (before_role or "").lower() in privileged
        after_is_priv = (after_role or "").lower() in privileged
        is_known_ip = event.ip.is_known_ip if event.ip is not None else True
        actor_key = _actor_or_ip_key(event)

        if event.outcome == "success":
            # 비관리자가 관리자/매니저 권한 획득 + 미등록 IP(또는 명시적 비인가 권한 상승)
            if after_is_priv and not before_is_priv and not is_known_ip:
                return _MatchDecision(
                    rule_id="ACC-01",
                    severity="P1",
                    severity_before=None,
                    threshold_crossed=True,
                    escalated=False,
                    reason_code="UNAUTHORIZED_PRIVILEGE_ESCALATION",
                    group_key=actor_key,
                    summary=f"[{event.service_id}] 비인가 권한 상승 성공 ({before_role}→{after_role}, 미등록 IP)",
                    evidence_event_ids=[event.event_id],
                    policy_action="Block",
                )
            return None

        # outcome in {"failure", "blocked"}
        err_code = event.error.code if event.error else None
        # 대상 권한(change.after)이 지정되지 않은 일반 POLICY_DENIED는 ACC-05(P4)로 분류
        if after_role is None and err_code == "POLICY_DENIED":
            return self._eval_access_denied(event)

        rule_acc02 = get_default_rule("ACC-02")
        esc = rule_acc02["escalation"]
        w_sec = int(esc["repeat_window_seconds"])  # 3600s
        need = int(esc["repeat_count"])  # 3
        self.state.record_window_event(
            event.service_id,
            "acc02_role_denied",
            actor_key,
            event.timestamp,
            event.event_id,
            retention_seconds=w_sec,
        )
        recs = self.state.query_window(event.service_id, "acc02_role_denied", actor_key, event.timestamp, w_sec)
        cnt = len(recs)
        if cnt >= need:
            return _MatchDecision(
                rule_id="ACC-02",
                severity="P1",
                severity_before="P2",
                threshold_crossed=True,
                escalated=True,
                reason_code="REPEATED_PRIVILEGE_ESCALATION_ATTEMPT",
                group_key=actor_key,
                summary=f"[{event.service_id}] 권한 상승 시도 반복 차단 (1시간 {cnt}회 · P2→P1 승격)",
                evidence_event_ids=[r.event_id for r in recs],
                policy_action="Block",
                window_counts={"attempts_1h": cnt},
            )
        return _MatchDecision(
            rule_id="ACC-02",
            severity="P2",
            severity_before=None,
            threshold_crossed=True,
            escalated=False,
            reason_code="PRIVILEGE_ESCALATION_BLOCKED",
            group_key=actor_key,
            summary=f"[{event.service_id}] 권한 상승 시도 차단 ({before_role}→{after_role or 'privileged'})",
            evidence_event_ids=[r.event_id for r in recs],
            policy_action="Block",
            window_counts={"attempts_1h": cnt},
        )

    def _eval_after_hours(self, event: SecurityEventIn) -> _MatchDecision | None:
        rule_high = get_default_rule("ACC-03")
        th = rule_high["threshold"]
        is_explicit = event.event_name == "access.after_hours_detected"
        after_hours = _is_after_hours_kst(event.timestamp, int(th["after_hours_kst_start"]), int(th["after_hours_kst_end"]))
        is_unknown_ip = event.ip is not None and not event.ip.is_known_ip

        if not is_explicit and not (after_hours and is_unknown_ip):
            return None

        criticality = ((event.resource.criticality if event.resource else None) or "low").lower()
        actor_key = _actor_or_ip_key(event)

        if criticality in set(th["criticalities"]):
            esc = rule_high["escalation"]
            w_sec = int(esc["repeat_window_seconds"])  # 3600s
            need_write = int(esc["write_repeat_count"])  # 5
            self.state.record_window_event(
                event.service_id,
                "acc03_after_hours_high",
                actor_key,
                event.timestamp,
                event.event_id,
                retention_seconds=w_sec,
            )
            recs = self.state.query_window(event.service_id, "acc03_after_hours_high", actor_key, event.timestamp, w_sec)
            cnt = len(recs)
            action = str(event.meta.get("d12_action") or event.meta.get("action") or "").lower()
            is_write_success = action == "write" and event.outcome == "success"
            if is_write_success and cnt >= need_write:
                return _MatchDecision(
                    rule_id="ACC-03",
                    severity="P1",
                    severity_before="P2",
                    threshold_crossed=True,
                    escalated=True,
                    reason_code="AFTER_HOURS_HIGH_WRITE_BULK",
                    group_key=actor_key,
                    summary=f"[{event.service_id}] 업무시간 외 고중요도 자원 Write 및 반복 접근 ({cnt}회 · P2→P1 승격)",
                    evidence_event_ids=[r.event_id for r in recs],
                    policy_action="Audit",
                    window_counts={"attempts_1h": cnt},
                )
            return _MatchDecision(
                rule_id="ACC-03",
                severity="P2",
                severity_before=None,
                threshold_crossed=True,
                escalated=False,
                reason_code="AFTER_HOURS_HIGH_RESOURCE_ACCESS",
                group_key=actor_key,
                summary=f"[{event.service_id}] 업무시간 외 미등록 IP 고중요도 자원 접근 감지",
                evidence_event_ids=[r.event_id for r in recs],
                policy_action="Audit",
                window_counts={"attempts_1h": cnt},
            )

        # mid / low -> ACC-04
        rule_low = get_default_rule("ACC-04")
        esc_low = rule_low["escalation"]
        w_night = int(esc_low["repeat_window_seconds"])  # 32400s (9h)
        need_night = int(esc_low["repeat_count"])  # 5
        self.state.record_window_event(
            event.service_id,
            "acc04_after_hours_general",
            actor_key,
            event.timestamp,
            event.event_id,
            retention_seconds=w_night,
        )
        recs = self.state.query_window(event.service_id, "acc04_after_hours_general", actor_key, event.timestamp, w_night)
        cnt = len(recs)
        if cnt >= need_night:
            return _MatchDecision(
                rule_id="ACC-04",
                severity="P2",
                severity_before="P3",
                threshold_crossed=True,
                escalated=True,
                reason_code="AFTER_HOURS_GENERAL_REPEATED",
                group_key=actor_key,
                summary=f"[{event.service_id}] 업무시간 외 일반 자원 반복 접근 (야간 {cnt}회 · P3→P2 승격)",
                evidence_event_ids=[r.event_id for r in recs],
                policy_action="Pass",
                window_counts={"attempts_night": cnt},
            )
        return _MatchDecision(
            rule_id="ACC-04",
            severity="P3",
            severity_before=None,
            threshold_crossed=True,
            escalated=False,
            reason_code="AFTER_HOURS_GENERAL_ACCESS",
            group_key=actor_key,
            summary=f"[{event.service_id}] 업무시간 외 일반 자원 접근 감지 (야간 {cnt}회)",
            evidence_event_ids=[event.event_id],
            policy_action="Pass",
            window_counts={"attempts_night": cnt},
        )

    def _eval_access_denied(self, event: SecurityEventIn) -> _MatchDecision:
        rule = get_default_rule("ACC-05")
        esc = rule["escalation"]
        w_sec = int(esc["repeat_window_seconds"])  # 300s (5m)
        need = int(esc["repeat_count"])  # 5
        actor_key = _actor_or_ip_key(event)

        self.state.record_window_event(
            event.service_id,
            "acc05_denied",
            actor_key,
            event.timestamp,
            event.event_id,
            retention_seconds=w_sec,
        )
        recs = self.state.query_window(event.service_id, "acc05_denied", actor_key, event.timestamp, w_sec)
        cnt = len(recs)
        if cnt >= need:
            return _MatchDecision(
                rule_id="ACC-05",
                severity="P2",
                severity_before="P4",
                threshold_crossed=True,
                escalated=True,
                reason_code="REPEATED_ACCESS_DENIED_IDOR",
                group_key=actor_key,
                summary=f"[{event.service_id}] 문서·자원 권한 우회/IDOR 반복 탐색 (5분 {cnt}회 · P4→P2 승격)",
                evidence_event_ids=[r.event_id for r in recs],
                policy_action="Block",
                window_counts={"attempts_5m": cnt},
            )
        return _MatchDecision(
            rule_id="ACC-05",
            severity="P4",
            severity_before=None,
            threshold_crossed=False,
            escalated=False,
            reason_code="RESOURCE_ACCESS_DENIED",
            group_key=actor_key,
            summary=f"[{event.service_id}] 단건 자원 접근 거부 (5분 {cnt}회)",
            evidence_event_ids=[event.event_id],
            policy_action="Block",
            window_counts={"attempts_5m": cnt},
        )

    # ── 도메인 3: LLM (LLM-01 ~ LLM-05) ───────────────────────────────────

    def _eval_llm_output_blocked(self, event: SecurityEventIn) -> _MatchDecision:
        actor_key = _actor_or_ip_key(event)
        return _MatchDecision(
            rule_id="LLM-03",
            severity="P1",
            severity_before=None,
            threshold_crossed=True,
            escalated=False,
            reason_code="LLM_OUTPUT_LEAK_BLOCKED",
            group_key=actor_key,
            summary=f"[{event.service_id}] LLM 출력 민감정보/카나리아 유출 검출 (즉시 폐기 · P1)",
            evidence_event_ids=[event.event_id],
            policy_action="Block",
        )

    def _eval_llm_injection(self, event: SecurityEventIn) -> _MatchDecision:
        actor_key = _actor_or_ip_key(event)
        if event.policy_action == "Audit":
            return _MatchDecision(
                rule_id="LLM-01",
                severity="P2",
                severity_before=None,
                threshold_crossed=True,
                escalated=False,
                reason_code="INJECTION_AUDIT_PASSTHROUGH",
                group_key=actor_key,
                summary=f"[{event.service_id}] 프롬프트 인젝션 미차단(Audit)·간접 탐지",
                evidence_event_ids=[event.event_id],
                policy_action="Audit",
            )

        rule = get_default_rule("LLM-02")
        esc = rule["escalation"]
        w_sec = int(esc["repeat_window_seconds"])  # 3600s
        need = int(esc["repeat_count"])  # 5
        self.state.record_window_event(
            event.service_id,
            "llm02_injection_block",
            actor_key,
            event.timestamp,
            event.event_id,
            retention_seconds=w_sec,
        )
        recs = self.state.query_window(event.service_id, "llm02_injection_block", actor_key, event.timestamp, w_sec)
        cnt = len(recs)
        if cnt >= need:
            return _MatchDecision(
                rule_id="LLM-02",
                severity="P2",
                severity_before="P3",
                threshold_crossed=True,
                escalated=True,
                reason_code="REPEATED_INJECTION_BLOCKED",
                group_key=actor_key,
                summary=f"[{event.service_id}] 프롬프트 인젝션 입력 반복 차단 (1시간 {cnt}회 · P3→P2 승격)",
                evidence_event_ids=[r.event_id for r in recs],
                policy_action="Block",
                window_counts={"attempts_1h": cnt},
            )
        return _MatchDecision(
            rule_id="LLM-02",
            severity="P3",
            severity_before=None,
            threshold_crossed=True,
            escalated=False,
            reason_code="INJECTION_INPUT_BLOCKED",
            group_key=actor_key,
            summary=f"[{event.service_id}] 프롬프트 인젝션 입력 차단 (1시간 {cnt}회)",
            evidence_event_ids=[event.event_id],
            policy_action="Block",
            window_counts={"attempts_1h": cnt},
        )

    def _eval_llm_pii(self, event: SecurityEventIn) -> _MatchDecision:
        actor_key = _actor_or_ip_key(event)
        if event.policy_action == "Audit":
            rule_llm03 = get_default_rule("LLM-03")
            audit_sev: Severity = rule_llm03.get("audit_severity", "P2")
            return _MatchDecision(
                rule_id="LLM-03",
                severity=audit_sev,
                severity_before=None,
                threshold_crossed=True,
                escalated=False,
                reason_code="PII_AUDIT_PASSTHROUGH",
                group_key=actor_key,
                summary=f"[{event.service_id}] LLM 민감정보(PII) 미차단 감사 통과 감지",
                evidence_event_ids=[event.event_id],
                policy_action="Audit",
            )

        rule = get_default_rule("LLM-04")
        esc = rule["escalation"]
        w_sec = int(esc["repeat_window_seconds"])  # 3600s
        need = int(esc["repeat_count"])  # 5
        self.state.record_window_event(
            event.service_id,
            "llm04_pii_block",
            actor_key,
            event.timestamp,
            event.event_id,
            retention_seconds=w_sec,
        )
        recs = self.state.query_window(event.service_id, "llm04_pii_block", actor_key, event.timestamp, w_sec)
        cnt = len(recs)
        if cnt >= need:
            return _MatchDecision(
                rule_id="LLM-04",
                severity="P2",
                severity_before="P3",
                threshold_crossed=True,
                escalated=True,
                reason_code="REPEATED_PII_EXTRACTION_BLOCKED",
                group_key=actor_key,
                summary=f"[{event.service_id}] 민감정보(PII) 추출 요청 반복 차단 (1시간 {cnt}회 · P3→P2 승격)",
                evidence_event_ids=[r.event_id for r in recs],
                policy_action="Block",
                window_counts={"attempts_1h": cnt},
            )
        return _MatchDecision(
            rule_id="LLM-04",
            severity="P3",
            severity_before=None,
            threshold_crossed=True,
            escalated=False,
            reason_code="PII_EXTRACTION_BLOCKED",
            group_key=actor_key,
            summary=f"[{event.service_id}] 민감정보(PII) 추출 요청 차단 (1시간 {cnt}회)",
            evidence_event_ids=[event.event_id],
            policy_action="Block",
            window_counts={"attempts_1h": cnt},
        )

    def _eval_llm_dos(self, event: SecurityEventIn) -> _MatchDecision | None:
        rule = get_default_rule("LLM-05")
        th = rule["threshold"]
        metrics = event.llm_metrics
        token_limit = int(th["input_tokens"])  # 1500
        latency_limit = int(th["latency_ms"])  # 3000

        is_dos = event.event_name == "llm.dos_detected" or (
            metrics is not None
            and (
                (metrics.input_tokens is not None and metrics.input_tokens >= token_limit)
                or (metrics.latency_ms is not None and metrics.latency_ms >= latency_limit)
            )
        )
        if not is_dos:
            return None

        esc = rule["escalation"]
        w_sec = int(esc["repeat_window_seconds"])  # 600s (10m)
        need = int(esc["repeat_count"])  # 10
        actor_key = _actor_or_ip_key(event)

        self.state.record_window_event(
            event.service_id,
            "llm05_dos",
            actor_key,
            event.timestamp,
            event.event_id,
            retention_seconds=w_sec,
        )
        recs = self.state.query_window(event.service_id, "llm05_dos", actor_key, event.timestamp, w_sec)
        cnt = len(recs)
        if cnt >= need:
            return _MatchDecision(
                rule_id="LLM-05",
                severity="P2",
                severity_before="P3",
                threshold_crossed=True,
                escalated=True,
                reason_code="REPEATED_LLM_DOS",
                group_key=actor_key,
                summary=f"[{event.service_id}] LLM 리소스 과다 사용(DoS) 집중 발생 (10분 {cnt}회 · P3→P2 승격)",
                evidence_event_ids=[r.event_id for r in recs],
                policy_action="Audit",
                window_counts={"attempts_10m": cnt},
            )
        return _MatchDecision(
            rule_id="LLM-05",
            severity="P3",
            severity_before=None,
            threshold_crossed=True,
            escalated=False,
            reason_code="LLM_DOS_DETECTED",
            group_key=actor_key,
            summary=f"[{event.service_id}] LLM 리소스 과다 사용(DoS) 감지 (10분 {cnt}회)",
            evidence_event_ids=[event.event_id],
            policy_action="Audit",
            window_counts={"attempts_10m": cnt},
        )

    # ── 도메인 4: RPT (RPT-01, RPT-02) ────────────────────────────────────

    def _eval_report_rule(self, event: SecurityEventIn) -> _MatchDecision | None:
        err_code = (event.error.code if event.error else None) or ""
        actor_key = _actor_or_ip_key(event)

        if event.event_name == "report.rejected" and err_code not in {"SELF_APPROVAL", "UNAPPROVED_DELIVERY", "REAUTH_REQUIRED"}:
            return None

        rule_rpt01 = get_default_rule("RPT-01")
        tamper_codes = set(rule_rpt01["threshold"]["tamper_error_codes"])
        if err_code in tamper_codes:
            return _MatchDecision(
                rule_id="RPT-01",
                severity="P1",
                severity_before=None,
                threshold_crossed=True,
                escalated=False,
                reason_code=err_code,
                group_key=actor_key,
                summary=f"[{event.service_id}] 승인본 해시/수신자 위변조 전달 시도 차단 ({err_code} · P1)",
                evidence_event_ids=[event.event_id],
                policy_action="Block",
            )

        rule_rpt02 = get_default_rule("RPT-02")
        esc = rule_rpt02["escalation"]
        w_sec = int(esc["repeat_window_seconds"])  # 3600s
        need = int(esc["repeat_count"])  # 3
        self.state.record_window_event(
            event.service_id,
            "rpt02_bypass",
            actor_key,
            event.timestamp,
            event.event_id,
            retention_seconds=w_sec,
        )
        recs = self.state.query_window(event.service_id, "rpt02_bypass", actor_key, event.timestamp, w_sec)
        cnt = len(recs)
        if cnt >= need:
            return _MatchDecision(
                rule_id="RPT-02",
                severity="P1",
                severity_before="P2",
                threshold_crossed=True,
                escalated=True,
                reason_code="REPEATED_REPORT_POLICY_BYPASS",
                group_key=actor_key,
                summary=f"[{event.service_id}] 미승인 보고서 전달·자기 승인 반복 우회 시도 (1시간 {cnt}회 · P2→P1 승격)",
                evidence_event_ids=[r.event_id for r in recs],
                policy_action="Block",
                window_counts={"attempts_1h": cnt},
            )
        return _MatchDecision(
            rule_id="RPT-02",
            severity="P2",
            severity_before=None,
            threshold_crossed=True,
            escalated=False,
            reason_code=err_code or "UNAPPROVED_REPORT_ACTION",
            group_key=actor_key,
            summary=f"[{event.service_id}] 미승인 보고서 전달·자기 승인 시도 차단 ({err_code or 'POLICY_VIOLATION'})",
            evidence_event_ids=[r.event_id for r in recs],
            policy_action="Block",
            window_counts={"attempts_1h": cnt},
        )

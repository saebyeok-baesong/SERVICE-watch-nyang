"""단건 실시간 룰 평가를 위한 슬라이딩 윈도우 · 사건 상태 저장소.

기본 구현은 스레드 안전한 `InMemoryRuleStateStore`이며,
`RuleStateStore` 프로토콜로 분리해 추후 Redis / PostgreSQL 구현으로 교체할 수 있습니다.
모든 윈도우 계산은 서버 현재 시각이 아닌 이벤트의 `occurred_at`(Event-time) 기준으로 수행합니다.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Protocol

from app.features.watch.schemas import SecurityIncidentView, Severity

KST = timezone(timedelta(hours=9))
SEVERITY_RANK: dict[Severity, int] = {"P4": 1, "P3": 2, "P2": 3, "P1": 4}


@dataclass(frozen=True)
class WindowRecord:
    occurred_at: datetime
    event_id: str
    meta: dict[str, str] = field(default_factory=dict)


@dataclass
class OpenIncident:
    incident_id: str
    service_id: str
    rule_id: str
    rule_name: str
    domain: str
    group_key: str
    severity: Severity
    opened_at: datetime
    last_event_at: datetime
    event_count: int = 1
    alert_count: int = 0
    last_alerted_severity: Severity | None = None
    evidence_event_ids: list[str] = field(default_factory=list)

    def to_view(self) -> SecurityIncidentView:
        return SecurityIncidentView(
            incident_id=self.incident_id,
            service_id=self.service_id,
            rule_id=self.rule_id,
            rule_name=self.rule_name,
            domain=self.domain,
            group_key=self.group_key,
            severity=self.severity,
            opened_at=self.opened_at,
            last_event_at=self.last_event_at,
            event_count=self.event_count,
            alert_count=self.alert_count,
            last_alerted_severity=self.last_alerted_severity,
            evidence_event_ids=list(self.evidence_event_ids),
        )


@dataclass(frozen=True)
class IncidentTransition:
    incident_id: str
    created: bool
    escalated: bool
    should_notify: bool
    alert_type: str | None
    suppressed_reason: str | None
    evidence_event_ids: list[str]


class RuleStateStore(Protocol):
    def mark_seen_if_new(self, event_id: str) -> bool:
        """event_id가 처음 들어왔으면 기록 후 True, 중복이면 False를 반환합니다."""
        ...

    def record_window_event(
        self,
        service_id: str,
        bucket: str,
        group_key: str,
        occurred_at: datetime,
        event_id: str,
        *,
        retention_seconds: int = 43200,
        meta: dict[str, str] | None = None,
    ) -> None: ...

    def query_window(
        self,
        service_id: str,
        bucket: str,
        group_key: str,
        until: datetime,
        window_seconds: int,
    ) -> list[WindowRecord]: ...

    def upsert_incident(
        self,
        *,
        service_id: str,
        rule_id: str,
        rule_name: str,
        domain: str,
        group_key: str,
        severity: Severity,
        occurred_at: datetime,
        evidence_event_ids: list[str],
    ) -> IncidentTransition: ...

    def list_incidents(self, service_id: str | None = None) -> list[SecurityIncidentView]: ...

    def reset(self) -> None: ...


class InMemoryRuleStateStore:
    """로컬/단위 테스트/단일 인스턴스용 Event-time 슬라이딩 윈도우 & 사건 상태 저장소."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._seen_event_ids: set[str] = set()
        self._windows: dict[tuple[str, str, str], list[WindowRecord]] = defaultdict(list)
        self._incidents: dict[tuple[str, str, str], OpenIncident] = {}
        self._daily_seq: dict[str, int] = defaultdict(int)

    def mark_seen_if_new(self, event_id: str) -> bool:
        with self._lock:
            if event_id in self._seen_event_ids:
                return False
            self._seen_event_ids.add(event_id)
            return True

    def record_window_event(
        self,
        service_id: str,
        bucket: str,
        group_key: str,
        occurred_at: datetime,
        event_id: str,
        *,
        retention_seconds: int = 43200,
        meta: dict[str, str] | None = None,
    ) -> None:
        key = (service_id, bucket, group_key)
        rec = WindowRecord(occurred_at=occurred_at, event_id=event_id, meta=dict(meta or {}))
        with self._lock:
            items = self._windows[key]
            items.append(rec)
            # 이벤트 시각 순서 유지 및 보존 기간 초과 항목 정리
            items.sort(key=lambda r: r.occurred_at)
            cutoff = items[-1].occurred_at - timedelta(seconds=retention_seconds)
            if items[0].occurred_at < cutoff:
                self._windows[key] = [r for r in items if r.occurred_at >= cutoff]

    def query_window(
        self,
        service_id: str,
        bucket: str,
        group_key: str,
        until: datetime,
        window_seconds: int,
    ) -> list[WindowRecord]:
        key = (service_id, bucket, group_key)
        start = until - timedelta(seconds=window_seconds)
        with self._lock:
            items = self._windows.get(key, [])
            return [r for r in items if start <= r.occurred_at <= until]

    def upsert_incident(
        self,
        *,
        service_id: str,
        rule_id: str,
        rule_name: str,
        domain: str,
        group_key: str,
        severity: Severity,
        occurred_at: datetime,
        evidence_event_ids: list[str],
    ) -> IncidentTransition:
        key = (service_id, rule_id, group_key)
        with self._lock:
            existing = self._incidents.get(key)
            if existing is None:
                day_kst = occurred_at.astimezone(KST).strftime("%Y%m%d")
                self._daily_seq[day_kst] += 1
                incident_id = f"INC-{day_kst}-{self._daily_seq[day_kst]:02d}"
                deduped_evidence = list(dict.fromkeys(evidence_event_ids))
                inc = OpenIncident(
                    incident_id=incident_id,
                    service_id=service_id,
                    rule_id=rule_id,
                    rule_name=rule_name,
                    domain=domain,
                    group_key=group_key,
                    severity=severity,
                    opened_at=occurred_at,
                    last_event_at=occurred_at,
                    event_count=max(1, len(deduped_evidence)),
                    alert_count=1,
                    last_alerted_severity=severity,
                    evidence_event_ids=deduped_evidence,
                )
                self._incidents[key] = inc
                return IncidentTransition(
                    incident_id=incident_id,
                    created=True,
                    escalated=False,
                    should_notify=True,
                    alert_type="incident.opened",
                    suppressed_reason=None,
                    evidence_event_ids=list(inc.evidence_event_ids),
                )

            # 기존 사건에 근거 누적
            seen = set(existing.evidence_event_ids)
            for eid in evidence_event_ids:
                if eid not in seen:
                    existing.evidence_event_ids.append(eid)
                    seen.add(eid)
            existing.event_count += 1
            existing.last_event_at = max(existing.last_event_at, occurred_at)

            # 기존보다 더 높은 등급(예: P2 -> P1)으로 승격되면 재알림 허용
            if SEVERITY_RANK[severity] > SEVERITY_RANK[existing.severity]:
                existing.severity = severity
                existing.last_alerted_severity = severity
                existing.alert_count += 1
                return IncidentTransition(
                    incident_id=existing.incident_id,
                    created=False,
                    escalated=True,
                    should_notify=True,
                    alert_type="incident.escalated",
                    suppressed_reason=None,
                    evidence_event_ids=list(existing.evidence_event_ids),
                )

            return IncidentTransition(
                incident_id=existing.incident_id,
                created=False,
                escalated=False,
                should_notify=False,
                alert_type=None,
                suppressed_reason="INCIDENT_ALREADY_OPEN",
                evidence_event_ids=list(existing.evidence_event_ids),
            )

    def list_incidents(self, service_id: str | None = None) -> list[SecurityIncidentView]:
        with self._lock:
            items = list(self._incidents.values())
        if service_id is not None:
            items = [i for i in items if i.service_id == service_id]
        items.sort(key=lambda i: i.opened_at, reverse=True)
        return [i.to_view() for i in items]

    def reset(self) -> None:
        with self._lock:
            self._seen_event_ids.clear()
            self._windows.clear()
            self._incidents.clear()
            self._daily_seq.clear()

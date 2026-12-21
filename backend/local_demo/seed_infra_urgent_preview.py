"""Seed one recovered infrastructure incident and its first local report draft."""

import json
from datetime import datetime, timedelta

from sqlalchemy import create_engine, text

from app.features.watch_demo.home import KST, local_service_db_url
from local_demo.manage import demo_id
from local_demo.seed_report_document_preview import seed_documents

INCIDENT_NO = "INC-20261221-903"
REPORT_NO = f"RPT-I-{INCIDENT_NO}"
REPORT_ID = demo_id(f"infra-urgent-preview:{REPORT_NO}")
SOURCE = f"infra-urgent-preview:{INCIDENT_NO}"
SERVICE = "maemusae-api"
TITLE = "[샘플] 긴급 최종보 · 배포 직후 약관 조회 API 오류 급증"
START = datetime(2026, 12, 21, 10, tzinfo=KST)
DETECTED = START + timedelta(minutes=6, seconds=10)
RECOVERED = START + timedelta(minutes=13, seconds=10)
HTTP = {"http_method": "GET", "http_route": "/api/terms"}


def event(key, seconds, name, link, summary, *, success=True, **attributes):
    return {
        "key": key, "id": demo_id(f"{SOURCE}:{key}"), "at": START + timedelta(seconds=seconds),
        "name": name, "link": link, "summary": summary,
        "level": "INFO" if success else "ERROR", "outcome": "success" if success else "failure",
        "attributes": json.dumps(attributes),
    }


def window(key, version, start, end, errors, total, *, link="evidence"):
    return event(
        key, end, "infra.http.version_window", link,
        f"{version} · 약관 조회 5xx {errors}/{total}건 ({errors / total:.1%})",
        **HTTP, service_version=version, request_count=total, http_5xx_count=errors,
        period_start=(START + timedelta(seconds=start)).isoformat(),
        period_end=(START + timedelta(seconds=end)).isoformat(),
    )


def sample_events():
    yield event("deploy", 0, "infra.deploy.completed", "context",
                "신규 v2 배포 완료", previous_version="v1", service_version="v2")
    for version, statuses in (
        ("v1", (200, 200, 502, 200, 200, 200, 200, 200)),
        ("v2", (500, 500, 200, 500, 500, 200, 500, 500)),
    ):
        for index, status in enumerate(statuses, 1):
            error = {500: "ConfigurationError", 502: "UpstreamError"}.get(status)
            summary = f"{version} · 약관 조회 HTTP {status}"
            if error:
                summary += f" · {error}"
            yield event(
                f"{version}-request-{index}", 40 + index * 35 + (version == "v2"),
                "infra.http.request_sample", "evidence", summary, success=status < 500,
                **HTTP, service_version=version, http_status_code=status, error_type=error,
            )
    yield window("previous-window", "v1", 60, 360, 1, 200)
    yield window("new-window", "v2", 60, 360, 94, 200)
    yield event("alert", 370, "infra.alert_firing", "detection", "약관 조회 5xx 급증 탐지",
                success=False)
    yield event("discord", 371, "infra.notification.recorded", "context",
                "디스코드 장애 알림 기록", channel="discord", synthetic=True)
    yield event("system", 372, "infra.notification.recorded", "context",
                "시스템 장애 알림 기록", channel="system", synthetic=True)
    yield event("rollback", 480, "infra.rollback_completed", "action",
                "인프라 담당자 확인 후 v2에서 v1으로 롤백 완료",
                previous_version="v2", service_version="v1")
    yield window("recovery-window", "v1", 480, 780, 0, 200, link="recovery")
    yield event("recovered", 790, "infra.recovery_confirmed", "recovery",
                "롤백 후 약관 조회 정상 응답과 5xx 복귀 확인",
                service_version="v1", confirmed_by="인프라 담당자 (샘플)")


def seed_incident(source):
    incident = {"incident": INCIDENT_NO, "service": SERVICE, "at": START,
                "detected": DETECTED, "recovered": RECOVERED}
    source.execute(text("""
        INSERT INTO wn_log_demo.incident
            (incident_id, domain, title, service, environment, severity, status, occurred_at,
             detected_at, resolved_at, updated_at, impact_summary)
        VALUES (:incident, 'infrastructure', '배포 직후 약관 조회 API 오류 급증', :service,
                'demo', 'P2', 'resolved', :at, :detected, :recovered, :recovered,
                '신규 버전에서 일부 약관 조회 요청 실패. 고유 영향 사용자 수 미확인')
        ON CONFLICT (incident_id) DO NOTHING
    """), incident)
    matches = source.scalar(text("""
        SELECT EXISTS (
            SELECT 1 FROM wn_log_demo.incident
            WHERE incident_id=:incident AND service=:service AND domain='infrastructure'
              AND environment='demo' AND occurred_at=:at AND detected_at=:detected
        )
    """), incident)
    if not matches:
        raise RuntimeError(f"{INCIDENT_NO} 번호를 사용하는 다른 사건이 있습니다.")

    rows = [
        {**row, "incident": INCIDENT_NO, "service": SERVICE, "source": SOURCE}
        for row in sample_events()
    ]
    source.execute(text("""
        INSERT INTO wn_log_demo.event
            (event_id, timestamp, observed_at, schema_version, service, environment, source,
             category, event_name, level, outcome, summary, attributes)
        VALUES (:id, :at, :at, '1.0', :service, 'demo', :source,
                'infrastructure', :name, :level, :outcome, :summary, CAST(:attributes AS jsonb))
        ON CONFLICT (event_id) DO NOTHING
    """), rows)
    source.execute(text("""
        INSERT INTO wn_log_demo.incident_event (incident_id, event_id, link_type)
        SELECT :incident, event_id, :link FROM wn_log_demo.event
        WHERE event_id=:id AND source=:source AND environment='demo'
        ON CONFLICT (incident_id, event_id) DO NOTHING
    """), rows)


def build_document(source):
    evidence_keys = ("previous-window", "new-window", "v2-request-1", "discord", "system",
                     "rollback", "recovery-window", "recovered")
    ids = {demo_id(f"{SOURCE}:{key}"): key for key in evidence_keys}
    incident = source.execute(text("""
        SELECT incident_id, status, resolved_at FROM wn_log_demo.incident
        WHERE incident_id=:incident AND environment='demo' AND domain='infrastructure'
    """), {"incident": INCIDENT_NO}).mappings().one_or_none()
    if not incident or incident["status"] not in {"resolved", "closed"} or not incident["resolved_at"]:
        return None
    events = {
        ids[row["event_id"]]: row
        for row in source.execute(text("""
            SELECT e.event_id, e.timestamp, e.event_name, e.summary, e.outcome,
                   link.link_type
            FROM wn_log_demo.event e
            JOIN wn_log_demo.incident_event link ON link.event_id=e.event_id
            WHERE link.incident_id=:incident AND e.source=:source AND e.environment='demo'
              AND e.event_id=ANY(CAST(:ids AS uuid[]))
        """), {"incident": INCIDENT_NO, "source": SOURCE, "ids": list(ids)}).mappings()
    }
    confirmed = events.get("recovered")
    rollback = events.get("rollback")
    recovery = events.get("recovery-window")
    if not (
        confirmed and confirmed["event_name"] == "infra.recovery_confirmed"
        and confirmed["link_type"] == "recovery" and confirmed["outcome"] == "success"
        and rollback and rollback["event_name"] == "infra.rollback_completed"
        and rollback["link_type"] == "action" and rollback["outcome"] == "success"
        and recovery and recovery["link_type"] == "recovery"
        and rollback["timestamp"] < recovery["timestamp"] <= confirmed["timestamp"]
        and confirmed["timestamp"] == incident["resolved_at"]
    ):
        return None
    if set(events) != set(evidence_keys):
        raise RuntimeError("긴급 최종보에 인용할 가상 근거가 모두 저장되어야 합니다.")

    refs = [("incident", INCIDENT_NO, "P2 · 약관 조회 API 오류 급증, 복구 확인")]
    refs.extend(("event", events[key]["event_id"], events[key]["summary"]) for key in evidence_keys)
    return {
        "number": REPORT_NO, "kind": "incident", "day": None, "incident": INCIDENT_NO,
        "stage": "final", "title": TITLE, "source_type": "system",
        "generated": datetime.now(KST),
        "body": (
            "## 장애 요약\n"
            f"{INCIDENT_NO} · 배포 직후 약관 조회 API의 오류 급증을 탐지했습니다. [근거-1]\n\n"
            "## 버전별 오류와 영향\n"
            "같은 API의 10:01~10:06(KST) 집계에서 오류율을 비교했습니다.\n"
            f"이전 버전 {events['previous-window']['summary']} [근거-2]\n"
            f"신규 버전 {events['new-window']['summary']} [근거-3]\n"
            "신규 버전 오류 샘플에 설정 관련 예외가 있습니다. 배포 변경은 원인 후보이며 "
            "고유 영향 사용자 수는 확인되지 않았습니다. [근거-1] [근거-4]\n\n"
            "## 조치 및 복구 확인\n"
            f"{rollback['summary']}했습니다. [근거-7]\n"
            f"복구 구간 집계는 {recovery['summary']}였습니다. [근거-8]\n"
            f"{confirmed['timestamp'].astimezone(KST):%H:%M:%S} KST에 복구를 확인했습니다. [근거-9]"
        ),
        "appendix": (
            "## 장애 대응 기록\n"
            "디스코드와 시스템 알림은 로컬 샘플 기록입니다. [근거-5] [근거-6]\n"
            "요청별 로그는 예시이며, 전체 요청 수와 5xx 비율은 버전별 집계에서 가져왔습니다. "
            "[근거-2] [근거-3] [근거-8]"
        ),
        "refs": refs,
    }


def main():
    url = local_service_db_url()
    reports = create_engine(url, connect_args={"connect_timeout": 3})
    source = create_engine(url.set(database="watchnyang_source_local"), connect_args={"connect_timeout": 3})
    try:
        with source.begin() as db:
            seed_incident(db)
        with source.connect() as db:
            document = build_document(db)
        if document is None:
            raise SystemExit("복구 확인 근거가 없어 긴급 최종보 초안을 저장하지 않았습니다.")
        with reports.begin() as db:
            added = seed_documents(db, (document,), report_ids={REPORT_NO: REPORT_ID})
        print(f"{INCIDENT_NO} · {REPORT_NO}-000 · 새 초안 {added}건")
    finally:
        source.dispose()
        reports.dispose()


if __name__ == "__main__":
    main()

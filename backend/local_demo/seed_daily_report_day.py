"""Seed a test day's local logs without creating report or lookup rows."""

import argparse
import json
from datetime import date, datetime, time, timedelta

from sqlalchemy import create_engine, text

from app.features.watch_demo.home import KST, local_service_db_url
from local_demo.manage import INCIDENT_INSERT, demo_id


def sample_events(day):
    start = datetime.combine(day, time.min, KST)
    security = f"SEC-{day:%Y%m%d}-904"
    infrastructure = f"INC-{day:%Y%m%d}-904"
    detected = start + timedelta(hours=10)
    specs = [
        (0, "infrastructure", "infra.alert_firing", "ERROR", "failure", "가상 약관 조회 오류 탐지", {}, infrastructure, "detection"),
        (3, "infrastructure", "infra.rollback_completed", "INFO", "success", "이전 이미지로 롤백", {}, infrastructure, "action"),
        (8, "infrastructure", "infra.recovery_confirmed", "INFO", "success", "정상 응답으로 복구 확인", {}, infrastructure, "recovery"),
        (0, "security", "security.repeated_login_failures", "WARN", "success", "가상 로그인 실패 반복 탐지", {}, security, "detection"),
        (2, "security", "security.rate_limit_applied", "INFO", "success", "반복 요청에 제한 적용", {}, security, "action"),
        (0, "application", "auth.login_failed", "WARN", "failure", "가상 로그인 실패", {}, security, "evidence"),
        (1, "application", "auth.login_failed", "WARN", "failure", "가상 로그인 재시도 실패", {}, security, "evidence"),
        (2, "application", "http.request_completed", "ERROR", "failure", "약관 조회 HTTP 503", {"http_status_code": 503}, infrastructure, "evidence"),
        (8, "application", "http.request_completed", "INFO", "success", "약관 조회 HTTP 200", {"http_status_code": 200}, None, None),
        (9, "application", "http.request_completed", "INFO", "success", "약관 조회 HTTP 200", {"http_status_code": 200}, None, None),
        (10, "application", "http.request_completed", "INFO", "success", "약관 조회 HTTP 200", {"http_status_code": 200}, None, None),
        (11, "audit", "audit.fixture_inspected", "INFO", "success", "로컬 운영 점검 기록", {}, None, None),
    ]
    return [
        {"id": demo_id(f"daily-fixture:{day}:{index}"), "at": detected + timedelta(minutes=minute),
         "category": category, "name": name, "level": level, "outcome": outcome, "summary": summary,
         "attributes": json.dumps(attributes), "incident": incident, "link": link}
        for index, (minute, category, name, level, outcome, summary, attributes, incident, link) in enumerate(specs)
    ]


def seed_day(db, day):
    detected = datetime.combine(day, time(10), KST)
    recovery = detected + timedelta(minutes=8)
    incidents = [
        (f"SEC-{day:%Y%m%d}-904", "security", "가상 로그인 실패 반복", "investigating", None, "인증 실패 범위 확인 중"),
        (f"INC-{day:%Y%m%d}-904", "infrastructure", "가상 약관 조회 API 오류", "resolved", recovery, "일부 요청 응답 오류"),
    ]
    db.execute(INCIDENT_INSERT, [
        {"id": key, "domain": domain, "title": title, "severity": "P3",
         "status": status, "occurred": detected, "detected": detected,
         "resolved": resolved, "updated": resolved or detected, "impact": impact}
        for key, domain, title, status, resolved, impact in incidents
    ])
    events = sample_events(day)
    db.execute(text("""
        INSERT INTO wn_log_demo.event (event_id, timestamp, observed_at, schema_version, service, environment,
            source, category, event_name, level, outcome, summary, attributes)
        VALUES (:id, :at, :at, '1.0', 'maemusae-api', 'demo', 'daily-report-fixture',
                :category, :name, :level, :outcome, :summary, CAST(:attributes AS jsonb))
        ON CONFLICT (event_id) DO NOTHING
    """), events)
    db.execute(text("""
        INSERT INTO wn_log_demo.incident_event (incident_id, event_id, link_type)
        VALUES (:incident, :id, :link)
        ON CONFLICT (incident_id, event_id) DO NOTHING
    """), [row for row in events if row["incident"] is not None])


def main():
    parser = argparse.ArgumentParser(description="Seed synthetic inputs for a local daily report")
    parser.add_argument("--day", type=date.fromisoformat, default=datetime.now(KST).date() - timedelta(days=1))
    args = parser.parse_args()
    url = local_service_db_url().set(database="watchnyang_source_local")
    engine = create_engine(url, connect_args={"connect_timeout": 3})
    try:
        with engine.begin() as db:
            seed_day(db, args.day)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()

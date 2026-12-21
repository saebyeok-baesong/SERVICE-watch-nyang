"""Local synthetic log storage only; never connect to a remote or non-local DB."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import UUID

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.core.config import settings


def demo_id(value: str):
    # Only for repeatable fake fixtures; real IDs must use uuid4().
    digest = hashlib.sha256(("watchnyang-local-demo:" + value).encode()).digest()
    return UUID(bytes=digest[:16], version=4)


def main():
    parser = argparse.ArgumentParser(
        description="Create local demo log schema and optionally insert synthetic examples"
    )
    parser.add_argument("--seed", action="store_true")
    args = parser.parse_args()
    url = make_url(settings.database_url)
    if (
        settings.app_env != "local"
        or url.host not in ("localhost", "127.0.0.1", "::1")
        or url.port != 55432
        or url.database != "watchnyang_service"
    ):
        raise SystemExit(
            "Refusing: expected APP_ENV=local and local watchnyang_service DB at port 55432"
        )
    # A separate local DB represents the future infra/security data source.
    source_name = "watchnyang_source_local"
    admin = create_engine(
        url.set(database="postgres"),
        isolation_level="AUTOCOMMIT",
        connect_args={"connect_timeout": 3},
    )
    with admin.connect() as conn:
        exists = conn.scalar(
            text("SELECT EXISTS (SELECT 1 FROM pg_database WHERE datname=:name)"),
            {"name": source_name},
        )
        if not exists:
            conn.exec_driver_sql('CREATE DATABASE "watchnyang_source_local"')
            print("Created isolated local source database")
    admin.dispose()
    engine = create_engine(
        url.set(database=source_name), connect_args={"connect_timeout": 3}
    )
    with engine.begin() as db:
        if db.scalar(text("SELECT current_database()")) != source_name:
            raise SystemExit("Unexpected source database")
        installed = db.scalar(
            text(
                "SELECT EXISTS (SELECT 1 FROM information_schema.schemata WHERE schema_name = 'wn_log_demo')"
            )
        )
        if not installed:
            # Never install into a pre-existing, unrelated database.
            existing = db.scalar(
                text(
                    "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind IN ('r','v','m','p')"
                )
            )
            if existing:
                raise SystemExit(
                    "Refusing: source database contains unrelated public objects"
                )
            db.exec_driver_sql(
                Path(__file__).with_name("log_schema.sql").read_text(encoding="utf-8")
            )
        version = db.scalar(text("SELECT max(version) FROM wn_log_demo.schema_version"))
        if version == 1:
            db.exec_driver_sql(Path(__file__).with_name("collection_run.sql").read_text(encoding="utf-8"))
            print("Applied local demo schema v2")
        elif version != 2:
            raise SystemExit(f"Unexpected demo schema version: {version}")
        else:
            print("Local demo schema v2 already exists")
        if args.seed:
            seed(db)
    engine.dispose()


INCIDENT_INSERT = text("""INSERT INTO wn_log_demo.incident
      (incident_id,domain,title,service,environment,severity,status,occurred_at,detected_at,resolved_at,updated_at,impact_summary)
      VALUES (:id,:domain,:title,'maemusae-api','demo',:severity,:status,:occurred,:detected,:resolved,:updated,:impact)
      ON CONFLICT (incident_id) DO NOTHING""")


def seed_carryover_incident(db):
    """Insert the already-open case used to compare the two home incident groups."""
    detected = datetime(2026, 12, 10, 17, 10, 3, tzinfo=UTC)
    db.execute(
        INCIDENT_INSERT,
        {
            "id": "SEC-20261211-001",
            "domain": "security",
            "title": "로그인 시도 급증",
            "severity": "P3",
            "status": "mitigating",
            "occurred": detected - timedelta(minutes=4),
            "detected": detected,
            "resolved": None,
            "updated": detected,
            "impact": "이전 날짜부터 이어지는 로컬 가상 사건",
        },
    )


def seed(db):
    t = datetime(2026, 12, 17, 1, tzinfo=UTC)
    rows = [
        {
            "id": "SEC-20261217-001",
            "domain": "security",
            "title": "로그인 실패 반복",
            "severity": "P3",
            "status": "investigating",
            "occurred": t,
            "detected": t + timedelta(minutes=5),
            "resolved": None,
            "updated": t + timedelta(minutes=6),
            "impact": "영향 조사 중",
        },
        {
            "id": "INC-20261217-001",
            "domain": "infrastructure",
            "title": "API 오류 증가",
            "severity": "high",
            "status": "resolved",
            "occurred": t + timedelta(minutes=20),
            "detected": t + timedelta(minutes=21),
            "resolved": t + timedelta(minutes=32),
            "updated": t + timedelta(minutes=32),
            "impact": "일부 API 요청 실패",
        },
    ]
    db.execute(INCIDENT_INSERT, rows)
    seed_carryover_incident(db)
    event_insert = text("""INSERT INTO wn_log_demo.event
       (event_id,timestamp,observed_at,schema_version,service,environment,source,category,event_name,level,outcome,outcome_subject,request_id,actor_ref,ip_ref,resource_ref,rule_id,reason_code,summary,attributes)
       VALUES (:id,:time,:time,'demo-v1','maemusae-api','demo',:source,:category,:name,:level,:outcome,:subject,:request,:actor,:ip,:resource,:rule,:reason,:summary,CAST(:attrs AS jsonb))
       ON CONFLICT(event_id) DO NOTHING""")
    link = text(
        "INSERT INTO wn_log_demo.incident_event(incident_id,event_id,link_type) VALUES (:incident,:event,:kind) ON CONFLICT DO NOTHING"
    )

    def add_event(
        key,
        minute,
        category,
        name,
        level,
        outcome,
        source,
        subject,
        *,
        request=None,
        actor=None,
        ip=None,
        resource=None,
        rule=None,
        reason=None,
        summary=None,
        attrs=None,
        incident=None,
        kind="evidence",
    ):
        eid = demo_id(key)
        db.execute(
            event_insert,
            {
                "id": eid,
                "time": t + timedelta(seconds=minute),
                "source": source,
                "category": category,
                "name": name,
                "level": level,
                "outcome": outcome,
                "subject": subject,
                "request": request,
                "actor": actor,
                "ip": ip,
                "resource": resource,
                "rule": rule,
                "reason": reason,
                "summary": summary,
                "attrs": json.dumps(attrs or {}, ensure_ascii=False),
            },
        )
        if incident:
            db.execute(link, {"incident": incident, "event": eid, "kind": kind})
        return eid

    sec = "SEC-20261217-001"
    infra = "INC-20261217-001"
    for i in range(20):
        add_event(
            f"login-fail-{i}",
            i * 10,
            "application",
            "auth.login_failed",
            "WARN",
            "failure",
            "application",
            "authentication",
            request=f"demo-request-{i:02d}",
            actor="demo-user-token-01",
            ip="demo-ip-token-01",
            reason="INVALID_CREDENTIALS",
            summary="가상 로그인 실패",
            incident=sec,
        )
    add_event(
        "login-success",
        210,
        "application",
        "auth.login_succeeded",
        "INFO",
        "success",
        "application",
        "authentication",
        request="demo-request-success",
        actor="demo-user-token-02",
    )
    add_event(
        "api-error",
        1200,
        "application",
        "http.request_completed",
        "ERROR",
        "failure",
        "application",
        "request",
        request="demo-api-request-01",
        reason="HTTP_503",
        attrs={
            "http": {
                "method": "GET",
                "route": "/api/demo",
                "status_code": 503,
                "duration_ms": 1500,
            }
        },
        incident=infra,
    )
    add_event(
        "security-detection",
        300,
        "security",
        "security.repeated_login_failures",
        "WARN",
        "success",
        "security_engine",
        "detection",
        actor="demo-user-token-01",
        ip="demo-ip-token-01",
        rule="AUTH-DEMO-01",
        attrs={"observation_minutes": 5, "failure_count": 20},
        incident=sec,
        kind="detection",
    )
    add_event(
        "security-action",
        305,
        "security",
        "security.rate_limit_applied",
        "INFO",
        "success",
        "security_engine",
        "action",
        rule="AUTH-DEMO-01",
        incident=sec,
        kind="action",
    )
    add_event(
        "infra-restart",
        1200,
        "infrastructure",
        "infra.container_restarted",
        "ERROR",
        "failure",
        "container",
        "container",
        resource="demo-container-token-01",
        reason="OOMKilled",
        incident=infra,
        kind="evidence",
    )
    add_event(
        "infra-rollback",
        1620,
        "infrastructure",
        "infra.rollback_completed",
        "INFO",
        "success",
        "deployment",
        "action",
        actor="demo-operator-token-01",
        resource="demo-deployment-token-01",
        incident=infra,
        kind="action",
    )
    add_event(
        "infra-detection",
        1260,
        "infrastructure",
        "infra.alert_firing",
        "ERROR",
        "success",
        "monitoring",
        "detection",
        resource="demo-container-token-01",
        rule="DEMO-5XX",
        incident=infra,
        kind="detection",
    )
    add_event(
        "infra-recovery",
        1920,
        "infrastructure",
        "infra.recovery_confirmed",
        "INFO",
        "success",
        "monitoring",
        "recovery",
        incident=infra,
        kind="recovery",
    )
    add_event(
        "audit-review",
        2000,
        "audit",
        "report.reviewed",
        "INFO",
        "success",
        "application",
        "review",
        actor="demo-reviewer-token-01",
        resource="demo-report-token-01",
    )
    note_insert = text(
        """INSERT INTO wn_log_demo.incident_note(id,incident_id,recorded_at,note_type,author_type,certainty,body,event_id) VALUES (:id,:incident,:at,:type,:author,:certainty,:body,:event) ON CONFLICT(id) DO NOTHING"""
    )
    db.execute(
        note_insert,
        [
            {
                "id": demo_id("sec-note"),
                "incident": sec,
                "at": t + timedelta(minutes=5),
                "type": "analysis",
                "author": "ai",
                "certainty": "suspected",
                "body": "로그인 실패가 반복되어 추가 확인이 필요합니다.",
                "event": demo_id("security-detection"),
            },
            {
                "id": demo_id("infra-analysis"),
                "incident": infra,
                "at": t + timedelta(minutes=25),
                "type": "analysis",
                "author": "human",
                "certainty": "suspected",
                "body": "컨테이너 메모리 부족과 API 오류의 연관성은 추가 확인이 필요합니다.",
                "event": demo_id("infra-restart"),
            },
            {
                "id": demo_id("infra-action"),
                "incident": infra,
                "at": t + timedelta(minutes=27),
                "type": "action",
                "author": "human",
                "certainty": "confirmed",
                "body": "담당자가 승인한 롤백이 완료되었습니다.",
                "event": demo_id("infra-rollback"),
            },
            {
                "id": demo_id("infra-note"),
                "incident": infra,
                "at": t + timedelta(minutes=32),
                "type": "status",
                "author": "human",
                "certainty": "confirmed",
                "body": "API 응답 복구를 확인했습니다.",
                "event": demo_id("infra-recovery"),
            },
        ],
    )
    start = datetime(2026, 12, 16, 15, tzinfo=UTC)
    end = start + timedelta(days=1)
    coll = text(
        """INSERT INTO wn_log_demo.daily_collection(id,report_date,category,service,period_start,period_end,status,last_received_at,collected_at,provider,note) VALUES (:id,:day,:category,'maemusae-api',:start,:end,'complete',:last,:at,'synthetic','가상 데이터 기준') ON CONFLICT(id) DO NOTHING"""
    )
    metric = text(
        """INSERT INTO wn_log_demo.daily_metric(id,collection_id,metric_name,value,unit,status,method,generated_at) VALUES (:id,:collection,:name,:value,'건','available',:method,:at) ON CONFLICT(id) DO NOTHING"""
    )
    for cat in ("application", "security", "infrastructure", "audit"):
        cid = demo_id("collection-" + cat)
        last = db.scalar(
            text(
                "SELECT max(timestamp) FROM wn_log_demo.event WHERE category=:c AND timestamp >= :s AND timestamp < :e"
            ),
            {"c": cat, "s": start, "e": end},
        )
        db.execute(
            coll,
            {
                "id": cid,
                "day": date(2026, 12, 17),
                "category": cat,
                "start": start,
                "end": end,
                "last": last,
                "at": end,
            },
        )
        count = db.scalar(
            text(
                "SELECT count(*) FROM wn_log_demo.event WHERE category=:c AND timestamp >= :s AND timestamp < :e"
            ),
            {"c": cat, "s": start, "e": end},
        )
        db.execute(
            metric,
            {
                "id": demo_id("metric-" + cat),
                "collection": cid,
                "name": "event_count",
                "value": count,
                "method": "해당 영역의 가상 이벤트 행 수",
                "at": end,
            },
        )
    cid = demo_id("collection-application")
    for name, event_name in [
        ("login_failure_count", "auth.login_failed"),
        ("login_success_count", "auth.login_succeeded"),
    ]:
        count = db.scalar(
            text(
                "SELECT count(*) FROM wn_log_demo.event WHERE category='application' AND event_name=:n AND timestamp >= :s AND timestamp < :e"
            ),
            {"n": event_name, "s": start, "e": end},
        )
        db.execute(
            metric,
            {
                "id": demo_id(name),
                "collection": cid,
                "name": name,
                "value": count,
                "method": "가상 개별 로그인 이벤트 행 수",
                "at": end,
            },
        )
    request_count = db.scalar(
        text(
            "SELECT count(*) FROM wn_log_demo.event WHERE category='application' AND request_id IS NOT NULL AND timestamp >= :s AND timestamp < :e"
        ),
        {"s": start, "e": end},
    )
    error_count = db.scalar(
        text(
            "SELECT count(*) FROM wn_log_demo.event WHERE category='application' AND attributes->'http'->>'status_code' LIKE '5%' AND timestamp >= :s AND timestamp < :e"
        ),
        {"s": start, "e": end},
    )
    for name, value in (
        ("request_count", request_count),
        ("http_5xx_count", error_count),
    ):
        db.execute(
            metric,
            {
                "id": demo_id(name),
                "collection": cid,
                "name": name,
                "value": value,
                "method": "요청 ID가 있는 가상 로그 기준",
                "at": end,
            },
        )
    if request_count:
        db.execute(
            text(
                """INSERT INTO wn_log_demo.daily_metric(id,collection_id,metric_name,value,unit,status,numerator,denominator,method,generated_at) VALUES (:id,:collection,'http_5xx_rate',100.0 * :errors / :requests,'%', 'available',:errors,:requests,'5xx 가상 요청 수 / 전체 가상 요청 수 × 100',:at) ON CONFLICT(id) DO NOTHING"""
            ),
            {
                "id": demo_id("http_5xx_rate"),
                "collection": cid,
                "errors": error_count,
                "requests": request_count,
                "at": end,
            },
        )
    for domain, cat in (("security", "security"), ("infrastructure", "infrastructure")):
        for name, status_filter in (
            ("incident_detected_count", None),
            ("incident_resolved_count", "resolved"),
            ("incident_investigating_count", "investigating"),
        ):
            count = db.scalar(
                text(
                    "SELECT count(*) FROM wn_log_demo.incident WHERE domain=:domain AND detected_at>=:s AND detected_at<:e AND (CAST(:status AS text) IS NULL OR status=:status)"
                ),
                {"domain": domain, "s": start, "e": end, "status": status_filter},
            )
            db.execute(
                metric,
                {
                    "id": demo_id(cat + name),
                    "collection": demo_id("collection-" + cat),
                    "name": name,
                    "value": count,
                    "method": "당일 탐지된 가상 사건 및 현재 상태 기준",
                    "at": end,
                },
            )
    print("Synthetic seed applied (existing fixture IDs retained).")


if __name__ == "__main__":
    main()

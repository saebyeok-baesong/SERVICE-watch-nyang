"""Create non-destructive synthetic report examples in the local service DB only."""

from datetime import date

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.core.config import settings
from local_demo.manage import demo_id

DAY = date(2026, 12, 17)


def source_data(conn):
    incidents = {
        row["incident_id"]: dict(row)
        for row in conn.execute(
            text("""
            SELECT incident_id, title, domain, status, severity, impact_summary
            FROM wn_log_demo.incident
            WHERE environment='demo' AND incident_id IN ('SEC-20261217-001','INC-20261217-001')
        """)
        ).mappings()
    }
    metrics = {
        row["metric_name"]: dict(row)
        for row in conn.execute(
            text("""
            SELECT m.id, m.metric_name, m.value, m.unit, m.status
            FROM wn_log_demo.daily_metric m
            JOIN wn_log_demo.daily_collection c ON c.id=m.collection_id
            WHERE c.provider='synthetic' AND c.category='application'
              AND c.report_date=:day AND m.metric_name IN
              ('request_count','http_5xx_count','http_5xx_rate','login_failure_count')
        """),
            {"day": DAY},
        ).mappings()
    }
    required = {
        "request_count",
        "http_5xx_count",
        "http_5xx_rate",
        "login_failure_count",
    }
    if (
        set(incidents) != {"SEC-20261217-001", "INC-20261217-001"}
        or set(metrics) != required
    ):
        raise RuntimeError(
            "필요한 가상 사건이나 일일 집계가 없어 보고서를 만들지 않았습니다."
        )
    if any(
        row["status"] != "available" or row["value"] is None for row in metrics.values()
    ):
        raise RuntimeError(
            "가상 집계 중 확인할 수 없는 값이 있어 보고서를 만들지 않았습니다."
        )
    events = {
        row["event_name"]: str(row["event_id"])
        for row in conn.execute(
            text("""
            SELECT event_id, event_name FROM wn_log_demo.event
            WHERE environment='demo' AND event_name IN
              ('security.repeated_login_failures', 'security.rate_limit_applied',
               'infra.alert_firing', 'infra.rollback_completed', 'infra.recovery_confirmed', 'infra.container_restarted')
        """)
        ).mappings()
    }
    if len(events) != 6:
        raise RuntimeError("필요한 가상 이벤트를 찾지 못해 보고서를 만들지 않았습니다.")
    if (
        incidents["SEC-20261217-001"]["status"] != "investigating"
        or incidents["INC-20261217-001"]["status"] != "resolved"
    ):
        raise RuntimeError(
            "가상 사건 상태가 예시 보고서와 달라 자동 생성을 중단했습니다."
        )
    return incidents, metrics, events


def seed_reports(db, source):
    """Insert missing fixtures only; never overwrite an existing document."""
    incidents, metrics, events = source_data(source)
    sec, infra = incidents["SEC-20261217-001"], incidents["INC-20261217-001"]
    requests = int(metrics["request_count"]["value"])
    errors = int(metrics["http_5xx_count"]["value"])
    error_rate = float(metrics["http_5xx_rate"]["value"])
    failures = int(metrics["login_failure_count"]["value"])
    specs = [
        {
            "no": "RPT-D-20261217",
            "kind": "daily",
            "date": DAY,
            "incident": None,
            "title": "[가상] 2026-12-17 일일 종합 보고서",
            "status": "draft",
            "stage": None,
            "body": (
                "# 일일 종합 보고서\n\n## 요약\n"
                f"보안 사건 {sec['incident_id']}은 조사 중이며, 인프라 장애 {infra['incident_id']}은 복구 완료 상태입니다. [근거-1] [근거-2]\n\n"
                "## 운영 지표\n"
                f"가상 요청 {requests}건 중 5xx 오류 {errors}건({error_rate:.2f}%)이며 로그인 실패는 {failures}건입니다. [근거-3] [근거-4] [근거-5] [근거-6]\n\n"
                "## 확인 필요\n로그인 실패의 공격 여부는 조사 중입니다. [근거-1]\n\n"
                "가상 데이터로 작성한 수동 예시입니다."
            ),
            "refs": [
                ("incident", sec["incident_id"], "보안 사건: 조사 중"),
                ("incident", infra["incident_id"], "인프라 장애: 복구 완료"),
                (
                    "metric_aggregate",
                    str(metrics["request_count"]["id"]),
                    f"요청 {requests}건",
                ),
                (
                    "metric_aggregate",
                    str(metrics["http_5xx_count"]["id"]),
                    f"5xx {errors}건",
                ),
                (
                    "metric_aggregate",
                    str(metrics["http_5xx_rate"]["id"]),
                    f"5xx율 {error_rate:.2f}%",
                ),
                (
                    "metric_aggregate",
                    str(metrics["login_failure_count"]["id"]),
                    f"로그인 실패 {failures}건",
                ),
            ],
        },
        {
            "no": "RPT-I-INC-20261217-001",
            "kind": "incident",
            "date": None,
            "incident": infra["incident_id"],
            "title": "[가상] API 오류 긴급 장애 조치 보고서",
            "status": "completed",
            "stage": "final",
            "body": (
                "# 긴급 장애 조치 보고서\n\n## 요약\n"
                "API 오류 증가가 탐지되었으며 롤백 후 복구가 확인되었습니다. [근거-1] [근거-2] [근거-3]\n\n"
                "## 원인\n컨테이너 메모리 부족과 오류의 연관성은 추가 확인이 필요합니다. [근거-4]\n\n"
                "가상 데이터로 작성한 수동 예시입니다."
            ),
            "refs": [
                ("incident", infra["incident_id"], "인프라 장애: 복구 완료"),
                ("event", events["infra.rollback_completed"], "가상 롤백 완료"),
                ("event", events["infra.recovery_confirmed"], "가상 복구 확인"),
                ("event", events["infra.container_restarted"], "가상 컨테이너 재시작"),
            ],
        },
        {
            "no": "RPT-I-SEC-20261217-001",
            "kind": "incident",
            "date": None,
            "incident": sec["incident_id"],
            "title": "[가상] 로그인 실패 반복 보안 사건 보고서",
            "status": "draft",
            "stage": "initial",
            "body": (
                "# 보안 사건 보고서\n\n## 요약\n"
                f"로그인 실패 {failures}건이 탐지되어 요청 제한이 적용되었습니다. [근거-1] [근거-2] [근거-3]\n\n"
                "## 확인 필요\n공격 여부와 영향은 조사 중입니다. [근거-1]\n\n"
                "가상 데이터로 작성한 수동 예시입니다."
            ),
            "refs": [
                ("incident", sec["incident_id"], "보안 사건: 조사 중"),
                (
                    "event",
                    events["security.repeated_login_failures"],
                    "가상 로그인 실패 반복 탐지",
                ),
                ("event", events["security.rate_limit_applied"], "가상 요청 제한 적용"),
            ],
        },
    ]
    inserted, skipped = [], []
    for item in specs:
        rid = demo_id("report:" + item["no"])
        exists = db.scalar(
            text(
                "SELECT EXISTS (SELECT 1 FROM wn_report WHERE id=:id OR report_no=:no)"
            ),
            {"id": rid, "no": item["no"]},
        )
        if exists:
            skipped.append(item["no"])
            continue
        revid = demo_id("report-revision:" + item["no"] + ":0")
        db.execute(
            text("""INSERT INTO wn_report(id, report_no, kind, report_date, incident_id, title)
          VALUES (:id,:no,:kind,:date,:incident,:title)"""),
            {
                "id": rid,
                **{k: item[k] for k in ("no", "kind", "date", "incident", "title")},
            },
        )
        db.execute(
            text("""INSERT INTO wn_report_revision(id,report_id,revision_no,title,report_stage,body_markdown,appendix_markdown,status,source_type)
          VALUES (:id,:report,0,:title,:stage,:body,:appendix,:status,'system')"""),
            {
                "id": revid,
                "report": rid,
                "title": item["title"],
                "stage": item["stage"],
                "body": item["body"],
                "appendix": "## 별첨\n근거 번호별 연결된 가상 사건·로그·집계를 참고하세요.",
                "status": item["status"],
            },
        )
        for n, (source_type, source_id, excerpt) in enumerate(item["refs"], 1):
            db.execute(
                text("""INSERT INTO wn_report_evidence(id,revision_id,ref_label,source_system,source_type,source_id,masked_excerpt)
                VALUES (:id,:revision,:label,'local_demo',:type,:source,:excerpt)"""),
                {
                    "id": demo_id(f"report-evidence:{item['no']}:{n}"),
                    "revision": revid,
                    "label": f"근거-{n}",
                    "type": source_type,
                    "source": source_id,
                    "excerpt": excerpt,
                },
            )
        inserted.append(item["no"])
    return inserted, skipped


def main():
    url = make_url(settings.database_url)
    if (
        settings.app_env != "local"
        or url.host not in ("localhost", "127.0.0.1", "::1")
        or url.port != 55432
        or url.database != "watchnyang_service"
    ):
        raise SystemExit("Refusing: expected local watchnyang_service at port 55432")
    source = create_engine(
        url.set(database="watchnyang_source_local"),
        connect_args={
            "connect_timeout": 3,
            "options": "-c default_transaction_read_only=on",
        },
    )
    target = create_engine(url, connect_args={"connect_timeout": 3})
    try:
        with source.connect() as src, target.begin() as db:
            if db.scalar(text("SELECT current_database()")) != "watchnyang_service":
                raise RuntimeError("Unexpected report database")
            inserted, skipped = seed_reports(db, src)
        print(f"가상 보고서 {len(inserted)}건 추가; 기존 보고서 {len(skipped)}건 보존.")
    finally:
        source.dispose()
        target.dispose()


if __name__ == "__main__":
    main()

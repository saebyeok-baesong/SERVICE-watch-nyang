"""Prepare the analysis inputs for the local infrastructure exercise."""

import json
from datetime import timedelta
from pathlib import Path

from sqlalchemy import create_engine, text

from app.features.watch_demo.analysis import (
    analyze_sample,
    record_attempt,
    source_logs,
)
from app.features.watch_demo.home import local_service_db_url
from app.features.watch_demo.versions import original_revision
from local_demo.manage import demo_id
from local_demo.seed_infra_urgent_preview import (
    INCIDENT_NO,
    REPORT_NO,
    SERVICE,
    SOURCE,
    START,
)

LATE_SOURCE = f"{SOURCE}:late"
LATE_ID = demo_id(LATE_SOURCE)
LATE_SUMMARY = "신규 v2에서 500 응답을 받은 약관 조회 요청 1건이 v1 재시도에서 성공했습니다."


def seed_late_log(db):
    params = {
        "id": LATE_ID, "incident": INCIDENT_NO, "source": LATE_SOURCE, "service": SERVICE,
        "at": START + timedelta(minutes=4, seconds=20), "summary": LATE_SUMMARY,
        "attributes": json.dumps({"http_method": "GET", "http_route": "/api/terms",
                                  "failed_version": "v2", "retry_version": "v1", "retry_status": 200}),
    }
    db.execute(text("""
        INSERT INTO wn_log_demo.event (event_id, timestamp, observed_at, schema_version, service,
            environment, source, category, event_name, level, outcome, summary, attributes)
        VALUES (:id, :at, clock_timestamp(), '1.0', :service, 'demo', :source, 'infrastructure',
                'infra.http.request_retry_recovered', 'INFO', 'success', :summary, CAST(:attributes AS jsonb))
        ON CONFLICT (event_id) DO NOTHING
    """), params)
    db.execute(text("""
        INSERT INTO wn_log_demo.incident_event (incident_id, event_id, link_type)
        SELECT :incident, event_id, 'evidence' FROM wn_log_demo.event
        WHERE event_id=:id AND source=:source AND environment='demo'
        ON CONFLICT (incident_id, event_id) DO NOTHING
    """), params)


def main():
    url = local_service_db_url()
    reports = create_engine(url, connect_args={"connect_timeout": 3})
    source = create_engine(url.set(database="watchnyang_source_local"), connect_args={"connect_timeout": 3})
    try:
        with reports.begin() as db:
            db.exec_driver_sql(Path(__file__).with_suffix(".sql").read_text())
            original = original_revision(db, REPORT_NO, lock=True)
            revision = original["id"]
            if db.scalar(text("""
                SELECT 1 FROM wn_report_demo.analysis_input WHERE revision_id=:revision AND input_no=1
            """), {"revision": revision}) is None:
                with source.connect() as source_db:
                    logs = source_logs(source_db, incident_id=INCIDENT_NO, initial_source=SOURCE)
                if len(logs) != 25:
                    raise RuntimeError("최초 입력에 장애 로그 25건이 필요합니다.")
                db.execute(text("""
                    INSERT INTO wn_report_demo.analysis_input (revision_id, input_no, logs)
                    VALUES (:revision, 1, CAST(:logs AS jsonb))
                """), {"revision": revision, "logs": json.dumps(logs, ensure_ascii=False)})
                record_attempt(db, revision=revision, input_no=1, attempt_id=demo_id(f"{SOURCE}:original"),
                               mode="original", result=analyze_sample(original["body_markdown"], logs, logs))
        with source.begin() as db:
            seed_late_log(db)
    finally:
        source.dispose()
        reports.dispose()


if __name__ == "__main__":
    main()

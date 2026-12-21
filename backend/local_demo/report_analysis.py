"""Replay the saved infrastructure fixture and compare a locally staged late event."""

import json
from datetime import timedelta
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import create_engine, text

from app.features.watch_demo.home import (
    KST,
    local_service_db_url,
    read_revision_content,
    source_engine,
)
from local_demo.ai_report import daily_report_id
from local_demo.manage import demo_id
from local_demo.seed_infra_urgent_preview import (
    INCIDENT_NO,
    REPORT_ID,
    REPORT_NO,
    SERVICE,
    SOURCE,
    START,
)

LATE_SOURCE = f"{SOURCE}:late"
LATE_ID = demo_id(LATE_SOURCE)
LATE_SUMMARY = "신규 v2에서 500 응답을 받은 약관 조회 요청 1건이 v1 재시도에서 성공했습니다."


class AnalysisRequest(BaseModel):
    mode: Literal["retry", "latest"]
    request_id: UUID


class CandidateSave(BaseModel):
    attempt_id: UUID


def source_logs(source, *, include_late):
    rows = source.execute(text("""
        SELECT e.event_id, e.timestamp, e.observed_at, e.event_name, e.level, e.summary,
               e.attributes, e.source
        FROM wn_log_demo.incident_event link
        JOIN wn_log_demo.event e ON e.event_id=link.event_id
        WHERE link.incident_id=:incident AND e.environment='demo'
          AND (e.source=:source OR (:include_late AND e.event_id=:late_id AND e.source=:late_source))
        ORDER BY e.timestamp, e.event_id
    """), {"incident": INCIDENT_NO, "source": SOURCE, "include_late": include_late,
           "late_id": LATE_ID, "late_source": LATE_SOURCE}).mappings()
    return [
        {
            "id": str(row["event_id"]), "occurred_at": row["timestamp"].astimezone(KST).isoformat(),
            "received_at": row["observed_at"].astimezone(KST).isoformat(),
            "name": row["event_name"], "level": row["level"], "summary": row["summary"],
            "attributes": row["attributes"], "late": row["source"] == LATE_SOURCE,
        }
        for row in rows
    ]


def original_revision(db, report_no, *, lock=False, include_daily=False):
    if report_no == REPORT_NO:
        report_id = REPORT_ID
    elif include_daily and report_no.startswith("RPT-D-"):
        report_id = daily_report_id(report_no)
    else:
        raise HTTPException(404, "이 보고서에는 로컬 분석 기록이 없습니다.")
    query = """
        SELECT v.id, v.report_id, v.body_markdown, v.status, r.kind
        FROM wn_report r JOIN wn_report_revision v ON v.report_id=r.id
        WHERE r.id=:report_id AND r.report_no=:report_no AND v.revision_no=0
          AND v.created_by IS NULL AND r.created_by IS NULL
          AND (v.source_type='system' OR (:daily AND v.source_type='ai'))
    """
    if lock:
        query += " FOR NO KEY UPDATE OF v"
    original = db.execute(text(query), {
        "report_id": report_id, "report_no": report_no, "daily": report_no.startswith("RPT-D-"),
    }).mappings().one_or_none()
    if original is None:
        raise HTTPException(404, "000판을 찾을 수 없습니다.")
    return original


def copy_local_evidence(db, source_revision, target_revision):
    return db.execute(text("""
        INSERT INTO wn_report_evidence
            (id, revision_id, ref_label, source_system, source_type, source_id, source_revision,
             masked_excerpt, observed_at, retrieved_at)
        SELECT gen_random_uuid(), :target, ref_label, source_system, source_type, source_id, source_revision,
               masked_excerpt, observed_at, retrieved_at
        FROM wn_report_evidence WHERE revision_id=:source AND source_system='local_demo'
    """), {"source": source_revision, "target": target_revision}).rowcount


def frozen_input(db, revision):
    original = db.execute(text("""
        SELECT input_no, captured_at, logs FROM wn_report_demo.analysis_input
        WHERE revision_id=:revision AND input_no=1
    """), {"revision": revision}).mappings().one_or_none()
    if original is None:
        raise HTTPException(404, "000판에 저장된 입력이 없습니다.")
    return dict(original)


def latest_candidate(db, revision):
    return db.execute(text("""
        SELECT a.id, a.input_no, a.attempted_at, jsonb_array_length(i.logs) AS log_count, a.result
        FROM wn_report_demo.analysis_attempt a
        JOIN wn_report_demo.analysis_input i USING (revision_id, input_no)
        WHERE a.revision_id=:revision AND a.mode='latest'
        ORDER BY a.attempted_at DESC, a.id LIMIT 1
    """), {"revision": revision}).mappings().one_or_none()


def saved_version(db, original_id):
    return db.execute(text("""
        SELECT v.revision_no, s.attempt_id
        FROM wn_report_demo.saved_candidate s
        JOIN wn_report_revision v ON v.id=s.revision_id
        JOIN wn_report_demo.analysis_attempt a ON a.id=s.attempt_id
        WHERE a.revision_id=:original
    """), {"original": original_id}).mappings().one_or_none()


def analysis_state(db, revision):
    attempts = db.execute(text("""
        SELECT a.id, a.mode, a.attempted_at, a.input_no, jsonb_array_length(i.logs) AS log_count
        FROM wn_report_demo.analysis_attempt a
        JOIN wn_report_demo.analysis_input i USING (revision_id, input_no)
        WHERE a.revision_id=:revision
        ORDER BY a.attempted_at DESC, a.id
    """), {"revision": revision}).mappings()
    candidate = latest_candidate(db, revision)
    saved = saved_version(db, revision)
    return {
        "original": frozen_input(db, revision), "attempts": [dict(row) for row in attempts],
        "saved_revision_no": saved["revision_no"] if saved else None,
        "candidate": None if candidate is None else {
            "attempt_id": candidate["id"], "input_no": candidate["input_no"],
            "log_count": candidate["log_count"], **candidate["result"],
        },
    }


def record_attempt(db, *, revision, input_no, attempt_id, mode, result):
    db.execute(text("""
        INSERT INTO wn_report_demo.analysis_attempt (id, revision_id, input_no, mode, result)
        VALUES (:id, :revision, :input_no, :mode, CAST(:result AS jsonb))
        ON CONFLICT (id) DO NOTHING
    """), {"id": attempt_id, "revision": revision, "input_no": input_no, "mode": mode,
           "result": json.dumps(result, ensure_ascii=False)})


def analyze_sample(body, logs, original_logs):
    original_ids = {row["id"] for row in original_logs}
    added = [row for row in logs if row["id"] not in original_ids]
    if not added:
        return {"body_markdown": body, "added_evidence": []}
    additional_body = "\n".join(f"{row['summary']} [근거-{label}]" for label, row in enumerate(added, 10))
    return {
        "body_markdown": body + "\n\n## 지연 로그에서 확인한 영향\n" + additional_body,
        "added_evidence": [dict(row, ref_label=f"근거-{label}") for label, row in enumerate(added, 10)],
    }


def run_analysis(db, report_no, request):
    original = original_revision(db, report_no, lock=True)
    revision = original["id"]
    existing = db.execute(text("""
        SELECT revision_id, mode FROM wn_report_demo.analysis_attempt WHERE id=:id
    """), {"id": request.request_id}).one_or_none()
    if existing:
        if existing.revision_id != revision or existing.mode != request.mode:
            raise HTTPException(409, "이 요청 번호는 다른 분석에 사용됐습니다.")
        return revision

    baseline = frozen_input(db, revision)
    logs = baseline["logs"]
    input_no = baseline["input_no"]
    if request.mode == "latest":
        with source_engine().connect() as source:
            late = [row for row in source_logs(source, include_late=True) if row["late"]]
        if not late:
            raise HTTPException(409, "새로 반영할 지연 로그가 없습니다.")
        logs = sorted([*logs, *late], key=lambda row: (row["occurred_at"], row["id"]))
        params = {"revision": revision, "logs": json.dumps(logs, ensure_ascii=False)}
        input_no = db.scalar(text("""
            SELECT input_no FROM wn_report_demo.analysis_input
            WHERE revision_id=:revision AND logs=CAST(:logs AS jsonb)
        """), params)
        if input_no is None:
            input_no = db.scalar(text("""
                INSERT INTO wn_report_demo.analysis_input (revision_id, input_no, logs)
                SELECT :revision, max(input_no)+1, CAST(:logs AS jsonb)
                FROM wn_report_demo.analysis_input WHERE revision_id=:revision
                RETURNING input_no
            """), params)
    result = analyze_sample(original["body_markdown"], logs, baseline["logs"])
    record_attempt(db, revision=revision, input_no=input_no, attempt_id=request.request_id,
                   mode=request.mode, result=result)
    return revision


def save_candidate(db, report_no, attempt_id):
    original = original_revision(db, report_no, lock=True)
    saved = saved_version(db, original["id"])
    if saved:
        if saved["attempt_id"] != attempt_id:
            raise HTTPException(409, "다른 재분석 후보가 이미 001판으로 저장됐습니다.")
        return saved["revision_no"]

    candidate = latest_candidate(db, original["id"])
    if not candidate or candidate["id"] != attempt_id:
        raise HTTPException(409, "재분석 후보가 바뀌었습니다. 문서 검토에서 최신 후보를 확인해 주세요.")
    result = candidate["result"]
    params = {
        "original": original["id"], "attempt": attempt_id,
        "body": result["body_markdown"], "generated": candidate["attempted_at"],
    }
    saved_id = db.scalar(text("""
        INSERT INTO wn_report_revision
            (id, report_id, revision_no, title, report_stage, body_markdown, appendix_markdown,
             content_format_version, status, source_type, generated_at)
        SELECT gen_random_uuid(), report_id, 1, title, report_stage, :body, appendix_markdown,
               content_format_version, 'completed', 'human', :generated
        FROM wn_report_revision WHERE id=:original
        ON CONFLICT (report_id, revision_no) DO NOTHING RETURNING id
    """), params)
    if saved_id is None:
        raise HTTPException(409, "이 보고서에는 이미 001판이 있습니다.")
    params["saved"] = saved_id
    copy_local_evidence(db, original["id"], saved_id)
    db.execute(text("""
        INSERT INTO wn_report_evidence
            (id, revision_id, ref_label, source_system, source_type, source_id, masked_excerpt,
             observed_at, retrieved_at)
        VALUES (gen_random_uuid(), :saved, :ref_label, 'local_demo', 'event', :id, :summary,
                CAST(:occurred_at AS timestamptz), CAST(:received_at AS timestamptz))
    """), [{**row, "saved": saved_id} for row in result["added_evidence"]])
    db.execute(text("""
        INSERT INTO wn_report_demo.saved_candidate (revision_id, attempt_id) VALUES (:saved, :attempt)
    """), params)
    return 1


def version_history(db, report_no):
    original = original_revision(db, report_no, include_daily=True)
    versions = db.execute(text("""
        SELECT v.id, v.revision_no, v.title, v.status, v.created_at
        FROM wn_report_revision v
        WHERE v.report_id=:report_id AND (v.id=:original OR EXISTS (
            SELECT 1 FROM wn_report_demo.revision_edit e
            WHERE e.revision_id=v.id AND e.base_revision_id=:original
        ) OR EXISTS (
            SELECT 1 FROM wn_report_demo.saved_candidate s
            JOIN wn_report_demo.analysis_attempt a ON a.id=s.attempt_id
            WHERE s.revision_id=v.id AND a.revision_id=:original
        ) OR EXISTS (
            SELECT 1 FROM wn_report_demo.revision_edit e
            JOIN wn_report_demo.saved_candidate s ON s.revision_id=e.base_revision_id
            JOIN wn_report_demo.analysis_attempt a ON a.id=s.attempt_id
            WHERE e.revision_id=v.id AND a.revision_id=:original
        ))
        ORDER BY v.revision_no DESC
    """), {"report_id": original["report_id"], "original": original["id"]}).mappings().all()
    documents = []
    for metadata in versions:
        version = dict(metadata)
        content, evidence = read_revision_content(db, version.pop("id"), include_all_sources=False)
        documents.append({**version, **content, "evidence": evidence})
    return {"versions": documents}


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
                    logs = source_logs(source_db, include_late=False)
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

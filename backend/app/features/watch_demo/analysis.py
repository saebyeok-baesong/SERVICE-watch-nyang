"""Replay stored local analysis inputs for the selected incident."""

import json
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import text

from app.features.watch_demo.home import (
    KST,
    source_engine,
)
from app.features.watch_demo.versions import copy_evidence, original_revision


class AnalysisRequest(BaseModel):
    mode: Literal["retry", "latest"]
    request_id: UUID


class CandidateSave(BaseModel):
    attempt_id: UUID


def source_logs(source, *, incident_id, initial_source=None):
    rows = source.execute(text("""
        SELECT e.event_id, e.timestamp, e.observed_at, e.event_name, e.level, e.summary,
               e.attributes
        FROM wn_log_demo.incident i JOIN wn_log_demo.incident_event link USING (incident_id)
        JOIN wn_log_demo.event e ON e.event_id=link.event_id
        WHERE i.incident_id=:incident AND i.environment='demo' AND e.environment=i.environment
          AND e.service=i.service AND (CAST(:source AS text) IS NULL OR e.source=:source)
        ORDER BY e.timestamp, e.event_id
    """), {"incident": incident_id, "source": initial_source}).mappings()
    return [
        {
            "id": str(row["event_id"]), "occurred_at": row["timestamp"].astimezone(KST).isoformat(),
            "received_at": row["observed_at"].astimezone(KST).isoformat(),
            "name": row["event_name"], "level": row["level"], "summary": row["summary"],
            "attributes": row["attributes"], "late": False,
        }
        for row in rows
    ]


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


def analyze_sample(body, logs, original_logs, *, next_label=1):
    original_ids = {row["id"] for row in original_logs}
    added = [row for row in logs if row["id"] not in original_ids]
    if not added:
        return {"body_markdown": body, "added_evidence": []}
    additional_body = "\n".join(f"{row['summary']} [근거-{label}]" for label, row in enumerate(added, next_label))
    return {
        "body_markdown": body + "\n\n## 지연 로그에서 확인한 영향\n" + additional_body,
        "added_evidence": [dict(row, ref_label=f"근거-{label}") for label, row in enumerate(added, next_label)],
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
            initial_ids = {item["id"] for item in logs}
            late = [dict(row, late=True) for row in source_logs(source, incident_id=original["incident_id"])
                    if row["id"] not in initial_ids]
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
    labels = db.scalars(text("SELECT ref_label FROM wn_report_evidence WHERE revision_id=:id"), {"id": revision})
    next_label = 1 + max((int(label[3:]) for label in labels if label.startswith("근거-") and label[3:].isdigit()), default=0)
    result = analyze_sample(original["body_markdown"], logs, baseline["logs"], next_label=next_label)
    record_attempt(db, revision=revision, input_no=input_no, attempt_id=request.request_id,
                   mode=request.mode, result=result)
    return revision


def save_candidate(db, report_no, attempt_id, *, author_id=None):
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
        "original": original["id"], "attempt": attempt_id, "author": author_id,
        "body": result["body_markdown"], "generated": candidate["attempted_at"],
    }
    saved_id = db.scalar(text("""
        INSERT INTO wn_report_revision
            (id, report_id, revision_no, title, report_stage, body_markdown, appendix_markdown,
             content_format_version, status, source_type, generated_at, created_by)
        SELECT gen_random_uuid(), report_id, 1, title, report_stage, :body, appendix_markdown,
               content_format_version, 'completed', 'human', :generated, :author
        FROM wn_report_revision WHERE id=:original
        ON CONFLICT (report_id, revision_no) DO NOTHING RETURNING id
    """), params)
    if saved_id is None:
        raise HTTPException(409, "이 보고서에는 이미 001판이 있습니다.")
    params["saved"] = saved_id
    copy_evidence(db, original["id"], saved_id)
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

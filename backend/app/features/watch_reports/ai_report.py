"""Generate one grounded draft per incident or KST day, replaying the first input on failure."""

import json
import os
import re
from datetime import date, datetime
from uuid import uuid4

from langchain_core.prompts import ChatPromptTemplate
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.audit.service import record_event
from app.features.watch_demo.home import KST
from app.features.watch_demo.log_events import (
    CASE_NUMBER,
    evidence_system,
    incident_domain,
    log_dataset,
)
from app.features.watch_reports import daily_ai
from app.features.watch_reports.citation_errors import CitationError
from app.features.watch_reports.report_inputs import InputUnavailable
from app.features.watch_reports.urgent_ai import (
    URGENT_PROMPT,
    recovery_still_valid,
    render_urgent,
    selected_analysis,
    urgent_instructions,
    urgent_output_schema,
    urgent_sources,
    urgent_validation_error,
)
from app.llm.client import get_chat_model
from app.llm.config import llm_settings
from app.llm.errors import LLMError, not_configured
from app.llm.structured import invoke_structured


def capture(db, number, incident):
    match = re.fullmatch(r"(?:SEC|INF|INC)-([0-9]{8})-[0-9]{3}", incident)
    try:
        if not match:
            raise ValueError
        day = date.fromisoformat(match.group(1))
    except ValueError as exc:
        raise InputUnavailable("사건 번호와 발생 날짜를 확인해 주세요.") from exc
    logs = urgent_sources(db, incident)
    payload = json.dumps({
        "kind": "incident", "day_kst": day.isoformat(), "dataset": log_dataset(),
        "domain": logs[0]["category"],
        "events": [{key: value for key, value in row.items() if key != "source_id"} for row in logs],
    }, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return {
        "number": number, "kind": "incident", "day": day, "incident": incident,
        "provider": "openai", "model": llm_settings.llm_model,
        "system_prompt": urgent_instructions({"system_prompt": URGENT_PROMPT, "sources": logs}),
        "request_text": payload, "sources": json.dumps(logs, ensure_ascii=False),
    }


def call_model(snapshot):
    # This entry point is opt-in and uses the application's configured OpenAI key.
    urls = (llm_settings.llm_base_url.strip(), os.environ.get("OPENAI_BASE_URL", "").strip())
    if llm_settings.llm_provider != "openai" or any(
        url.rstrip("/") not in {"", "https://api.openai.com/v1"} for url in urls
    ):
        raise LLMError("AI_PROVIDER_UNAVAILABLE", "보고서 분석은 OpenAI 기본 주소만 사용합니다.")
    key = llm_settings.openai_api_key.strip()
    if not key:
        raise not_configured()
    model = get_chat_model(api_key=key, model_name=snapshot["model"], use_default_temperature=True)
    prompt = ChatPromptTemplate.from_messages([("system", "{instructions}"), ("human", "{sample}")])
    if snapshot["kind"] == "daily":
        return invoke_structured(
            prompt, daily_ai.DraftAnalysis,
            {"instructions": snapshot["system_prompt"], "sample": snapshot["request_text"]},
            model=model, validation_error=lambda exc: daily_ai.validation_error(snapshot, exc),
        )
    # Older inputs stored the base prompt only. New ones freeze the full instructions.
    instructions = snapshot["system_prompt"]
    if instructions == URGENT_PROMPT:
        instructions = urgent_instructions(snapshot)
    selection = invoke_structured(
        prompt, urgent_output_schema(snapshot),
        {"instructions": instructions, "sample": snapshot["request_text"]},
        model=model, strict_schema=True,
        validation_error=lambda exc: urgent_validation_error(snapshot, exc),
    )
    return selected_analysis(selection)


def _matches_incident(snapshot, incident):
    try:
        payload = json.loads(snapshot["request_text"])
    except (TypeError, json.JSONDecodeError):
        return False
    return (
        snapshot["kind"] == "incident" and snapshot["incident_id"] == incident
        and snapshot["provider"] == "openai" and isinstance(payload, dict)
        and payload.get("kind") == "incident" and payload.get("domain") == incident_domain(incident)
        and payload.get("dataset", "demo") == log_dataset()
        and [s.get("source_id") for s in snapshot["sources"] if s.get("role") == "incident"] == [incident]
    )


def stored_input(db, number):
    return db.execute(text("""
        SELECT *, report_date AS sample_day FROM wn_reporting.ai_report_input WHERE report_no=:number
    """), {"number": number}).mappings().one_or_none()


def save_input(db, params):
    return db.execute(text("""
        INSERT INTO wn_reporting.ai_report_input
            (report_no,kind,report_date,incident_id,provider,model,system_prompt,request_text,sources)
        VALUES (:number,:kind,:day,:incident,:provider,:model,:system_prompt,:request_text,CAST(:sources AS jsonb))
        RETURNING *, report_date AS sample_day
    """), params).mappings().one()


def prepare_attempt(db, number, incident, retry_only, requested_by):
    if db.scalar(text("SELECT 1 FROM wn_report WHERE report_no=:number"), {"number": number}):
        return "existing", None, None
    snapshot = stored_input(db, number)
    if snapshot is None:
        if retry_only:
            raise InputUnavailable("재시도할 저장 입력이 없습니다.")
        snapshot = save_input(db, capture(db, number, incident))
    else:
        if not _matches_incident(snapshot, incident):
            raise InputUnavailable("저장된 분석 입력과 현재 조회 환경이 다릅니다.")
        if not recovery_still_valid(db, snapshot):
            raise InputUnavailable("사건의 복구 상태가 변경되어 기존 입력으로 최종보를 재시도할 수 없습니다.")
    return start_attempt(db, snapshot, requested_by)


def start_attempt(db, snapshot, requested_by, *, retry_limit=None, retry_delay=None):
    number = snapshot["report_no"]
    # Holding the per-report session lock means any remaining running row was interrupted.
    db.execute(text("""
        UPDATE wn_reporting.ai_report_attempt
        SET status='failed', error_code='ANALYSIS_INTERRUPTED', finished_at=clock_timestamp()
        WHERE report_no=:number AND status='running'
    """), {"number": number})
    if retry_limit is not None:
        last = db.execute(text("""
            SELECT attempt_no, finished_at + :delay > clock_timestamp() AS waiting
            FROM wn_reporting.ai_report_attempt WHERE report_no=:number
            ORDER BY attempt_no DESC LIMIT 1
        """), {"number": number, "delay": retry_delay}).one_or_none()
        if last and last.attempt_no >= retry_limit:
            return "exhausted", None, None
        if last and last.waiting:
            return "retry_wait", None, None
    attempt = db.scalar(text("""
        INSERT INTO wn_reporting.ai_report_attempt (report_no, attempt_no, status, requested_by)
        SELECT :number, COALESCE(max(attempt_no),0)+1, 'running', :requested_by
        FROM wn_reporting.ai_report_attempt WHERE report_no=:number
        RETURNING attempt_no
    """), {"number": number, "requested_by": requested_by})
    return "ready", dict(snapshot), attempt


def finish_attempt(db, number, attempt, *, revision=None, error=None, citation_errors=None):
    db.execute(text("""
        UPDATE wn_reporting.ai_report_attempt
        SET status=:status, revision_id=:revision, error_code=:error, finished_at=clock_timestamp(),
            citation_errors=CAST(:citation_errors AS jsonb)
        WHERE report_no=:number AND attempt_no=:attempt AND status='running'
    """), {
        "number": number, "attempt": attempt, "revision": revision, "error": error,
        "status": "failed" if error else "succeeded",
        "citation_errors": json.dumps(citation_errors, ensure_ascii=False) if citation_errors else None,
    })


def _save_draft(db, draft, requested_by):
    params = {**draft, "owner": requested_by, "id": uuid4(), "revision": uuid4()}
    inserted = db.scalar(text("""
        INSERT INTO wn_report (id, report_no, kind, report_date, incident_id, title, created_by)
        VALUES (:id, :number, :kind, :day, :incident, :title, :owner)
        ON CONFLICT (report_no) DO NOTHING RETURNING id
    """), params)
    if inserted is None:
        return None
    db.execute(text("""
        INSERT INTO wn_report_revision (id, report_id, revision_no, title, report_stage, body_markdown,
            appendix_markdown, status, source_type, ai_provider, ai_model, generated_at)
        VALUES (:revision, :id, 0, :title, :stage, :body, :appendix,
                'draft', :source_type, :ai_provider, :ai_model, :generated)
    """), params)
    revision = params["revision"]
    db.execute(text("""
        INSERT INTO wn_report_evidence (id, revision_id, ref_label, source_system, source_type,
            source_id, masked_excerpt)
        VALUES (:id, :revision, :label, :system, :kind, :source, :excerpt)
    """), [
        {"id": uuid4(), "revision": revision, "system": evidence_system(),
         "label": f"근거-{n}", "kind": kind, "source": str(source_id), "excerpt": excerpt}
        for n, (kind, source_id, excerpt) in enumerate(draft["refs"], 1)
    ])
    with Session(bind=db, join_transaction_mode="rollback_only") as session:
        record_event(session, event_name="report.revision.created", category="audit", actor_user_id=requested_by,
                     resource_type="report_revision", resource_id=str(revision),
                     detail_meta={"report_no": draft["number"], "revision_no": 0}, commit=False)
    return revision


def _complete(db, snapshot, attempt, draft, cited, requested_by):
    number = snapshot["report_no"]
    incident = snapshot["incident_id"]
    if incident is not None:
        # Keep a concurrent reopen from changing the incident between validation and commit.
        db.execute(text(f"""
            SELECT i.id FROM wn_log.incident i WHERE {CASE_NUMBER}=:incident AND i.domain=:domain
            AND i.environment=:dataset FOR SHARE
        """), {"incident": incident, "domain": incident_domain(incident), "dataset": log_dataset()})
        if not recovery_still_valid(db, snapshot, cited_refs=cited):
            finish_attempt(db, number, attempt, error="REPORT_RECOVERY_CHANGED")
            return "failed", "REPORT_RECOVERY_CHANGED"
    revision = _save_draft(db, draft, requested_by)
    if revision is None:
        finish_attempt(db, number, attempt, error="REPORT_ALREADY_EXISTS")
        return "existing", None
    finish_attempt(db, number, attempt, revision=revision)
    return "created", None


def run_report(reports, incident, *, retry_only, requested_by):
    number = f"RPT-I-{incident}"

    def prepare(db):
        with db.begin():
            return prepare_attempt(db, number, incident, retry_only, requested_by)

    return generate(reports, number, prepare, requested_by=requested_by)


def generate(reports, number, prepare, *, requested_by=None):
    """Serialize capture, inference and atomic draft storage without a transaction during inference."""
    with reports.connect() as db:
        with db.begin():
            locked = db.scalar(text("SELECT pg_try_advisory_lock(57106, hashtext(:number))"), {"number": number})
        if not locked:
            return "running", None
        try:
            # Commit the input before contacting the model. Never hold a transaction during inference.
            status, snapshot, attempt = prepare(db)
            if status != "ready":
                return status, None
            try:
                output = call_model(snapshot)
                if snapshot["kind"] == "daily":
                    draft = daily_ai.render_draft(snapshot, output, datetime.now(KST))
                    cited = None
                else:
                    draft = render_urgent(snapshot, output, datetime.now(KST))
                    cited = output.response.ref_ids
            except (LLMError, ValueError, TypeError, KeyError, RuntimeError, OSError) as exc:
                code = exc.code if isinstance(exc, LLMError) else "ANALYSIS_FAILED"
                details = exc.issues if isinstance(exc, CitationError) else None
                with db.begin():
                    finish_attempt(db, number, attempt, error=code, citation_errors=details)
                return "failed", code
            try:
                with db.begin():
                    return _complete(db, snapshot, attempt, draft, cited, requested_by)
            except (SQLAlchemyError, RuntimeError):
                if not db.invalidated:
                    with db.begin():
                        finish_attempt(db, number, attempt, error="REPORT_SAVE_FAILED")
                raise
        finally:
            if not db.invalidated:
                with db.begin():
                    db.execute(text("SELECT pg_advisory_unlock(57106, hashtext(:number))"), {"number": number})

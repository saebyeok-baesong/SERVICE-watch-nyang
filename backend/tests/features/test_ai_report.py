"""Final reports use the service DB, real role checks and a deterministic model double."""

import json
import re
from contextlib import nullcontext
from datetime import timedelta
from secrets import token_urlsafe
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text
from test_incident_detail import END, URL, _case, _event
from test_urgent_citations import inputs as urgent_inputs

from app.audit.models import AuditLog
from app.features.watch_reports import ai_report, incidents
from app.llm.config import llm_settings
from app.llm.errors import LLMError


@pytest.fixture
def model(production, db, monkeypatch, fake_llm):
    # Use savepoints on the test transaction, never a real provider or developer database.
    conn = db.get_bind()
    monkeypatch.setattr(conn, "begin", conn.begin_nested)
    monkeypatch.setattr(incidents, "engine", SimpleNamespace(connect=lambda: nullcontext(conn)))
    monkeypatch.setattr(llm_settings, "llm_base_url", "")
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.setattr(llm_settings, "openai_api_key", token_urlsafe())
    monkeypatch.setattr(llm_settings, "llm_output_retries", 0)
    return fake_llm


def _answer(ref="L02"):
    return {
        "detection": {"text": "탐지", "ref_ids": ["L01"], "supporting_refs": []},
        "judgment": {"text": "원인 확인 필요", "ref_ids": [ref], "supporting_refs": []},
        "impact": {"ref_ids": ["L02"]},
        "response": {"text": "조치 후 복구", "ref_ids": ["L03"], "recovery_ref": "L04"},
        "review": {"text": "영향 확인", "ref_ids": ["L02"]},
    }


@pytest.mark.parametrize("base_url", ["http://litellm.watchnyang.svc:4000", ""])
@pytest.mark.parametrize("kind", ["incident", "daily"])
def test_report_uses_server_endpoint(monkeypatch, base_url, kind):
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.setattr(llm_settings, "llm_provider", "openai")
    monkeypatch.setattr(llm_settings, "llm_base_url", base_url)
    monkeypatch.setattr(llm_settings, "openai_api_key", token_urlsafe())
    snapshot = urgent_inputs() if kind == "incident" else {
        "kind": "daily", "system_prompt": "일일 종합", "request_text": "가상 기록",
    }
    snapshot["model"] = "gpt-4o-mini"
    output = _answer() if kind == "incident" else {
        "summary": [{"text": "요약", "ref_ids": ["L01"]}], "findings": [], "actions": [], "review": [],
    }

    # Inspect the SDK client created by get_chat_model before any inference or network I/O.
    def inspect_model(prompt, schema, variables, *, model, **kwargs):
        assert str(model.root_client.base_url).rstrip("/") == (base_url or "https://api.openai.com/v1")
        assert model.model_name == snapshot["model"]
        return schema.model_validate(output)

    monkeypatch.setattr(ai_report, "invoke_structured", inspect_model)
    ai_report.call_model(snapshot)


def test_report_missing_server_key_and_unsupported_provider(monkeypatch):
    monkeypatch.setattr(llm_settings, "llm_base_url", "http://litellm.watchnyang.svc:4000")
    monkeypatch.setattr(llm_settings, "llm_provider", "openai")
    monkeypatch.setattr(llm_settings, "openai_api_key", "")
    with pytest.raises(LLMError) as exc:
        ai_report.call_model({"model": "gpt-4o-mini"})
    assert (exc.value.code, exc.value.status_code) == ("LLM_NOT_CONFIGURED", 503)

    monkeypatch.setattr(llm_settings, "llm_provider", "fake")
    with pytest.raises(LLMError) as exc:
        ai_report.call_model({"model": "gpt-4o-mini"})
    assert exc.value.code == "AI_PROVIDER_UNAVAILABLE"


def _account(db, make_user, login, name="reportwriter", roles=("WATCH_REPORT_AUTHOR", "WATCH_INFRA", "WATCH_SECURITY")):
    actor = make_user(name)
    db.execute(text("""
        INSERT INTO user_roles(user_id,role_id) SELECT :actor,id FROM roles WHERE code=ANY(:roles)
    """), {"actor": actor.id, "roles": list(roles)})
    return login(name)


def _sample(db, number):
    case = _case(db, number)
    domain = "security" if number.startswith("SEC-") else "infrastructure"
    events = [_event(db, case, domain, role, at=END - timedelta(minutes=3-index))
              for index, role in enumerate(("detection", "evidence", "action", "recovery"))]
    return case, events


@pytest.mark.parametrize("prefix", ["SEC", "INF", "INC"])
def test_replay_exact_input_and_save_one_draft(db, production, model, make_user, login, prefix, monkeypatch):
    number = prefix + "-20261217-008"
    case, ids = _sample(db, number)
    url = URL + number + "/final-report"
    headers = _account(db, make_user, login)
    model.responses.extend([_answer("L99"), _answer()])
    assert production.post(url + "?retry_only=true", headers=headers).status_code == 409
    assert not model.calls
    assert production.post(url, headers=headers).status_code == 502
    assert db.scalar(text("SELECT count(*) FROM wn_report")) == 0
    assert db.scalar(text("SELECT count(*) FROM wn_report_evidence")) == 0
    failed = production.get(URL + number, headers=headers).json()["analysis"]
    assert failed["status"] == "failed" and failed["error_code"] == "URGENT_CITATION_NOT_FOUND"
    problem, = failed["citation_errors"]
    assert problem["section"] == "judgment" and problem["invalid_refs"] == ["L99"] and problem["allowed_refs"] == ["L02"]
    saved = db.execute(text("SELECT * FROM wn_reporting.ai_report_input")).mappings().one()
    assert [row["source_id"] for row in saved["sources"]] == [number, *ids]
    assert not any(word in saved["request_text"] for word in [number, *ids, "192.0.2.", "not-for-display", "source_id"])
    # A later log and a new model setting must not alter the retry.
    late = _event(db, case, "audit", "evidence", at=END + timedelta(minutes=5))
    monkeypatch.setattr(llm_settings, "llm_model", "other-model")
    created = production.post(url + "?retry_only=true", headers=headers)
    report = "RPT-I-" + number
    assert created.json() == {"status": "created", "report_no": report}
    assert production.post(url, headers=headers).json() == {"status": "existing", "report_no": report}
    detail = production.get(URL + number, headers=headers).json()
    assert detail["report"]["report_no"] == report and not detail["analysis"]
    assert len(model.calls) == 2
    for messages in model.calls:
        assert [m.content for m in messages] == [saved["system_prompt"], saved["request_text"]]
    assert db.execute(text("SELECT * FROM wn_reporting.ai_report_input")).mappings().one() == saved
    attempts = db.execute(text("""
        SELECT status, revision_id, requested_by FROM wn_reporting.ai_report_attempt ORDER BY attempt_no
    """)).all()
    assert [a.status for a in attempts] == ["failed", "succeeded"]
    draft = db.execute(text("""
        SELECT r.report_no,r.created_by,v.id,v.revision_no,v.status,v.source_type,v.report_stage,v.ai_model,
               v.body_markdown,v.appendix_markdown FROM wn_report r JOIN wn_report_revision v ON v.report_id=r.id
    """)).one()
    assert draft.report_no == report and draft.revision_no == 0 and draft.status == "draft"
    assert draft.created_by == attempts[1].requested_by and draft.id == attempts[1].revision_id
    assert draft.source_type == "ai" and draft.report_stage == "final" and draft.ai_model == saved["model"]
    assert "조치와 복구 확인" in draft.body_markdown and "주요 기록" in draft.appendix_markdown
    refs = db.execute(text("SELECT * FROM wn_report_evidence")).all()
    assert len(refs) == 5 and {row.source_id for row in refs} == {number, *ids}
    assert all(row.source_system == "wn_log" and row.revision_id == draft.id for row in refs)
    assert {row.ref_label for row in refs} == set(re.findall(r"근거-[0-9]+", draft.body_markdown + draft.appendix_markdown))
    assert late not in json.dumps(saved["sources"])
    event = db.scalars(select(AuditLog).where(AuditLog.event_name == "report.revision.created")).one()
    assert event.payload["meta"] == {"report_no": report, "revision_no": 0}
    other = _account(db, make_user, login, "otherwriter")
    assert production.post(url, headers=other).status_code == 403
    assert production.get(URL + number, headers=other).json()["report"]["report_no"] is None
    assert len(model.calls) == 2


def test_area_and_writer_required(db, production, model, make_user, login):
    number = "SEC-20261217-007"
    _sample(db, number)
    url = URL + number + "/final-report"
    assert production.post(url).status_code == 401
    for name, roles in (("readeronly", ("WATCH_SECURITY",)), ("wrongarea", ("WATCH_INFRA", "WATCH_REPORT_AUTHOR"))):
        headers = _account(db, make_user, login, name, roles)
        assert production.post(url, headers=headers).status_code == 403
    assert not model.calls and db.scalar(text("SELECT count(*) FROM wn_reporting.ai_report_input")) == 0


@pytest.mark.parametrize("scenario", ["no_recovery", "failed", "earlier", "open", "invalid_date", "short_number"])
def test_recovery_required_before_capture(db, production, model, make_user, login, scenario):
    number = {"invalid_date": "INF-20260230-002", "short_number": "INF-20261217-02"}.get(scenario, "INF-20261217-002")
    case = _case(db, number, status="investigating" if scenario == "open" else "resolved")
    if scenario != "no_recovery":
        _event(db, case, "infrastructure", "recovery", outcome="failure" if scenario == "failed" else "success",
               at=END - timedelta(seconds=1) if scenario == "earlier" else END)
    headers = _account(db, make_user, login)
    assert production.post(URL + number + "/final-report", headers=headers).status_code == 409
    assert not model.calls and db.scalar(text("SELECT count(*) FROM wn_reporting.ai_report_input")) == 0


def test_reopening_during_inference_prevents_save_and_retry(db, production, model, make_user, login, monkeypatch):
    number = "INF-20261217-003"
    case, _ = _sample(db, number)
    headers = _account(db, make_user, login)
    url = URL + number + "/final-report"
    model.responses.append(_answer())
    original = ai_report.call_model

    def reopen(snapshot):
        result = original(snapshot)
        db.get_bind().execute(text("""
            UPDATE wn_log.incident SET status='investigating',resolved_at=NULL WHERE id=:id
        """), {"id": case})
        return result

    monkeypatch.setattr(ai_report, "call_model", reopen)
    assert production.post(url, headers=headers).status_code == 409
    assert production.post(url + "?retry_only=true", headers=headers).status_code == 409
    assert db.scalar(text("SELECT error_code FROM wn_reporting.ai_report_attempt")) == "REPORT_RECOVERY_CHANGED"
    assert db.scalar(text("SELECT count(*) FROM wn_report_revision")) == 0 and len(model.calls) == 1


def test_provider_error_is_safe_and_retryable(db, production, model, make_user, login):
    number = "SEC-20261217-005"
    _sample(db, number)
    headers = _account(db, make_user, login)
    url = URL + number + "/final-report"
    model.responses.extend([RuntimeError("private provider details"), _answer()])
    assert production.post(url, headers=headers).status_code == 502
    failed = production.get(URL + number, headers=headers).json()["analysis"]
    assert "private" not in json.dumps(failed) and failed["citation_errors"] is None
    assert production.post(url + "?retry_only=true", headers=headers).json()["status"] == "created"


def test_audit_failure_rolls_back_entire_draft(db, production, model, make_user, login, monkeypatch):
    number = "INF-20261217-006"
    _sample(db, number)
    headers = _account(db, make_user, login)
    model.responses.append(_answer())

    def unavailable(*args, **kwargs):
        raise RuntimeError("audit failure")

    monkeypatch.setattr(ai_report, "record_event", unavailable)
    assert production.post(URL + number + "/final-report", headers=headers).status_code == 503
    assert db.scalar(text("SELECT error_code FROM wn_reporting.ai_report_attempt")) == "REPORT_SAVE_FAILED"
    for table in ("wn_report", "wn_report_revision", "wn_report_evidence"):
        assert db.scalar(text(f"SELECT count(*) FROM {table}")) == 0


def test_concurrent_request_does_not_start_another_analysis(db, production, model, make_user, login):
    number = "INF-20261217-015"
    _sample(db, number)
    headers = _account(db, make_user, login)
    url = URL + number + "/final-report"
    with db.get_bind().engine.begin() as other:
        other.execute(text("SELECT pg_advisory_xact_lock(57106, hashtext(:report))"), {"report": "RPT-I-" + number})
        busy = production.post(url, headers=headers)
        assert busy.status_code == 202 and busy.json() == {"status": "running"}
        assert not model.calls and db.scalar(text("SELECT count(*) FROM wn_reporting.ai_report_attempt")) == 0
    model.responses.append(_answer())
    assert production.post(url, headers=headers).json()["status"] == "created"
    assert len(model.calls) == 1 and db.scalar(text("SELECT count(*) FROM wn_report_revision")) == 1


@pytest.mark.parametrize("mismatch", ["dataset", "incident", "events"])
def test_retry_rejects_unrelated_or_inconsistent_input(db, production, model, make_user, login, mismatch):
    number = "SEC-20261217-011"
    _sample(db, number)
    headers = _account(db, make_user, login)
    url = URL + number + "/final-report"
    model.responses.extend([_answer("L99"), _answer()])
    assert production.post(url, headers=headers).status_code == 502
    if mismatch == "incident":
        db.execute(text("""
            UPDATE wn_reporting.ai_report_input
            SET sources=jsonb_set(sources, '{0,source_id}', to_jsonb('SEC-20261217-012'::text))
        """))
    else:
        payload = json.loads(db.scalar(text("SELECT request_text FROM wn_reporting.ai_report_input")))
        payload[mismatch] = "demo" if mismatch == "dataset" else []
        db.execute(text("UPDATE wn_reporting.ai_report_input SET request_text=:body"), {"body": json.dumps(payload)})
    retry = production.post(url + "?retry_only=true", headers=headers)
    assert retry.status_code == (502 if mismatch == "events" else 409)
    assert len(model.calls) == 1 and db.scalar(text("SELECT count(*) FROM wn_report")) == 0

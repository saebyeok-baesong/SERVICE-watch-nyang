"""Urgent selections use a fresh set of source codes per incident, never a global list."""

import json
from datetime import UTC, datetime
from secrets import token_urlsafe

import pytest
from pydantic import ValidationError

from app.features.watch_reports import ai_report
from app.features.watch_reports.urgent_ai import (
    URGENT_PROMPT,
    render_urgent,
    selected_analysis,
    urgent_instructions,
    urgent_output_schema,
)
from app.llm.errors import LLMError
from app.llm.testing import FakeChatModel


def inputs(*, omit=()):
    resolved = "2026-12-21T10:08:00+09:00"
    sources = [{
        "role": "incident", "ref": "I01", "source_type": "incident", "source_id": "case",
        "resolved_at": resolved, "summary": "가상 요청 일부 실패", "title": "테스트 사건",
    }]
    for index, role in enumerate(("detection", "evidence", "action", "recovery", "context", "recovery", "recovery"), 1):
        if role in omit:
            continue
        sources.append({
            "ref": f"L{index:02}", "role": role, "source_id": str(index), "source_type": "event",
            "time": resolved if index in (4, 6) else "2026-12-21T10:00:00+09:00",
            "outcome": "failure" if index == 6 else "success", "summary": role,
        })
    return {
        "kind": "incident", "provider": "openai", "model": "test", "sources": sources,
        "incident_id": "case", "report_no": "test", "sample_day": "2026-12-21", "system_prompt": URGENT_PROMPT,
        "request_text": json.dumps({"events": [{k: v for k, v in r.items() if k != "source_id"} for r in sources]}),
    }


@pytest.fixture
def answer():
    return {
        "detection": {"text": "탐지", "ref_ids": ["L01"], "supporting_refs": []},
        "judgment": {"text": "확인 필요", "ref_ids": ["L02"], "supporting_refs": ["L05"]},
        "impact": {"ref_ids": ["L02"]},
        "response": {"text": "조치 후 복구", "ref_ids": ["L03"], "recovery_ref": "L04"},
        "review": {"text": "영향 확인", "ref_ids": ["L02"]},
    }


def test_model_uses_strict_choices_and_returns_existing_card_contract(monkeypatch, answer):
    class StrictModel(FakeChatModel):
        def with_structured_output(self, schema, **kwargs):
            assert kwargs == {"strict": True, "method": "json_schema"}
            definitions = schema.model_json_schema()["$defs"]
            assert definitions["ConfirmedRecovery"]["enum"] == ["L04"]
            assert definitions["ImpactRef"]["enum"] == ["L02", "L03"]
            return super().with_structured_output(schema, **kwargs)

    model = StrictModel(responses=[answer])
    monkeypatch.setattr(ai_report, "get_chat_model", lambda **kw: model)
    monkeypatch.setattr(ai_report.llm_settings, "llm_provider", "openai")
    monkeypatch.setattr(ai_report.llm_settings, "openai_api_key", token_urlsafe())
    monkeypatch.setattr(ai_report.llm_settings, "llm_base_url", "")
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    snapshot = inputs()
    result = ai_report.call_model(snapshot)
    assert len(model.calls) == 1
    assert result.response.ref_ids == ["L03", "L04"]
    assert result.judgment.ref_ids == ["L02", "L05"]
    doc = render_urgent(snapshot, result, datetime.now(UTC))
    assert len(doc["refs"]) == len(snapshot["sources"])
    assert "가상 요청 일부 실패" in doc["body"]
    assert not any(ref in urgent_instructions(snapshot) for ref in ("L06", "L07"))


@pytest.mark.parametrize(("field", "key", "wrong"), [
    ("detection", "ref_ids", ["L99"]),
    ("detection", "ref_ids", ["L02"]),
    ("judgment", "ref_ids", ["L05"]),
    ("judgment", "supporting_refs", ["L99"]),
    ("impact", "ref_ids", ["I01"]),
    ("response", "ref_ids", ["L04"]),
    ("response", "recovery_ref", "L06"),  # failed at the right time
    ("response", "recovery_ref", "L07"),  # succeeded at the wrong time
    ("review", "ref_ids", []),
    ("review", "ref_ids", ["I01"]),
])
def test_invalid_or_misplaced_citation_fails_selection(answer, field, key, wrong):
    answer[field][key] = wrong
    with pytest.raises(ValidationError):
        urgent_output_schema(inputs()).model_validate(answer)


def test_choices_are_scoped_and_recovery_has_no_fallback(answer):
    full = urgent_output_schema(inputs())
    restricted = urgent_output_schema(inputs(omit=("action",)))
    with pytest.raises(ValidationError):
        restricted.model_validate(answer)
    answer["response"]["ref_ids"] = ["I01"]
    answer["response"]["text"] = "조치 내역 확인 필요. 복구 확인."
    assert selected_analysis(restricted.model_validate(answer)).response.ref_ids == ["I01", "L04"]
    with pytest.raises(ValidationError):
        full.model_validate(answer)
    with pytest.raises(LLMError, match="복구"):
        urgent_output_schema(inputs(omit=("recovery",)))


def test_inconsistent_saved_request_is_not_sent():
    wrong = inputs()
    wrong["request_text"] = inputs(omit=("evidence",))["request_text"]
    with pytest.raises(LLMError, match="저장된 입력"):
        urgent_output_schema(wrong)


@pytest.mark.parametrize(("field", "codes", "code"), [
    ("judgment", ["L99"], "URGENT_CITATION_NOT_FOUND"),
    ("response", ["L03", "L07"], "URGENT_UNGROUNDED_CARD"),
    ("response", ["L03", "L04", "L06"], "URGENT_UNGROUNDED_CARD"),
    ("review", ["I01"], "URGENT_UNGROUNDED_CARD"),
])
def test_renderer_rechecks_provider_output(answer, field, codes, code):
    snapshot = inputs()
    result = selected_analysis(urgent_output_schema(snapshot).model_validate(answer))
    getattr(result, field).ref_ids = codes
    with pytest.raises(LLMError) as caught:
        render_urgent(snapshot, result, datetime.now(UTC))
    assert caught.value.code == code


def test_terminal_schema_failure_is_safe_and_specific(monkeypatch, answer):
    answer["judgment"]["ref_ids"] = ["L99", "private sentence"]
    del answer["response"]["recovery_ref"]
    answer["review"]["text"] = "must not be stored"
    model = FakeChatModel(responses=[answer, answer])
    monkeypatch.setattr(ai_report, "get_chat_model", lambda **kw: model)
    monkeypatch.setattr(ai_report.llm_settings, "llm_provider", "openai")
    monkeypatch.setattr(ai_report.llm_settings, "openai_api_key", token_urlsafe())
    monkeypatch.setattr(ai_report.llm_settings, "llm_base_url", "")
    monkeypatch.setattr(ai_report.llm_settings, "llm_output_retries", 1)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    with pytest.raises(ai_report.CitationError) as exc:
        ai_report.call_model(inputs())
    assert len(model.calls) == 2
    errors = exc.value.issues
    assert errors[0]["section"] == "judgment" and errors[0]["invalid_refs"] == ["L99"]
    assert errors[0]["allowed_refs"] == ["L02"]
    assert any(issue["redacted"] for issue in errors)
    assert any(issue["slot"] == "recovery_ref" and issue["reason"] == "missing"
               and issue["allowed_refs"] == ["L04"] for issue in errors)
    assert "private" not in json.dumps(errors) and "must not" not in json.dumps(errors)


def test_renderer_reports_multiple_sections_and_does_not_copy_model_text(answer):
    snapshot = inputs()
    output = selected_analysis(urgent_output_schema(snapshot).model_validate(answer))
    output.judgment.ref_ids = ["L03", "wrong value"]
    output.response.ref_ids = ["L03", "L07"]
    with pytest.raises(ai_report.CitationError) as exc:
        render_urgent(snapshot, output, datetime.now(UTC))
    problems = exc.value.issues
    assert [(e["section"], e["invalid_refs"], e["allowed_refs"]) for e in problems] == [
        ("judgment", ["L03"], ["L02"]), ("response", ["L07"], ["L04"]),
    ]
    assert "wrong value" not in json.dumps(problems)


@pytest.mark.parametrize("content", ["근거-123", "[근거-3]", "L99 참조", "<b>조치 완료</b>"])
def test_model_cannot_inject_its_own_citation_labels_or_markup(answer, content):
    snapshot = inputs()
    answer["judgment"]["text"] = content
    result = selected_analysis(urgent_output_schema(snapshot).model_validate(answer))
    with pytest.raises(LLMError) as exc:
        render_urgent(snapshot, result, datetime.now(UTC))
    assert exc.value.code == "URGENT_INVALID_TEXT"

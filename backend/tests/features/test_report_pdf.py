"""Check the approved package and the scope of its supplementary evidence details."""

from datetime import UTC, date, datetime
from decimal import Decimal
from io import BytesIO

import pytest
from pypdf import PdfReader
from sqlalchemy import text
from test_ai_report import _account, _sample
from test_report_approval import DIRECT, FINAL, FIRST, _api, _decision, _submit, _uid
from test_report_management import CONFIRM, DAILY, MENU, _draft, _save

from app.features.watch_reports import router
from app.features.watch_reports.pdf import render_approved_pdf

LIST = MENU + "/approved"


def _listing(client, user):
    response = client.get(LIST, headers=user)
    assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
    assert not any(key in response.text for key in ("body_markdown", "content_digest", "pdf_participant",
                                                    "revision_id", "approval_request_id", "masked_excerpt"))
    return response.json()["reports"]


def _download(client, user, number, revision):
    name = f"{number}-{revision:03d}"
    response = client.get(f"{MENU}/{number}/pdf", headers=user, params={"revision_no": revision})
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == f'attachment; filename="{name}.pdf"'
    assert "no-store" in response.headers["cache-control"]
    assert response.headers["x-content-type-options"] == "nosniff"
    doc = PdfReader(BytesIO(response.content))
    assert doc.metadata.subject == name
    assert len(doc.pages) >= 3
    pages = [p.extract_text() for p in doc.pages]
    assert all(name in p and "결재 완료" in p for p in pages)
    assert "별첨" in pages[1]
    assert all("인용 근거" not in page for page in pages[:-1])
    assert "인용 근거" in pages[-1]
    assert "저장된 발췌문" in pages[-1] and "근거-1" in pages[-1]
    return pages


def _approve_daily(db, client, make_user, login):
    _draft(db, source="event-19")
    writer = _account(db, make_user, login)
    direct = _account(db, make_user, login, "direct", (FIRST, DIRECT))
    call = _api(client)
    call(writer, {**CONFIRM, "body": "## 요약\n정상 응답 확인 [근거-1]"})
    request = call(writer, _submit(db, "direct"))["requests"][0]["id"]
    call(direct, _decision(request, 1))
    return writer, direct


def test_daily_pdf_direct_approval_and_admin_list_only(db, production, make_user, login):
    path = f"{MENU}/{DAILY}"
    assert production.get(LIST).status_code == 401
    assert production.get(path + "/pdf").status_code == 401
    make_user("pdfadmin", admin=True)
    admin = login("pdfadmin")
    writer, direct = _approve_daily(db, production, make_user, login)
    unrelated = _account(db, make_user, login, "outside", (FIRST, FINAL, DIRECT))
    for user in (writer, direct, admin):
        row, = _listing(production, user)
        assert row["can_download"] and row["can_read"] is (user != admin)
        pages = _download(production, user, DAILY, 1)
        assert "일일 종합 보고서" in pages[0] and "정상 응답 확인" in pages[0]
        assert "event-19" in pages[-1]
        assert "연결된 원본을 찾을 수 없어" in pages[-1]
    assert production.get(path, headers=admin).status_code == 403
    assert production.get(path, headers=writer).json()["report"]["can_download"]
    assert _listing(production, unrelated) == []
    assert production.get(path + "/pdf?actor=author", headers=unrelated).status_code == 403
    assert production.get(path + "/pdf?revision_no=0", headers=admin).status_code == 409
    assert production.get(path + "/pdf?revision_no=1000", headers=admin).status_code == 422
    assert db.scalar(text("SELECT count(*) FROM wn_delivery_batch")) == 0
    results = db.execute(text("""
        SELECT outcome, count(*) FROM audit.sec_audit_log
        WHERE event_name='report.approved_pdf_download' GROUP BY outcome
    """)).all()
    assert dict(results) == {"success": 3, "failure": 2}


def test_pdf_preview_checks_revision_permissions_and_records_separate_audit(db, production, make_user, login):
    _approve_daily(db, production, make_user, login)
    make_user("pdfadmin", admin=True)
    admin = login("pdfadmin")
    other = _account(db, make_user, login, "outside")
    url = f"{MENU}/{DAILY}/pdf?preview=true"
    assert production.get(url).status_code == 401
    assert production.get(url, headers=other).status_code == 403
    assert production.get(url + "&revision_no=0", headers=admin).status_code == 409
    response = production.get(url + "&revision_no=1", headers=admin)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == f'inline; filename="{DAILY}-001.pdf"'
    assert "no-store" in response.headers["cache-control"]
    assert response.headers["x-content-type-options"] == "nosniff"
    preview = PdfReader(BytesIO(response.content))
    assert [page.extract_text() for page in preview.pages] == _download(production, admin, DAILY, 1)
    results = db.execute(text("""
        SELECT event_name, outcome, count(*) FROM audit.sec_audit_log
        WHERE event_name IN ('report.approved_pdf_preview', 'report.approved_pdf_download')
        GROUP BY event_name, outcome
    """)).all()
    assert {(name, outcome): count for name, outcome, count in results} == {
        ("report.approved_pdf_preview", "success"): 1,
        ("report.approved_pdf_preview", "failure"): 2,
        ("report.approved_pdf_download", "success"): 1,
    }


@pytest.mark.parametrize("prefix", ["INF", "SEC"])
def test_resubmission_only_final_approval_line_can_download(db, production, make_user, login, prefix):
    number = prefix + "-20261217-017"
    _, events = _sample(db, number)
    report = "RPT-I-" + number
    _draft(db, report, source=events[-1])
    writer = _account(db, make_user, login)
    former = _account(db, make_user, login, "former", (FIRST,))
    former_final = _account(db, make_user, login, "formerfinal", (FINAL,))
    first = _account(db, make_user, login, "first", (FIRST,))
    second = _account(db, make_user, login, "second", (FINAL,))
    make_user("pdfadmin", admin=True)
    admin = login("pdfadmin")
    url = f"{MENU}/{report}/pdf"
    api = _api(production, report)

    def unavailable():
        assert _listing(production, admin) == []
        for user in (writer, admin):
            assert production.get(url, headers=user).status_code == 404

    unavailable()
    api(writer, CONFIRM)
    unavailable()
    old = api(writer, _submit(db, "former"))["requests"][0]["id"]
    unavailable()
    api(former, _decision(old, 1, "forward", next_approver="second", next_approver_id=_uid(db, "formerfinal")))
    unavailable()
    api(former_final, _decision(old, 2, "reject", reason="이전 판 반려 의견"))
    unavailable()
    api(writer, _save("## 조치와 복구\n복구 근거 확인 [근거-1]", mode="new", previous_request_id=old))
    new = api(writer, _submit(db, "first", 2, old))["requests"][0]["id"]
    api(first, _decision(new, 1, "forward", next_approver="second", next_approver_id=_uid(db, "second")))
    unavailable()
    api(second, _decision(new, 2, reason="승인자 의견"))
    for actor in (former, former_final):
        assert _listing(production, actor) == []
        assert production.get(url, headers=actor).status_code == 403
    for actor in (writer, first, second, admin):
        assert production.get(url + "?revision_no=1", headers=actor).status_code == 409
        pages = _download(production, actor, report, 2)
        assert "복구 근거 확인" in pages[0] and number in pages[0]
        assert not any(t in "".join(pages) for t in ("최초 분석", "이전 판 반려 의견", "승인자 의견"))
        assert str(events[-1]) in pages[-1]
        assert "근거 상세" in pages[-1] and "sample.check" in pages[-1]
        assert "192.0.2.2" not in pages[-1] and "not-for-display" not in pages[-1]
        assert all(str(unrelated) not in pages[-1] for unrelated in events[:-1])


@pytest.mark.parametrize("body_lines, appendix_lines", [(1, 0), (80, 0), (1, 1), (80, 80)])
def test_citations_start_on_next_page_after_body_or_appendix(body_lines, appendix_lines):
    report = {
        "title": "점검", "kind": "daily", "report_date": date(2026, 12, 17),
        "approved_at": datetime(2026, 12, 17, 3, tzinfo=UTC),
        "body_markdown": "본문 확인 [근거-1]\n" * body_lines + "본문 끝",
        "appendix_markdown": "추가 기록\n" * appendix_lines + "별첨 끝" if appendix_lines else None,
    }
    refs = [{"ref_label": "근거-1", "source_id": "example-1", "source_revision": None,
             "masked_excerpt": "저장 요약"}]
    pdf = render_approved_pdf(report, refs, "RPT-D-20261217-001")
    pages = [page.extract_text() for page in PdfReader(BytesIO(pdf)).pages]
    assert ("별첨 끝" if appendix_lines else "본문 끝") in pages[-2]
    assert all("인용 근거" not in page for page in pages[:-1])
    assert "인용 근거" in pages[-1] and "저장 요약" in pages[-1]


def test_pdf_expands_all_citations_and_only_shows_display_fields():
    now = datetime(2026, 12, 17, 3, tzinfo=UTC)
    report = {
        "title": "점검", "kind": "daily", "report_date": date(2026, 12, 17),
        "approved_at": now, "details_at": now, "body_markdown": "요약 [근거-1] [근거-2] [근거-3]",
        "appendix_markdown": None,
    }
    examples = [
        ("incident", {"title": "조회 장애", "status": "resolved", "detected_at": now, "impact_summary": "영향 확인"}),
        ("metric_aggregate", {"metric_name": "http_5xx_rate", "value": Decimal("1.25"), "unit": "%",
                              "numerator": 1, "denominator": 80, "method": "시간별 집계", "status": "available"}),
        ("security_event", {"event_name": "sample.check", "category": "security", "timestamp": now, "level": "INFO"}),
    ]
    refs = [
        {"ref_label": f"근거-{i}", "source_type": kind, "detail": {**detail, "raw": "never-export"},
         "source_id": f"example-{i}", "source_revision": None, "masked_excerpt": f"저장 요약 {i}"}
        for i, (kind, detail) in enumerate(examples, 1)
    ]
    pdf = render_approved_pdf(report, refs, "RPT-D-20261217-001")
    pages = "".join(p.extract_text() for p in PdfReader(BytesIO(pdf)).pages[1:])
    assert pages.count("KST 조회") == 3
    for item in ("조회 장애", "복구 완료", "영향 확인", "5xx 오류율", "1.25%", "1 / 80", "시간별 집계",
                 "sample.check", "보안", "INFO", "12:00 KST"):
        assert item in pages
    assert "never-export" not in pages


def test_only_version_author_not_an_unrelated_submitter(db, production, make_user, login):
    writer, _ = _approve_daily(db, production, make_user, login)
    other = _account(db, make_user, login, "otherauthor")
    # Imported data can have a different report owner and submitter from the signed revision.
    db.execute(text("UPDATE wn_report SET created_by=:other"), {"other": _uid(db, "otherauthor")})
    db.execute(text("UPDATE wn_approval_request SET requested_by=:other"), {"other": _uid(db, "otherauthor")})
    assert _listing(production, writer)[0]["can_download"]
    assert _listing(production, other)[0]["can_read"] and not _listing(production, other)[0]["can_download"]
    assert production.get(f"{MENU}/{DAILY}/pdf", headers=other).status_code == 403
    _download(production, writer, DAILY, 1)


@pytest.mark.parametrize("field", ["title", "body_markdown", "appendix_markdown", "masked_excerpt"])
def test_changed_signed_package_never_exported(db, production, make_user, login, field):
    writer, _ = _approve_daily(db, production, make_user, login)
    if field == "masked_excerpt":
        db.execute(text("UPDATE wn_report_evidence SET masked_excerpt='test change'"))
    else:
        db.execute(text(f"UPDATE wn_report_revision SET {field}='test change' WHERE status='approved'"))
    response = production.get(f"{MENU}/{DAILY}/pdf", headers=writer)
    assert response.status_code == 409 and "test change" not in response.text
    assert "no-store" in response.headers["cache-control"]


def test_render_or_audit_failure_never_returns_pdf(db, production, make_user, login, monkeypatch):
    writer, _ = _approve_daily(db, production, make_user, login)

    def unavailable(*args, **kwargs):
        raise RuntimeError("private content")

    for target, expected in (("render_approved_pdf", 500), ("record_event", 503)):
        with monkeypatch.context() as patch:
            patch.setattr(router, target, unavailable)
            result = production.get(f"{MENU}/{DAILY}/pdf", headers=writer)
        assert result.status_code == expected
        assert "private content" not in result.text and "content-disposition" not in result.headers

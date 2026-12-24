"""Authenticated report menu, immutable 000 and version-specific edits on PostgreSQL."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from test_ai_report import _account, _answer, _sample, model  # noqa: F401
from test_incident_detail import END, URL, _case, _event

from app.audit.models import AuditLog
from app.features.watch_reports import versions

MENU = "/api/watch/reports"
DAILY = "RPT-D-20261217"
BODY = "## 요약\\n최초 분석 [근거-1]"
CONFIRM = {"kind": "confirm", "confirmed": True}


def _draft(db, number=DAILY, owner=None, source=None):
    daily = number.startswith("RPT-D-")
    args = {"number": number, "title": "일일 종합 보고서" if daily else "긴급 최종보", "owner": owner,
            "kind": "daily" if daily else "incident", "stage": None if daily else "final",
            "day": date.fromisoformat(number[6:]) if daily else None, "incident": None if daily else number[6:],
            "body": BODY, "source": source or str(uuid4())}
    args["report"] = db.scalar(text("""
        INSERT INTO wn_report(id, report_no, kind, report_date, incident_id, title, created_by)
        VALUES (gen_random_uuid(),:number,:kind,:day,:incident,:title,:owner) RETURNING id
    """), args)
    args["revision"] = db.scalar(text("""
        INSERT INTO wn_report_revision(id, report_id, revision_no, title, report_stage, status, source_type,
                                       body_markdown, appendix_markdown)
        VALUES (gen_random_uuid(),:report,0,:title,:stage,'draft','ai',:body,'별첨 [근거-1]') RETURNING id
    """), args)
    db.execute(text("""
        INSERT INTO wn_report_evidence(id, revision_id, ref_label, source_system, source_type, source_id, masked_excerpt)
        VALUES (gen_random_uuid(),:revision,'근거-1','wn_log','event',:source,'저장된 발췌문')
    """), args)
    return args["report"]


def _save(body, *, expected=BODY, revision=1, mode="current", **kwargs):
    return {"kind": "save_working_version", "mode": mode, "body": body, "expected_body": expected,
            "revision_no": revision, **kwargs}


def _delete(revision):
    return {"kind": "delete_version", "revision_no": revision}


def test_menu_and_dashboard_match_readable_daily_and_incident_versions(db, production, make_user, login):
    headers = _account(db, make_user, login)
    order = [DAILY, "RPT-D-20261216", "RPT-I-INC-20261217-003", "RPT-I-SEC-20261217-002", "RPT-I-INF-20261216-999"]
    for number in reversed(order):
        _draft(db, number)
    db.execute(text("UPDATE wn_report_revision SET source_type='system' WHERE report_stage='final'"))
    for path in (MENU, MENU + "/" + DAILY, MENU + "/" + DAILY + "/versions"):
        assert production.get(path).status_code == 401
    assert production.post(MENU + "/" + DAILY + "/approval", json=CONFIRM).status_code == 401
    listing = production.get(MENU, headers=headers)
    assert "no-store" in listing.headers["cache-control"]
    rows = listing.json()["reports"]
    assert [r["report_no"] for r in rows] == order
    assert all(r["author_name"] == "시스템" for r in rows)
    assert all("revision_id" not in r and "body_markdown" not in r for r in rows)
    dashboard = production.get("/api/watch/dashboard/reports", headers=headers).json()["reports"]
    assert all("author_name" not in r for r in dashboard)
    assert {r["report_no"] for r in dashboard} == set(order)
    for row in rows:
        result = production.get(MENU + "/" + row["report_no"], headers=headers)
        assert result.status_code == 200 and "no-store" in result.headers["cache-control"]
        assert result.json()["report"]["title"] == row["title"]
        assert result.json()["evidence"][0]["masked_excerpt"] == "저장된 발췌문"
        assert result.json()["evidence"][0]["source_status"] == "not_found"


def test_review_edit_branch_and_withdraw_without_number_reuse(db, production, make_user, login):
    _draft(db)
    headers = _account(db, make_user, login)
    second = _account(db, make_user, login, "anotherauthor")
    path = MENU + "/" + DAILY

    def post(action):
        return production.post(path + "/approval", json=action, headers=headers)

    assert post({"kind": "confirm", "confirmed": False}).status_code == 422
    assert post({**CONFIRM, "body": "수정 [근거-99]"}).status_code == 422
    assert post({**CONFIRM, "body": "근거 누락"}).status_code == 422
    assert post(_delete(0)).status_code == 422
    for _ in range(2):
        assert post(CONFIRM).json()["revision_no"] == 1
    assert production.post(path + "/approval", headers=second, json=CONFIRM).status_code == 403
    assert production.get(path + "/versions", headers=second).status_code == 403
    assert production.get(path, headers=second).status_code == 404
    assert post(_save("위조 [근거-1] 근거-999")).status_code == 422
    first = "첫 수정 [근거-1]"
    assert post(_save(first)).json()["revision_no"] == 1
    assert post(_save("경합 [근거-1]")).status_code == 409
    new = "다음 판 [근거-1]"
    for _ in range(2):
        assert post(_save(new, expected=first, mode="new")).json()["revision_no"] == 2
    assert post(_save("과거 판 [근거-1]", expected=first)).status_code == 409
    history = production.get(path + "/versions", headers=headers).json()["versions"]
    assert [v["body_markdown"] for v in history] == [new, first, BODY]
    assert [v["can_delete"] for v in history] == [True, True, False]
    assert all(v["appendix_markdown"] == "별첨 [근거-1]" and len(v["evidence"]) == 1 for v in history)
    assert post(_delete(2)).json()["revision_no"] == 1
    assert post(_delete(2)).status_code == 409
    assert post(_save(new, expected=first, mode="new")).json()["revision_no"] == 3
    history = production.get(path + "/versions", headers=headers).json()["versions"]
    assert [v["revision_no"] for v in history] == [3, 2, 1, 0]
    assert history[1]["deleted"] and "body_markdown" not in history[1] and "evidence" not in history[1]
    assert db.scalar(text("SELECT body_markdown FROM wn_report_revision WHERE deleted_yn='Y'")) == new
    assert db.scalar(text("SELECT count(*) FROM wn_report_evidence")) == 4
    assert production.get(path, headers=headers).json()["report"]["revision_no"] == 3
    names = list(db.scalars(select(AuditLog.event_name)))
    assert names.count("report.revision.created") == 3 and names.count("report.revision.deleted") == 1
    assert names.count("report.save_working_version") == 1


@pytest.mark.parametrize("prefix", ["INF", "SEC"])
def test_ai_report_to_editor_with_scoped_evidence(db, production, make_user, login, model, prefix):  # noqa: F811
    number = prefix + "-20261217-013"
    case, ids = _sample(db, number)
    headers = _account(db, make_user, login)
    model.responses.append(_answer())
    res = production.post(URL + number + "/final-report", headers=headers)
    path = MENU + "/" + res.json()["report_no"]
    assert production.get(MENU, headers=headers).json()["reports"][0]["author_name"] == "시스템"
    original = production.get(path, headers=headers).json()
    assert original["report"]["incident_info"]["incident_id"] == number
    assert all(e["source_status"] == "available" for e in original["evidence"])
    assert len(original["evidence"]) == 5
    body = original["report"]["body_markdown"]
    first = body + " 담당자 확인 [근거-1]"
    assert production.post(path + "/approval", headers=headers, json={**CONFIRM, "body": first}).status_code == 200
    assert production.get(MENU, headers=headers).json()["reports"][0]["author_name"] == "테스트"
    added = _event(db, case, "audit", "evidence", at=END + timedelta(minutes=5))
    other = _event(db, _case(db, prefix + "-20261217-022"), "audit", "evidence")
    options = production.get(path + "/evidence-options?revision_no=1", headers=headers)
    assert {e["event_id"] for e in options.json()["events"]} == {*ids, added}
    change = _save(first + " 추가 확인 [근거-6]", expected=first,
                   evidence_additions=[{"ref_label": "근거-6", "event_id": other}])
    assert production.post(path + "/approval", headers=headers, json=change).status_code == 422
    change["evidence_additions"][0]["event_id"] = added
    assert production.post(path + "/approval", headers=headers, json=change).status_code == 200
    branch = _save(change["body"], expected=change["body"], mode="new")
    assert production.post(path + "/approval", headers=headers, json=branch).json()["revision_no"] == 2
    second, first, zero = production.get(path + "/versions", headers=headers).json()["versions"]
    assert zero["body_markdown"] == body and zero["evidence"] == original["evidence"]
    for item in (first, second):
        citation = item["evidence"][-1]
        assert citation["added_by_author"] and citation["detail"]["event_id"] == added
    analysis = production.get(path + "/analysis", headers=headers).json()
    assert [row["id"] for row in analysis["original"]["logs"]] == ids
    assert len(analysis["evidence"]) == 5 and analysis["attempts"][0]["status"] == "succeeded"
    assert "system_prompt" not in analysis and "request_text" not in analysis


@pytest.mark.parametrize("status", ["pending", "approved", "rejected"])
def test_submitted_version_protection_and_participant_access(db, production, make_user, login, status):
    _draft(db)
    owner = _account(db, make_user, login)
    reviewer = _account(db, make_user, login, "reviewuser", ("WATCH_REPORT_FIRST",))
    db.execute(text("UPDATE users SET name='일일 작성 담당' WHERE login_id='reportwriter'"))
    make_user("administrator", admin=True)
    path = MENU + "/" + DAILY
    assert production.post(path + "/approval", headers=owner, json=CONFIRM).status_code == 200
    request = db.scalar(text("""
        INSERT INTO wn_approval_request(id,revision_id,requested_by,status,content_digest,hash_scope)
        SELECT gen_random_uuid(),id,created_by,:status,'test','content_only'
        FROM wn_report_revision WHERE revision_no=1 RETURNING id
    """), {"status": status})
    db.execute(text("""
        INSERT INTO wn_approval_step(id,request_id,step_no,approver_id,decision,action,reason_text,decided_at)
        SELECT gen_random_uuid(),:id,1,id,:status,:action,:reason,:at FROM users WHERE login_id='reviewuser'
    """), {"id": request, "status": status, "action": {"approved": "final", "rejected": "reject"}.get(status),
           "reason": "조치 근거 보완" if status == "rejected" else None, "at": END if status != "pending" else None})
    db.execute(text("UPDATE wn_report_revision SET status=:state WHERE revision_no=1"),
               {"state": "approval_pending" if status == "pending" else status})
    for action in [_save(BODY + " 수정"), _delete(1), CONFIRM]:
        assert production.post(path + "/approval", headers=owner, json=action).status_code in (403, 409)
    assert production.post(path + "/approval", headers=reviewer, json=_delete(1)).status_code == 403
    history = production.get(path + "/versions", headers=reviewer).json()["versions"]
    assert len(history) == 1 and history[0]["revision_no"] == 1 and not history[0]["can_delete"]
    [listed] = production.get(MENU, headers=reviewer).json()["reports"]
    assert listed["author_name"] == "일일 작성 담당"
    if status == "approved":
        admin = login("administrator")
        assert production.get(path, headers=admin).status_code == 403
        assert production.get(MENU, headers=admin).json()["reports"] == []
        assert production.get(path, headers=reviewer).json()["report"]["status"] == status
    if status == "rejected":
        corrected = _save(BODY + " 수정", mode="new", previous_request_id=str(request))
        assert production.post(path + "/approval", headers=owner, json=corrected).json()["revision_no"] == 2
        rows = production.get(path + "/versions", headers=owner).json()["versions"]
        assert [v.get("rejection_reason") for v in rows] == [None, "조치 근거 보완", None]
        assert production.get(path, headers=reviewer).json()["report"]["revision_no"] == 1


def test_failed_audit_rolls_back_version_and_evidence(db, production, make_user, login, monkeypatch):
    _draft(db)
    headers = _account(db, make_user, login)

    def unavailable(*args, **kwargs):
        raise RuntimeError("unavailable")

    monkeypatch.setattr(versions, "record_event", unavailable)
    assert production.post(MENU + "/" + DAILY + "/approval", headers=headers, json=CONFIRM).status_code == 503
    assert db.scalar(text("SELECT count(*) FROM wn_report_revision")) == 1
    assert db.scalar(text("SELECT count(*) FROM wn_report_evidence")) == 1


def test_daily_evidence_scope_uses_kst_and_source_receipt_time(db, production, make_user, login):
    # A log received by 08:30 KST may be copied into the service DB later.
    start = datetime(2026, 12, 16, 15, tzinfo=UTC)
    end = start + timedelta(days=1)
    cutoff = end + timedelta(hours=8, minutes=30)
    case = _case(db, "INF-20261217-020")

    def event(at, received):
        key = _event(db, case, "application", "evidence", at=at)
        db.execute(text("""
            UPDATE wn_log.inf_service_event SET event_received_at=:received,collected_at=:copied
            WHERE event_id=CAST(:event AS uuid)
        """), {"received": received, "copied": cutoff + timedelta(minutes=2), "event": key})
        return key

    first = event(start, start)
    last = event(end - timedelta(microseconds=1), cutoff)
    event(start - timedelta(microseconds=1), start)
    event(end, end)
    late = event(end - timedelta(seconds=1), cutoff + timedelta(seconds=1))
    _draft(db, source=first)
    headers = _account(db, make_user, login)
    path = MENU + "/" + DAILY
    assert production.post(path + "/approval", headers=headers, json=CONFIRM).status_code == 200
    options = production.get(path + "/evidence-options?revision_no=1", headers=headers).json()["events"]
    assert [item["event_id"] for item in options] == [first, last]
    action = _save(BODY + " 추가 [근거-2]", evidence_additions=[{"event_id": late, "ref_label": "근거-2"}])
    assert production.post(path + "/approval", headers=headers, json=action).status_code == 422
    action["evidence_additions"][0]["event_id"] = last
    assert production.post(path + "/approval", headers=headers, json=action).status_code == 200
    refs = production.get(path, headers=headers).json()["evidence"]
    assert [item["detail"]["event_id"] for item in refs] == [first, last]
    assert refs[1]["added_by_author"]


def test_withdraw_last_human_version_preserves_author_and_original(db, production, make_user, login):
    _draft(db)
    owner = _account(db, make_user, login)
    other = _account(db, make_user, login, "anotherauthor")
    path = MENU + "/" + DAILY
    assert production.post(path + "/approval", headers=owner, json=CONFIRM).json()["revision_no"] == 1
    assert production.post(path + "/approval", headers=owner, json=_delete(1)).json()["revision_no"] == 0
    assert production.get(path, headers=other).status_code == 404
    assert production.post(path + "/approval", headers=other, json=CONFIRM).status_code == 403
    assert production.get(path, headers=owner).json()["report"]["body_markdown"] == BODY
    assert production.post(path + "/approval", headers=owner, json=CONFIRM).json()["revision_no"] == 2
    history = production.get(path + "/versions", headers=owner).json()["versions"]
    assert history[1]["deleted"] and history[2]["revision_no"] == 0

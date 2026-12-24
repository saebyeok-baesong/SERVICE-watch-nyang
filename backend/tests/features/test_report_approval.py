"""Report approvals through the authenticated API with genuine database roles."""

import pytest
from sqlalchemy import select, text
from test_ai_report import _account, _sample
from test_report_management import BODY, CONFIRM, DAILY, MENU, _delete, _draft, _save

from app.audit.models import AuditLog
from app.features.watch_reports import approval

AUTHOR = "WATCH_REPORT_AUTHOR"
FIRST = "WATCH_REPORT_FIRST"
DIRECT = "WATCH_REPORT_FIRST_FINALIZE"
FINAL = "WATCH_REPORT_FINAL"


def _uid(db, name):
    return db.scalar(text("SELECT id FROM users WHERE login_id=:name"), {"name": name})


def _submit(db, name, revision=1, previous=None):
    return {"kind": "submit", "approver": "first", "approver_id": _uid(db, name),
            "revision_no": revision, "previous_request_id": previous}


def _decision(request, step, action="approve", **details):
    return {"kind": "decision", "request_id": request, "action": action,
            "step_no": step, "reviewed": True, **details}


def _api(client, number=DAILY):
    path = MENU + "/" + number + "/approval"

    def call(user, action=None, *, status=200):
        if action is None:
            response = client.get(path, headers=user)
        else:
            response = client.post(path, headers=user, json=action)
        assert response.status_code == status, response.text
        if status == 200:
            assert "no-store" in response.headers["cache-control"]
        return response.json()

    return call


def _events(db):
    return sorted(db.scalars(select(AuditLog.event_name).where(AuditLog.event_name.in_(
        ["report.submit", "report.forward", "report.approve", "report.reject"]
    ))))


def test_daily_direct_approval_assignment_and_retry(db, production, make_user, login):
    _draft(db)
    owner = _account(db, make_user, login, "owner", (AUTHOR, FIRST, FINAL, DIRECT))
    direct = _account(db, make_user, login, "direct", (FIRST, DIRECT))
    other = _account(db, make_user, login, "other", (FIRST, DIRECT))
    _account(db, make_user, login, "supplement", (DIRECT,))
    api = _api(production)
    api({}, status=401)
    assert not api(owner)["can_submit"]
    api(owner, _submit(db, "direct", 0), status=422)
    api(owner, CONFIRM)
    assert {u["id"] for u in api(owner)["candidates"]} == {_uid(db, "direct"), _uid(db, "other")}
    api(owner, _submit(db, "owner"), status=409)
    api(owner, {**_submit(db, "direct"), "actor": "author"}, status=422)
    for _ in range(2):
        history = api(owner, _submit(db, "direct"))["requests"]
        assert len(history) == 1 and history[0]["status"] == "pending"
    request = history[0]["id"]
    api(owner, _submit(db, "other"), status=409)
    api(owner, _save(BODY + " 변경"), status=409)
    api(owner, _delete(1), status=409)
    api(other, status=403)
    api(other, _decision(request, 1), status=403)
    api(owner, _decision(request, 1), status=403)
    assert api(direct)["first_stage_review"] == {"can_finalize": True}
    assert api(direct)["candidates"] == []
    api(direct, _decision(request, 1, reviewed=False), status=422)
    api(direct, _decision(request, 1, "reject", reason="   "), status=422)
    for _ in range(2):
        result = api(direct, _decision(request, 1))
        assert result["latest_revision"] == {"revision_no": 1, "status": "approved"}
        assert [step["action"] for step in result["requests"][0]["steps"]] == ["final"]
    api(direct, _decision(request, 1, "reject", reason="늦은 반려"), status=409)
    assert _events(db) == ["report.approve", "report.submit"]
    assert db.scalar(text("SELECT count(*) FROM wn_delivery_batch")) == 0


@pytest.mark.parametrize("domain", ["SEC", "INF"])
def test_second_rejection_then_resubmit_to_first_and_finish(db, production, make_user, login, domain):
    number = domain + "-20261217-955"
    _, events = _sample(db, number)
    report = "RPT-I-" + number
    _draft(db, report, source=events[-1])
    owner = _account(db, make_user, login, "owner", (AUTHOR, FINAL))
    first = _account(db, make_user, login, "first", (FIRST, FINAL))
    second = _account(db, make_user, login, "second", (FINAL,))
    _account(db, make_user, login, "direct", (FIRST, DIRECT))
    api = _api(production, report)
    api(owner, CONFIRM)
    prior = None
    for revision in (1, 2):
        state = api(owner, _submit(db, "first", revision, prior))
        request = state["requests"][0]
        assert request["previous_request_id"] == prior and request["revision_no"] == revision
        assert [step["step_no"] for step in request["steps"]] == [1]
        dashboard = production.get("/api/watch/dashboard/reports", headers=first).json()["reports"][0]
        assert dashboard["pending_step"] == 1 and dashboard["my_task"] == "approve"
        assert dashboard["resubmitted"] is (revision == 2)
        current = request["id"]
        assert api(first)["first_stage_review"] == {"can_finalize": False}
        assert [u["id"] for u in api(first)["candidates"]] == [_uid(db, "second")]
        api(first, _decision(current, 1), status=403)
        forward = _decision(current, 1, "forward", next_approver="second", next_approver_id=_uid(db, "second"))
        for invalid in ("owner", "first", "direct"):
            api(first, {**forward, "next_approver_id": _uid(db, invalid)}, status=409)
        for _ in range(2):
            assert len(api(first, forward)["requests"][0]["steps"]) == 2
        assert api(second)["second_stage_review"]
        api(second, _decision(current, 2, "forward", next_approver="second"), status=422)
        if revision == 1:
            api(second, _decision(current, 2, "reject", reason=" "), status=422)
            api(second, _decision(current, 2, "reject", reason="복구 근거 보완"))
            prior = current
            assert api(owner)["correction_request_id"] == prior
            api(owner, _save(BODY, mode="new", previous_request_id=prior), status=422)
            correction = _save(BODY + " 복구 확인", mode="new", previous_request_id=prior)
            assert api(owner, correction)["revision_no"] == 2
            api(owner, _submit(db, "first", 2), status=409)
        else:
            api(second, _decision(current, 2, reason="복구 확인"))
    for user in (owner, first, second):
        new, old = api(user)["requests"]
        assert new["status"] == "approved" and old["status"] == "rejected"
        assert [s["action"] for s in new["steps"]] == ["next", "final"]
        assert old["steps"][-1]["reason_text"] == "복구 근거 보완"
        detail = production.get(MENU + "/" + report, headers=user).json()
        assert detail["report"]["revision_no"] == 2 and len(detail["evidence"]) == 1
    history = production.get(MENU + "/" + report + "/versions", headers=owner).json()["versions"]
    assert [v["body_markdown"] for v in history] == [BODY + " 복구 확인", BODY, BODY]
    assert [v.get("rejection_reason") for v in history] == [None, "복구 근거 보완", None]
    assert _events(db) == ["report.approve", "report.forward", "report.forward", "report.reject",
                           "report.submit", "report.submit"]


def test_missing_assignment_recovery_and_revocation(db, production, make_user, login):
    number = "INF-20261217-011"
    report = "RPT-I-" + number
    _draft(db, report)
    owner = _account(db, make_user, login)
    api = _api(production, report)
    api(owner, CONFIRM)
    assert api(owner)["candidates"] == []
    assert api(owner, _submit(db, "missing"), status=409)["detail"] == "결재자 배정 필요"
    first = _account(db, make_user, login, "first", (FIRST,))
    assert "복구 확인" in api(owner, _submit(db, "first"), status=409)["detail"]
    _sample(db, number)
    request = api(owner, _submit(db, "first"))["requests"][0]["id"]
    api(first, _decision(request, 1, "forward", next_approver="second"), status=409)
    make_user("administrator", admin=True)
    removed = production.put(
        f"/api/watch/settings/people/{_uid(db, 'first')}/roles", headers=login("administrator"),
        json={"expected_roles": [FIRST], "roles": []},
    )
    assert removed.status_code == 200
    api(first, _decision(request, 1, "reject", reason="사유"), status=403)
    assert production.get("/api/watch/dashboard/reports", headers=first).json()["reports"][0]["my_task"] is None
    assert api(owner)["requests"][0]["status"] == "pending"


def test_submission_is_atomic_and_decisions_check_frozen_evidence(db, production, make_user, login, monkeypatch):
    _draft(db)
    owner = _account(db, make_user, login)
    first = _account(db, make_user, login, "first", (FIRST, DIRECT))
    api = _api(production)
    api(owner, CONFIRM)

    def unavailable(*args, **kwargs):
        raise RuntimeError("unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(approval, "audit_revision", unavailable)
        api(owner, _submit(db, "first"), status=503)
    assert api(owner)["can_submit"] and api(owner)["requests"] == []
    request = api(owner, _submit(db, "first"))["requests"][0]["id"]
    db.execute(text("UPDATE wn_report_evidence SET masked_excerpt='changed'"))
    api(first, _decision(request, 1), status=409)
    db.execute(text("UPDATE wn_report_evidence SET masked_excerpt='저장된 발췌문'"))
    result = api(first, _decision(request, 1, "reject", reason="본문 보완"))
    assert result["requests"][0]["status"] == "rejected"
    assert _events(db) == ["report.reject", "report.submit"]


def test_stale_session_cannot_use_revoked_direct_grant(db, production, make_user, login):
    _draft(db)
    owner = _account(db, make_user, login)
    first = _account(db, make_user, login, "first", (FIRST, DIRECT))
    api = _api(production)
    api(owner, CONFIRM)
    request = api(owner, _submit(db, "first"))["requests"][0]["id"]
    db.execute(text("""
        DELETE FROM user_roles WHERE user_id=:id AND role_id=(SELECT id FROM roles WHERE code=:code)
    """), {"id": _uid(db, "first"), "code": DIRECT})
    api(first, _decision(request, 1), status=403)
    assert api(owner)["requests"][0]["status"] == "pending"

"""Admin audit history, using the actual report and account APIs on the test database."""

from datetime import UTC, datetime

from sqlalchemy import text
from test_ai_report import _account, _answer, _sample, model  # noqa: F401
from test_incident_detail import URL
from test_report_approval import DIRECT, FINAL, FIRST, _api, _decision, _submit, _uid
from test_report_management import BODY, CONFIRM, DAILY, _delete, _draft, _save

from app.audit import service
from app.core.config import settings
from app.features.watch_demo.permission_guide import WATCH_ROLE_CODES

AUDIT = "/api/watch/settings/audit"
PEOPLE = "/api/watch/settings/people"


def _admin(make_user, login):
    make_user("auditadmin", admin=True)
    return login("auditadmin")


def _history(client, admin, **filters):
    response = client.get(AUDIT, headers=admin, params=filters)
    assert response.status_code == 200, response.text
    assert "no-store" in response.headers["cache-control"]
    assert not any(key in response.text for key in (
        "actor_ref", "resource_ref", "payload", "content_digest", "계정별정보",
        "결재의견원문", "근거-1", "저장된 발췌문", "masked_excerpt", "body_markdown",
    ))
    assert set(response.json()["role_names"]) == WATCH_ROLE_CODES
    return response.json()


def test_only_admin_can_read_and_invalid_filters_are_rejected(production, make_user, login):
    admin = _admin(make_user, login)
    make_user("auditviewer")
    assert production.get(AUDIT).status_code == 401
    assert production.get(AUDIT, headers=login("auditviewer")).status_code == 403
    for params in ({"start": "2026-12-02", "end": "2026-12-01"}, {"end": "9999-12-31"},
                   {"size": 101}, {"page": 0}, {"q": "X" * 101}, {"action": "unknown"}, {"group": "other"}):
        assert production.get(AUDIT, headers=admin, params=params).status_code == 422
    assert _history(production, admin)["items"] == []


def test_revision_creation_withdrawal_and_direct_approval(db, production, make_user, login):
    admin = _admin(make_user, login)
    author = _account(db, make_user, login)
    first = _account(db, make_user, login, "direct", (FIRST, DIRECT))
    _draft(db)
    api = _api(production)
    api(author, CONFIRM)
    api(author, _save(BODY + " 변경"))
    api(author, _delete(1))
    api(author, _delete(1), status=409)
    api(author, CONFIRM)
    request = api(author, _submit(db, "direct", 2))["requests"][0]["id"]
    for _ in range(2):
        api(first, _decision(request, 1, reason="결재의견원문"))
    before = db.scalar(text("SELECT count(*) FROM audit.sec_audit_log"))
    page = _history(production, admin, q=DAILY.lower())
    assert page["total"] == 6
    rows = page["items"]
    assert [(r["action"], r["revision_no"]) for r in rows] == [
        ("approve", 2), ("submit", 2), ("create", 2), ("delete", 1), ("create", 1), ("draft", 0),
    ]
    assert rows[0]["step_no"] == 1 and rows[0]["actor"] == "direct"
    assert rows[-1]["audit_no"] is None
    assert len({r["audit_no"] for r in rows[:-1]}) == 5
    assert all(r["audit_no"].startswith("AUD-WN-") for r in rows[:-1])
    assert _history(production, admin, action="delete", q="REPORTWRITER")["items"] == [rows[3]]
    assert _history(production, admin, group="revision", action="approve")["total"] == 0
    assert db.scalar(text("SELECT count(*) FROM audit.sec_audit_log")) == before


def test_second_rejection_resubmission_and_final_approval(db, production, make_user, login):
    admin = _admin(make_user, login)
    author = _account(db, make_user, login)
    first = _account(db, make_user, login, "first", (FIRST,))
    second = _account(db, make_user, login, "second", (FINAL,))
    _draft(db)
    api = _api(production)
    api(author, CONFIRM)
    prior = None
    for revision in (1, 2):
        request = api(author, _submit(db, "first", revision, prior))["requests"][0]["id"]
        api(first, _decision(request, 1, "forward", next_approver="second", next_approver_id=_uid(db, "second")))
        if revision == 1:
            api(second, _decision(request, 2, "reject", reason="결재의견원문"))
            api(author, _save(BODY + " 보완", mode="new", previous_request_id=request))
            prior = request
        else:
            api(second, _decision(request, 2))
    page = _history(production, admin, group="approval")
    assert page["total"] == 6
    rows = page["items"]
    assert [r["action"] for r in rows] == ["approve", "forward", "resubmit", "reject", "forward", "submit"]
    assert all(r["audit_no"] for r in rows)
    assert rows[3]["step_no"] == 2 and rows[3]["revision_no"] == 1
    assert rows[0]["step_no"] == 2 and rows[0]["revision_no"] == 2
    assert _history(production, admin, action="reject")["items"] == [rows[3]]
    assert _history(production, admin, q="second")["items"] == [rows[0], rows[3]]
    for n in range(1, 5):
        chunk = _history(production, admin, group="approval", size=2, page=n)
        assert chunk["total"] == 6 and chunk["items"] == rows[2*n-2:2*n]


def test_generated_draft_keeps_its_real_audit_number(db, production, model, make_user, login):  # noqa: F811
    admin = _admin(make_user, login)
    author = _account(db, make_user, login)
    number = "SEC-20261217-004"
    _sample(db, number)
    model.responses.append(_answer())
    assert production.post(URL + number + "/final-report", headers=author).status_code == 200
    draft, = _history(production, admin, group="revision", q=number)["items"]
    assert draft["actor"] == "reportwriter" and draft["action"] == "draft"
    assert draft["revision_no"] == 0 and draft["audit_no"]


def test_role_scope_combined_change_and_kst_midnight(db, production, make_user, login, monkeypatch):
    admin = _admin(make_user, login)
    member = make_user("caseuser")
    url = f"{PEOPLE}/{member.id}/roles"
    actor = _uid(db, "auditadmin")

    def event(**options):
        service.record_event(db, event_name="access.role_changed", category="audit", actor_user_id=actor,
                             resource_type="user", resource_id=str(member.id),
                             detail_meta={"added": ["MASTER"], "private": "계정별정보"}, **options)

    for field in ("app_env", "audit_tenant_id"):
        with monkeypatch.context() as patch:
            patch.setattr(settings, field, "other")
            event()
    event(outcome="failure")
    common = f"/api/users/{member.id}/roles"
    assert production.put(common, headers=admin, json={"roles": ["VIEWER", "WRITER"]}).status_code == 200
    assert _history(production, admin)["total"] == 0

    class Midnight(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 21, 15, 0, tzinfo=UTC)

    monkeypatch.setattr(service, "datetime", Midnight)
    # Changing a hidden role in the member editor must not leak into either role list.
    assert production.put(common, headers=admin, json={"roles": ["VIEWER", FIRST]}).status_code == 200
    for old, new in [([FIRST], [FIRST]), ([FIRST], [FINAL]), ([FINAL], [])]:
        result = production.put(url, headers=admin, json={"expected_roles": old, "roles": new})
        assert result.status_code == 200
    page = _history(production, admin, group="role", q="CASEUSER", start="2026-12-22", end="2026-12-22")
    assert page["total"] == 3
    revoke, both, grant = page["items"]
    assert all(r["audit_no"].startswith("AUD-WN-20261222-") and r["actor"] == "auditadmin" for r in page["items"])
    assert grant["added"] == [FIRST] and grant["removed"] == []
    assert both["added"] == [FINAL] and both["removed"] == [FIRST]
    assert revoke["added"] == [] and revoke["removed"] == [FINAL]
    assert _history(production, admin, action="grant")["items"] == [both, grant]
    assert _history(production, admin, action="revoke")["items"] == [revoke, both]
    assert _history(production, admin, end="2026-12-21")["total"] == 0
    assert _history(production, admin, start="2026-12-23")["total"] == 0
    assert production.get(PEOPLE + "/history", headers=admin).json()["total"] == 3

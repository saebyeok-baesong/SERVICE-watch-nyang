import pytest
from fastapi import FastAPI
from sqlalchemy import select

from app.audit.models import AuditLog
from app.audit.service import hmac_ref, record_event
from app.core.exceptions import ForbiddenError
from app.core.principal import Principal
from app.features.watch_demo.log_roles import authorized_log_area
from app.features.watch_demo.report_roles import REPORT_ROLES

PATH = "/api/watch/settings/people"


def test_member_editor_preserves_all_six_watch_roles(db, client, make_user, login):
    make_user("membersadmin", admin=True)
    member = make_user("membersuser")
    admin = login("membersadmin")
    url = f"/api/users/{member.id}/roles"
    watch = {"WATCH_SECURITY", "WATCH_INFRA", "WATCH_REPORT_AUTHOR", "WATCH_REPORT_FIRST",
             "WATCH_REPORT_FINAL", "WATCH_REPORT_FIRST_FINALIZE"}
    # 멤버 관리 화면을 연 뒤 전용 권한이 추가된 경우에도 저장 시점의 권한을 유지한다.
    assert client.put(url, headers=admin, json={"roles": ["VIEWER", *sorted(watch)]}).status_code == 200
    for basic in (["VIEWER", "WRITER"], ["VIEWER"]):
        response = client.put(url, headers=admin, json={"roles": basic, "common_only": True})
        assert response.status_code == 200
        assert {role["name"] for role in response.json()["roles"]} == watch | set(basic)
    invalid = {"roles": ["VIEWER", "WATCH_SECURITY"], "common_only": True}
    assert client.put(url, headers=admin, json=invalid).status_code == 422
    history = client.get(f"{PATH}/history", headers=admin).json()
    assert history["total"] == 1
    assert set(history["items"][0]["added"]) == watch
    assert len(db.scalars(select(AuditLog).where(AuditLog.event_name == "access.role_changed")).all()) == 3


def test_people_only_edits_seven_roles_and_preserves_hidden_changes(client, make_user, login):
    make_user("scopedadmin", admin=True)
    member = make_user("scopedmember")
    admin = login("scopedadmin")
    member_path = f"/api/users/{member.id}/roles"
    watch_path = f"{PATH}/{member.id}/roles"
    roles = client.get("/api/users/roles", headers=admin).json()
    assert len(roles) == 10
    hidden = {"OWNER", "VIEWER", "WRITER"}
    for role in roles:
        if role["name"] in hidden:
            assert client.get(PATH, headers=admin, params={"role_id": role["id"]}).status_code == 422
    expected = {role["name"] for role in roles} - hidden
    assert len(expected) == 7 and "MASTER" in expected
    for endpoint in (PATH, f"{PATH}/permissions"):
        options = client.get(endpoint, headers=admin).json()["roles"]
        assert {item["code"] for item in options} == expected
        assert next(item["name"] for item in options if item["code"] == "MASTER") == "와치냥 관리자"

    # 편집 도중 멤버 관리에서 변경된 공통 역할을 덮어쓰지 않는다.
    common = {"roles": sorted(hidden), "common_only": True}
    assert client.put(member_path, headers=admin, json=common).status_code == 200
    change = {"expected_roles": [], "roles": ["WATCH_REPORT_FIRST"]}
    assert client.put(watch_path, headers=admin, json=change).json()["role_codes"] == ["WATCH_REPORT_FIRST"]
    assert {r["name"] for r in client.get(f"/api/users/{member.id}", headers=admin).json()["roles"]} == (
        hidden | {"WATCH_REPORT_FIRST"}
    )
    clear = {"expected_roles": ["WATCH_REPORT_FIRST"], "roles": []}
    assert client.put(watch_path, headers=admin, json=clear).json()["role_codes"] == []
    assert {r["name"] for r in client.get(f"/api/users/{member.id}", headers=admin).json()["roles"]} == hidden
    for code in hidden:
        assert client.put(watch_path, headers=admin, json={**change, "roles": [code]}).status_code == 422
    history = client.get(f"{PATH}/history", headers=admin, params={"size": 1, "page": 2}).json()
    assert history["total"] == 2
    assert history["items"][0]["added"] == ["WATCH_REPORT_FIRST"]


@pytest.mark.parametrize("environment", ["local", "production"])
def test_people_route_scope(monkeypatch, environment):
    from app.api import create_api_router
    from app.core.config import settings

    monkeypatch.setattr(settings, "app_env", environment)
    app = FastAPI()
    app.include_router(create_api_router(), prefix="/api")
    paths = app.openapi()["paths"]
    assert PATH in paths
    assert ("/api/watch-demo/settings/people" in paths) == (environment == "local")


def test_role_change_rolls_back_if_audit_fails(db, make_user, monkeypatch):
    from app.audit import service as audit
    from app.auth import service as auth

    admin = make_user("auditadmin", admin=True)
    member = make_user("auditmember")

    def unavailable(*args, **kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(audit, "record_event", unavailable)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        auth.update_roles(db, admin, member.id, ["WATCH_SECURITY"], commit=False)
    db.expire_all()
    assert member.role_codes == ["VIEWER"]


def test_account_admin_changes_are_in_people_history(client, make_user, login):
    make_user("roleadmin", admin=True)
    member = make_user("rolemember")
    admin = login("roleadmin")
    for _ in range(2):
        response = client.put(f"/api/users/{member.id}/roles", headers=admin, json={"roles": ["VIEWER", "WATCH_INFRA"]})
        assert response.status_code == 200
    history = client.get(f"{PATH}/history", headers=admin).json()
    assert history["total"] == 1
    assert history["items"][0]["added"] == ["WATCH_INFRA"]


def test_admin_people_dynamic_roles_and_audited_changes(db, client, make_user, login):
    admin = make_user("rolesadmin", admin=True)
    member = make_user("rolesuser", name="권한 실습")
    other = make_user("rolesother")
    headers = login("rolesadmin")
    user_headers = login("rolesuser")
    url = f"{PATH}/{member.id}/roles"
    grant = {"expected_roles": [], "roles": ["WATCH_REPORT_FIRST", "WATCH_INFRA"]}

    assert client.get(PATH).status_code == 401
    assert client.get(PATH, headers=user_headers).status_code == 403
    assert client.put(url, json=grant).status_code == 401
    assert client.put(url, headers=user_headers, json=grant).status_code == 403
    assert client.put(f"{PATH}/{admin.id}/roles", headers=headers,
                      json={"roles": ["VIEWER"], "expected_roles": ["MASTER"]}).status_code == 400
    for invalid in ({"roles": ["VIEWER"]}, {"roles": ["UNKNOWN"]}, {"actor": "admin"}):
        assert client.put(url, headers=headers, json={**grant, **invalid}).status_code == 422
    assert client.put(url, headers=headers, json={"roles": ["MASTER"]}).status_code == 422

    page = client.get(PATH, headers=headers, params={"q": "실습", "size": 1})
    assert "no-store" in page.headers["cache-control"]
    listed = page.json()
    assert listed["total"] == 1
    assert listed["items"] == [{"id": member.id, "login_id": "rolesuser", "name": "권한 실습",
                                "is_active": True, "withdrawn": False, "role_codes": [], "can_clear_roles": True}]
    assert len(listed["roles"]) == 7
    first = next(r for r in listed["roles"] if r["code"] == "WATCH_REPORT_FIRST")
    assert first["name"] == REPORT_ROLES["first"][1]
    assert client.put(url, headers=headers, json=grant).json()["role_codes"] == sorted(grant["roles"])
    users = client.get(PATH, headers=headers, params={"role_id": first["id"]}).json()
    assert [item["login_id"] for item in users["items"]] == ["rolesuser"]
    assert users["items"][0]["role_codes"] == sorted(grant["roles"])
    me = client.get("/api/users/me", headers=user_headers).json()
    assert {r["name"] for r in me["roles"]} == set(grant["roles"]) | {"VIEWER"}

    stale = client.put(url, headers=headers, json={"expected_roles": [], "roles": ["WATCH_SECURITY"]})
    assert stale.status_code == 409 and stale.json()["code"] == "ROLES_CHANGED"
    unchanged = client.put(url, headers=headers, json={"expected_roles": grant["roles"], "roles": grant["roles"]})
    assert unchanged.status_code == 200
    revoke = {"expected_roles": grant["roles"], "roles": ["WATCH_INFRA"]}
    assert client.put(url, headers=headers, json=revoke).json()["role_codes"] == ["WATCH_INFRA"]
    me = client.get("/api/users/me", headers=user_headers).json()
    assert {r["name"] for r in me["roles"]} == set(revoke["roles"]) | {"VIEWER"}
    assert client.get(PATH, headers=headers, params={"role_id": first["id"]}).json()["total"] == 0
    assert other.role_codes == ["VIEWER"] and admin.role_codes == ["MASTER"]
    audit = db.scalars(select(AuditLog).where(AuditLog.event_name == "access.role_changed",
                                               AuditLog.resource_ref == hmac_ref("res", f"user:{member.id}"))
                       .order_by(AuditLog.seq)).all()
    assert [event.payload["meta"] for event in audit] == [
        {"added": ["WATCH_INFRA", "WATCH_REPORT_FIRST"], "removed": []},
        {"added": [], "removed": ["WATCH_REPORT_FIRST"]},
    ]
    assert all(event.actor_ref == hmac_ref("usr", str(admin.id)) for event in audit)
    history = client.get(f"{PATH}/history", headers=headers).json()
    assert history["total"] == 2
    latest, older = history["items"]
    assert latest["account"] == "rolesuser" and latest["changed_by"] == "rolesadmin"
    assert latest["removed"] == ["WATCH_REPORT_FIRST"] and not latest["added"]
    assert older["added"] == ["WATCH_INFRA", "WATCH_REPORT_FIRST"] and not older["removed"]
    assert not latest["initial"] and latest["seq"] > older["seq"]
    assert client.get(f"{PATH}/history?size=1&page=2", headers=headers).json() == {"items": [older], "total": 2}
    guide = client.get(f"{PATH}/permissions", headers=headers).json()
    counts = {role["code"]: role["account_count"] for role in guide["roles"]}
    assert len(counts) == 7 and counts["WATCH_REPORT_FIRST"] == 0 and counts["WATCH_INFRA"] == 1
    assert counts["WATCH_REPORT_FIRST_FINALIZE"] == 0
    assert all(role["label"] and role["description"] for role in guide["roles"])
    tasks = {row["task"]: row for row in guide["tasks"]}
    for area, task in (("security", "보안 로그·사건 조회"), ("infrastructure", "인프라 로그·장애 조회")):
        for role in counts:
            try:
                authorized_log_area(Principal(user_id=1, roles=frozenset([role])), area)
            except ForbiddenError:
                assert role not in tasks[task]["allowed"]
            else:
                assert role in tasks[task]["allowed"]
    assert set(tasks["1차 전결"]["conditional"]) == {"WATCH_REPORT_FIRST", "WATCH_REPORT_FIRST_FINALIZE"}
    assert tasks["2차 최종 승인"]["conditional"] == ["WATCH_REPORT_FINAL"]
    assert "1차 전결권" in tasks["1차 전결"]["rule"]
    assert "1·2차" in tasks["반려"]["rule"]
    assert not any("955" in task["rule"] or "957" in task["rule"] for task in tasks.values())
    assert tasks["상신·재상신"]["conditional"] == ["WATCH_REPORT_AUTHOR"]
    assert tasks["권한 추가·회수"]["conditional"] == ["MASTER"]
    assert set(tasks["결재 완료본 열람"]["conditional"]) == set(counts)
    assert not tasks["결재 완료본 열람"]["allowed"]
    assert tasks["최종 승인본 PDF 다운로드"]["allowed"] == ["MASTER"]
    assert set(tasks["최종 승인본 PDF 다운로드"]["conditional"]) == set(counts) - {"MASTER"}
    assert all(not (set(task["allowed"]) & set(task["conditional"])) for task in tasks.values())


def test_guide_and_history_require_admin_and_display_initial_grants(db, client, make_user, login):
    make_user("settingmaster", admin=True)
    other = make_user("settingviewer")
    admin = login("settingmaster")
    viewer = login("settingviewer")
    for suffix in ("/history", "/permissions"):
        assert client.get(PATH + suffix).status_code == 401
        assert client.get(PATH + suffix, headers=viewer).status_code == 403
        assert "no-store" in client.get(PATH + suffix, headers=admin).headers["cache-control"]
    assert client.get(PATH + "/history", headers=admin).json() == {"items": [], "total": 0}
    record_event(db, event_name="report.local_role_granted", category="audit", resource_type="user",
                 resource_id=str(other.id), detail_meta={"role": "WATCH_REPORT_FIRST", "internal": "private-data"})
    record_event(db, event_name="access.role_changed", category="audit", resource_type="user",
                 resource_id=str(other.id), outcome="failure", detail_meta={"added": ["MASTER"]})
    response = client.get(PATH + "/history", headers=admin)
    assert response.json()["total"] == 1
    change = response.json()["items"][0]
    assert change["initial"] and change["account"] == "settingviewer" and change["changed_by"] is None
    assert change["added"] == ["WATCH_REPORT_FIRST"] and change["removed"] == []
    assert not any(key in response.text for key in ("private-data", "actor_ref", "resource_ref", "payload"))
    assert client.get(PATH + "/history?size=0", headers=admin).status_code == 422
    assert client.get(PATH + "/history?page=0", headers=admin).status_code == 422


def test_settings_revocation_on_existing_session_and_withdrawal(client, make_user, login):
    make_user("settingsadmin", admin=True)
    target = make_user("testadmin", admin=True)
    actor = login("settingsadmin")
    other = login("testadmin")
    assert client.get(PATH, headers=other).status_code == 200
    url = f"{PATH}/{target.id}/roles"
    assert client.put(url, headers=actor, json={"expected_roles": ["MASTER"], "roles": []}).status_code == 422
    assert client.put(url, headers=actor, json={"expected_roles": ["MASTER"], "roles": ["WATCH_INFRA"]}).status_code == 200
    assert client.get(PATH, headers=other).status_code == 403
    assert client.delete(f"/api/users/{target.id}", headers=actor).status_code == 204
    assert client.put(url, headers=actor, json={"expected_roles": ["WATCH_INFRA"], "roles": ["MASTER"]}).status_code == 409

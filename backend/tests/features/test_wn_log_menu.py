"""Log metadata, account boundaries and incident handling in the service DB."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core.config import settings

MENU = "/api/watch/logs"
START = datetime(2026, 12, 16, 15, tzinfo=UTC)  # 17th at midnight KST


@pytest.fixture
def log_menu(db, monkeypatch):
    monkeypatch.setattr(settings, "app_env", "local")
    monkeypatch.setattr(settings, "watch_log_dataset", None)
    assert db.scalar(text("SELECT to_regnamespace('wn_log_demo')")) is None
    ids = {}
    for domain, label in [
        ("security", "SEC-20261217-001"),
        ("security", "SEC-20261217-002"),
        ("infrastructure", "INF-20261217-001"),
        ("infrastructure", "INF-20261218-002"),
    ]:
        ids[label] = db.scalar(
            text("""
            INSERT INTO wn_log.incident(domain,source_incident_id,display_id,title,service,
                environment,status,detected_at)
            VALUES (:domain,:source,:label,'sample','sample','demo','resolved',:at) RETURNING id
        """),
            {
                "domain": domain,
                "source": "original-" + label,
                "label": label,
                "at": START,
            },
        )
    sec, other, infra, next_day = [uuid4() for _ in range(4)]
    for key, case, service, at in [
        (sec, "SEC-20261217-001", "maemusae-api", START),
        (
            other,
            "external-42",
            "external-service",
            START - timedelta(microseconds=1),
        ),
    ]:
        db.execute(
            text("""
            INSERT INTO wn_log.sec_event_log(event_id,occurred_at,service_id,event_name,level,
                incident_id,payload,received_at)
            VALUES (:key,:at,:service,'auth.login_failed','WARN',:case,
                    jsonb_build_object('private','restricted'),:at)
        """),
            {"key": key, "case": case, "service": service, "at": at},
        )
    for case in ("SEC-20261217-001", "SEC-20261217-002"):
        db.execute(
            text("""
            INSERT INTO wn_log.incident_evidence(incident_id,sec_event_id,link_type)
            VALUES (:id,:key,'evidence')
        """),
            {"id": ids[case], "key": sec},
        )
    # The same telemetry_id can occur twice at distinct received_at values.
    for n, (key, kind, case) in enumerate(
        [
            (infra, "log", "INF-20261217-001"),
            (next_day, "log", "INF-20261218-002"),
            (uuid4(), "span", None),
            (uuid4(), "metric", None),
        ]
    ):
        at = START + timedelta(days=1, microseconds=n - 1)
        db.execute(
            text("""
            INSERT INTO wn_log.inf_telemetry(telemetry_id,type,time,received_at,data)
            VALUES (55,:kind,:at,:at,jsonb_build_object('event_id',CAST(:key AS text),
                'environment','demo','category','infrastructure','event_name','API.timeout',
                'level','ERROR','service','sample','private','restricted'))
        """),
            {"at": at, "kind": kind, "key": key},
        )
        if case:
            db.execute(
                text("""
                INSERT INTO wn_log.incident_evidence(incident_id,telemetry_id,telemetry_received_at,link_type)
                VALUES (:id,55,:at,'detection')
            """),
                {"id": ids[case], "at": at},
            )
    return [str(key) for key in (sec, other, infra, next_day)]


def test_menu_roles_and_incident_counts(client, make_user, login, log_menu):
    make_user("logowner", admin=True)
    admin = login("logowner")
    user = make_user("logreader")
    reader = login("logreader")
    sec, other, infra, next_day = log_menu
    assert client.get(MENU).status_code == 401
    assert client.get(MENU, headers=reader).status_code == 403
    current = []

    def grant(*roles):
        new = list(roles)
        response = client.put(
            f"/api/watch/settings/people/{user.id}/roles",
            headers=admin,
            json={"expected_roles": current, "roles": new},
        )
        assert response.status_code == 200
        current[:] = new

    def check(headers, allowed, events, incidents):
        res = client.get(MENU, headers=headers)
        assert res.status_code == 200 and "no-store" in res.headers["cache-control"]
        body = res.json()
        assert body["total"] == len(events)
        assert {e["event_id"] for e in body["items"]} == set(events)
        assert {c["incident_id"] for c in body["incidents"]} == set(incidents)
        assert all(c["event_count"] == 1 for c in body["incidents"])
        assert "restricted" not in res.text and "payload" not in res.text
        for area in ("security", "infrastructure"):
            response = client.get(MENU, headers=headers, params={"area": area})
            assert response.status_code == (200 if area in allowed else 403)
            if area in allowed:
                assert {e["area"] for e in response.json()["items"]} == {area}

    both = ["security", "infrastructure"]
    security = ["SEC-20261217-001", "SEC-20261217-002", "external-42"]
    infrastructure = ["INF-20261217-001", "INF-20261218-002"]
    check(admin, both, log_menu, security + infrastructure)
    grant("WATCH_SECURITY")
    check(reader, ["security"], [sec, other], security)
    assert client.get(MENU + "?incident=INF-20261217-001", headers=reader).json()["total"] == 0
    grant("WATCH_INFRA")
    check(reader, ["infrastructure"], [infra, next_day], infrastructure)
    assert client.get(MENU + "?incident=SEC-20261217-001", headers=reader).json()["total"] == 0
    grant("WATCH_SECURITY", "WATCH_INFRA")
    check(reader, both, log_menu, security + infrastructure)
    grant()
    assert client.get(MENU, headers=reader).status_code == 403


def test_filters_and_full_incident_query(client, make_user, login, log_menu):
    make_user("logfilters", admin=True)
    headers = login("logfilters")
    sec, other, infra, next_day = log_menu

    def keys(**params):
        response = client.get(MENU, headers=headers, params=params)
        assert response.status_code == 200
        return [r["event_id"] for r in response.json()["items"]]

    day = {"start_date": "2026-12-17", "end_date": "2026-12-17"}
    assert keys(**day) == [infra, sec]
    assert keys(**day, q="  api.TIME ", level="ERROR", area="infrastructure") == [infra]
    assert keys(q="Maemusae") == [sec]
    assert keys(q=infra.upper()) == [infra]
    assert keys(q="sEc-20261217-002") == [sec]
    assert keys(q="%") == []
    assert keys(incident="SEC-20261217-001") == keys(incident="SEC-20261217-002") == [sec]
    assert keys(incident="INF-20261217-001") == [infra]
    assert keys(incident="INF-20261218-002") == [next_day]
    assert keys(incident="external-42") == [other]
    for params in (
        {"page": 0},
        {"level": "other"},
        {"start_date": "2026-12-17"},
        {"start_date": "2026-12-18", "end_date": "2026-12-17"},
    ):
        assert client.get(MENU, headers=headers, params=params).status_code == 422



def test_stable_pagination(db, log_menu, client, make_user, login):
    db.execute(
        text("""
        INSERT INTO wn_log.sec_event_log(event_id,occurred_at,service_id,event_name,level,incident_id,payload)
        SELECT gen_random_uuid(),:at,'sample','case.event','INFO','big-case','{}'
        FROM generate_series(1,26)
    """),
        {"at": START},
    )
    make_user("logpaging", admin=True)
    headers = login("logpaging")
    pages = [
        client.get(MENU, headers=headers, params={"incident": "big-case", "page": n}).json()
        for n in (1, 2)
    ]
    assert [p["total"] for p in pages] == [26, 26]
    assert [len(p["items"]) for p in pages] == [25, 1]
    assert len({e["event_id"] for p in pages for e in p["items"]}) == 26

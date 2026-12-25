"""Dashboard queries against transactional wn_log and report fixtures."""

from datetime import datetime

from sqlalchemy import text

from app.core.config import settings
from app.features.watch_demo import home


def test_dashboard_auth_and_empty_database(production, make_user, login):
    for path in ("dashboard", "dashboard/reports", "logs"):
        assert production.get("/api/watch/" + path, params={"preview_role": "admin"}).status_code == 401
    assert production.get("/api/watch-demo/logs").status_code == 404
    make_user("summaryuser")
    viewer = login("summaryuser")
    path = "/api/watch/dashboard"
    res = production.get(path, headers=viewer)
    assert res.status_code == 200 and "no-store" in res.headers["cache-control"]
    assert res.json()["basis_date"] is None
    assert production.get(path + "?incidents_date=2026-12-17", headers=viewer).status_code == 403
    assert production.get(path + "?metrics_date=2026-12-17&collection_overview=1", headers=viewer).status_code == 422
    reports = production.get(path + "/reports?daily_date=2026-12-17", headers=viewer)
    assert reports.json() == {"reports": [], "daily_missing": True}
    assert "no-store" in reports.headers["cache-control"]


def test_service_log_dataset_permissions_and_dashboard(db, production, make_user, login, monkeypatch):
    """Use real role, filter and SQL paths, with no demo adapters or external calls."""
    from datetime import date, datetime, timedelta

    make_user("dataadmin", admin=True)
    reader = make_user("datareader")
    admin, viewer = login("dataadmin"), login("datareader")
    path = "/api/watch/settings/people"
    assert production.put(f"{path}/{reader.id}/roles", headers=admin, json={
        "expected_roles": [], "roles": ["WATCH_INFRA"],
    }).status_code == 200
    at = datetime(2020, 10, 17, 0, 0, tzinfo=home.KST)
    day = at.date()
    for env, prefix in (("production", "INF"), ("demo", "INC")):
        case = db.scalar(text("""
            INSERT INTO wn_log.incident(domain,source_incident_id,display_id,title,service,environment,status,detected_at)
            VALUES ('infrastructure',:env,:num,'test','maemusae-api',:env,'investigating',:start) RETURNING id
        """), {"env": env, "num": prefix + "-20201016-001", "start": at - timedelta(days=1)})
        tid = db.scalar(text("""
            INSERT INTO wn_log.inf_telemetry(type, time, received_at, data)
            VALUES ('log',:at,:at,jsonb_build_object('event_id',gen_random_uuid(), 'service','maemusae-api',
                'environment',CAST(:env AS text),'category','infrastructure','event_name','api.error','level','ERROR'))
            RETURNING telemetry_id
        """), {"env": env, "at": at})
        db.execute(text("""
            INSERT INTO wn_log.incident_evidence(incident_id,telemetry_id,telemetry_received_at,link_type)
            VALUES (:case,:tid,:at,'evidence')
        """), {"case": case, "tid": tid, "at": at})
        db.execute(text("""
            INSERT INTO wn_log.sec_event_log(event_id,occurred_at,service_id,event_name,level,incident_id,payload)
            VALUES (gen_random_uuid(),:at,'maemusae-api','auth.failed','WARN',:env,
                    jsonb_build_object('environment',CAST(:env AS text),'private','do-not-return'))
        """), {"env": env, "at": at})
    for delta, provider in [(0, "service"), (1, "service"), (2, "synthetic")]:
        d = day - timedelta(days=delta)
        db.execute(text("""
            INSERT INTO wn_log.daily_lookup_run VALUES (:d,'complete',:at,:at)
        """), {"d": d, "at": at})
        for category in ("application", "security", "infrastructure"):
            cid = db.scalar(text("""
                INSERT INTO wn_log.daily_collection(report_date,category,service,period_start,period_end,status,
                    provider,collected_at) VALUES (:d,:category,'maemusae-api',:start,:at,'complete',:provider,:at)
                RETURNING id
            """), {"d": d, "category": category, "start": at - timedelta(days=1), "at": at, "provider": provider})
            db.execute(text("""
                INSERT INTO wn_log.daily_metric(collection_id,metric_name,value,unit,status)
                VALUES (:id,:metric,:value,'건','available')
            """), {"id": cid, "metric": "request_count" if category == "application" else "event_count",
                   "value": 100 + delta})

    def get(route, headers=viewer, **params):
        response = production.get("/api/watch/" + route, headers=headers, params=params)
        assert response.status_code == 200 and "do-not-return" not in response.text
        return response.json()

    assert get("logs", admin)["total"] == 2
    assert get("logs", admin, area="security")["items"][0]["incident_ids"] == ["production"]
    assert production.get("/api/watch/logs?area=security", headers=viewer).status_code == 403
    assert get("logs", q="api.", level="ERROR", start_date=day, end_date=day)["total"] == 1
    assert get("logs", incident="INF-20201016-001")["total"] == 1
    assert get("logs", start_date=date(2020, 10, 16), end_date=date(2020, 10, 16))["total"] == 0
    assert get("logs", incident="INC-20201016-001")["total"] == 0
    assert get("dashboard", incidents_date=day)["open_incidents"][0]["earlier"]
    assert get("dashboard", dataset="demo")["basis_date"] == str(day)
    metrics = get("dashboard", metrics_date=day)
    assert float(metrics["metrics"][0]["value"]) == 100 and float(metrics["previous_metrics"][0]["value"]) == 101
    assert [c["count"] for c in get("dashboard", collection_date=day)["collections"]] == [100, 100, 0]

    monkeypatch.setattr(settings, "watch_log_dataset", "demo")
    assert get("logs", admin, area="security")["items"][0]["incident_ids"] == ["demo"]
    assert get("logs", incident="INC-20201016-001")["total"] == 1
    assert get("logs", incident="INF-20201016-001")["total"] == 0
    assert get("dashboard", incidents_date=day)["open_incidents"][0]["incident_id"] == "INC-20201016-001"
    assert get("dashboard")["basis_date"] == str(day - timedelta(days=2))
    assert get("dashboard", metrics_date=day)["metrics"] == []
    db.execute(text("""
        INSERT INTO wn_log.sec_event_log(event_id,occurred_at,service_id,event_name,level,payload)
        VALUES(gen_random_uuid(), now(), 'watchnyang-replay','unexpected','WARN','{"environment":"production"}')
    """))
    # Matching the historical service name does not grant access to a production row.
    blocked = production.get("/api/watch/logs", headers=admin)
    assert blocked.status_code == 503 and "unexpected" not in blocked.text


def test_service_read_failure_no_fallback(production, make_user, login, monkeypatch):
    from sqlalchemy.exc import OperationalError

    make_user("noresults", admin=True)
    headers = login("noresults")

    def fail(*args, **kwargs):
        raise OperationalError("sensitive-query", {}, RuntimeError())

    monkeypatch.setattr(home, "read_log_page", fail)
    monkeypatch.setattr(home, "read_dashboard_section", fail)
    monkeypatch.setattr(home, "read_report_list", fail)
    for route in ("logs", "dashboard", "dashboard/reports"):
        response = production.get("/api/watch/" + route, headers=headers)
        assert response.status_code == 503 and response.headers["X-Watch-Error"] == "DB_UNAVAILABLE"
        assert "sensitive-query" not in response.text


def test_collection_overview_advances_only_after_the_kst_lookup_completes(db):
    db.execute(text("""
        INSERT INTO wn_log.daily_lookup_run VALUES
        ('2026-12-17','complete','2026-12-18 08:30+09','2026-12-18 08:31+09')
    """))
    db.execute(text("""
        INSERT INTO wn_log.daily_collection (
            report_date, category, service, period_start, period_end, status, collected_at, provider
        )
        SELECT '2026-12-17', name, 'maemusae-api', '2026-12-17 00:00+09', '2026-12-18 00:00+09',
               'complete', '2026-12-18 08:31+09', 'synthetic'
        FROM (VALUES ('security'), ('infrastructure')) AS areas(name)
    """))
    db.execute(text("""
        INSERT INTO wn_log.daily_metric (collection_id, metric_name, value, unit, status)
        SELECT id, 'event_count', 2, '건', 'available'
        FROM wn_log.daily_collection WHERE report_date='2026-12-17'
    """))

    def overview(clock):
        return home.read_home_collection_overview(db, now=datetime.fromisoformat(clock))

    before = overview("2026-12-18T23:29:00+00:00")
    assert (before["basis_date"], before["target_date"], before["status"]) == (
        "2026-12-17", "2026-12-18", "scheduled",
    )
    assert before["collections"] == []
    assert overview("2026-12-18T23:30:00+00:00")["status"] == "waiting"

    db.execute(text("""
        INSERT INTO wn_log.daily_lookup_run (report_date, status, started_at)
        VALUES ('2026-12-18', 'running', '2026-12-19 08:30+09')
    """))
    db.execute(text("""
        INSERT INTO wn_log.daily_collection (
            id, report_date, category, service, period_start, period_end,
            status, last_received_at, collected_at, provider
        )
        SELECT gen_random_uuid(), report_date + 1, category, service,
               period_start + interval '1 day', period_end + interval '1 day',
               status, last_received_at + interval '1 day', '2026-12-19 08:31+09', provider
        FROM wn_log.daily_collection
        WHERE report_date = '2026-12-17' AND category IN ('infrastructure', 'security')
    """))
    db.execute(text("""
        INSERT INTO wn_log.daily_metric (id, collection_id, metric_name, value, unit, status, generated_at)
        SELECT gen_random_uuid(), id, 'event_count', 2, '건', 'available', collected_at
        FROM wn_log.daily_collection WHERE report_date = '2026-12-18'
    """))
    after = "2026-12-19T08:32:00+09:00"
    running = overview(after)
    assert (running["basis_date"], running["status"], running["collections"]) == (
        "2026-12-17", "running", [],
    )
    db.execute(text("""
        UPDATE wn_log.daily_lookup_run
        SET status = 'failed', finished_at = '2026-12-19 08:31+09'
        WHERE report_date = '2026-12-18'
    """))
    failed = overview(after)
    assert (failed["basis_date"], failed["status"], failed["collections"]) == (
        "2026-12-17", "failed", [],
    )
    db.execute(text("""
        UPDATE wn_log.daily_lookup_run SET status = 'check' WHERE report_date = '2026-12-18'
    """))
    needs_review = overview(after)
    assert (needs_review["basis_date"], needs_review["status"]) == ("2026-12-17", "check")
    db.execute(text("""
        UPDATE wn_log.daily_lookup_run SET status = 'complete' WHERE report_date = '2026-12-18'
    """))
    completed = overview(after)
    assert (completed["basis_date"], completed["status"]) == ("2026-12-18", "complete")
    assert {row["target"]: row["count"] for row in completed["collections"]} == {
        "infrastructure": 2, "security": 2, "security_incident": 0,
    }
    assert overview("2026-12-20T00:05:00+09:00")["basis_date"] == "2026-12-18"

    # A legacy import without a record count cannot establish a zero just from a metric.
    db.execute(text("""
        UPDATE wn_log.daily_metric m SET value=0 FROM wn_log.daily_collection c
        WHERE m.collection_id=c.id AND c.report_date='2026-12-18' AND c.category='security'
    """))
    unconfirmed = overview(after)
    assert (unconfirmed["basis_date"], unconfirmed["status"]) == ("2026-12-17", "check")
    assert next(r["status"] for r in unconfirmed["collections"] if r["target"] == "security") == "check"


def test_incident_area_and_day_boundaries(db, production, make_user, login):
    make_user("caseadmin", admin=True)
    reader = make_user("casereader")
    admin, viewer = login("caseadmin"), login("casereader")
    grant = production.put(
        f"/api/watch/settings/people/{reader.id}/roles",
        headers=admin, json={"expected_roles": [], "roles": ["WATCH_SECURITY"]},
    )
    assert grant.status_code == 200
    db.execute(text("""
        INSERT INTO wn_log.incident (
            domain, source_incident_id, display_id, title, service, environment, status, detected_at, resolved_at
        )
        SELECT domain, 'internal-' || label, label, 'example', 'sample', 'production', state,
               detected::timestamptz, resolved::timestamptz
        FROM (VALUES
            ('security', 'SEC-20261214-001', 'investigating', '2026-12-14 00:30+09', NULL),
            ('security', 'SEC-20261217-002', 'mitigating', '2026-12-17 23:59:59+09', NULL),
            ('security', 'SEC-20261218-003', 'investigating', '2026-12-18 00:00+09', NULL),
            ('security', 'SEC-20261216-004', 'closed', '2026-12-16 07:00+09', '2026-12-17 00:00+09'),
            ('security', 'SEC-20261217-005', 'resolved', '2026-12-17 06:00+09', '2026-12-18 00:00+09'),
            ('security', 'SEC-20261216-006', 'resolved', '2026-12-16 12:00+09', '2026-12-16 23:59:59+09'),
            ('infrastructure', 'INF-20261217-001', 'investigating', '2026-12-17 12:00+09', NULL)
        ) AS data(domain, label, state, detected, resolved)
    """))
    path = "/api/watch/dashboard?incidents_date=2026-12-17&area=all"
    result = production.get(path, headers=viewer)
    assert result.status_code == 200 and "internal-" not in result.text
    assert [(r["incident_id"], r["earlier"]) for r in result.json()["open_incidents"]] == [
        ("SEC-20261217-002", False), ("SEC-20261214-001", True),
    ]
    assert [r["incident_id"] for r in result.json()["completed_incidents"]] == ["SEC-20261216-004"]
    assert len(production.get(path, headers=admin).json()["open_incidents"]) == 3


def test_report_progress_and_personal_tasks(db, production, make_user, login):
    make_user("taskadmin", admin=True)
    owner, first, outsider = (make_user(user) for user in ("taskowner", "taskfirst", "taskviewer"))
    admin = login("taskadmin")
    for user, role in ((owner, "WATCH_REPORT_AUTHOR"), (first, "WATCH_REPORT_FIRST")):
        grant = production.put(
            f"/api/watch/settings/people/{user.id}/roles",
            headers=admin, json={"expected_roles": [], "roles": [role]},
        )
        assert grant.status_code == 200

    def reports(user):
        res = production.get(
            "/api/watch/dashboard/reports?daily_date=2026-12-17&preview_role=admin",
            headers=admin if user is None else login(user.login_id),
        )
        assert res.status_code == 200 and "no-store" in res.headers["cache-control"]
        assert "internal-body" not in res.text and res.json()["daily_missing"] is False
        return {row["report_no"]: row for row in res.json()["reports"]}

    def add(number, day, state):
        report = db.scalar(text("""
            INSERT INTO wn_report(id, report_no, title, kind, report_date, incident_id, created_by)
            VALUES(gen_random_uuid(), :number, 'report', :kind, :day, :incident, :owner)
            RETURNING id
        """), {"number": number, "kind": "daily" if day else "incident", "day": day,
               "incident": None if day else number.removeprefix("RPT-I-"),
               "owner": None if state == "draft" else owner.id})
        revision = db.scalar(text("""
            INSERT INTO wn_report_revision(id,report_id,revision_no,title,body_markdown,status,source_type,created_by)
            VALUES(gen_random_uuid(),:report,:num,'revision','internal-body',:state,:source,:author)
            RETURNING id
        """), {"report": report, "num": 0 if state == "draft" else 1, "state": state,
               "source": "ai" if state == "draft" else "human", "author": None if state == "draft" else owner.id})
        if state == "draft":
            return
        request = db.scalar(text("""
            INSERT INTO wn_approval_request(id, revision_id, requested_by, status, content_digest, hash_scope)
            VALUES(gen_random_uuid(), :revision, :owner, :status, 'digest', 'content_only') RETURNING id
        """), {"revision": revision, "owner": owner.id, "status": "pending" if state == "approval_pending" else state})
        if state == "approval_pending":
            db.execute(text("""
                INSERT INTO wn_approval_step(id,request_id,approver_id,step_no)
                VALUES(gen_random_uuid(), :request, :first, 1)
            """), {"request": request, "first": first.id})
        return report

    daily = "RPT-D-20261217"
    urgent = "RPT-I-INF-20261217-001"
    prior = "RPT-D-20261216"
    add(daily, "2026-12-17", "draft")
    add(urgent, None, "approval_pending")
    rejected = add(prior, "2026-12-16", "rejected")
    assert reports(outsider) == {}
    assigned = reports(first)
    assert set(assigned) == {urgent}
    assert assigned[urgent]["my_task"] == "approve" and assigned[urgent]["pending_step"] == 1
    author = reports(owner)
    assert author[daily]["revision_no"] == 0 and author[daily]["status"] == "draft"
    assert author[prior]["my_task"] == "revise" and author[urgent]["my_task"] is None
    assert all(row["my_task"] is None for row in reports(None).values())
    # Only the visible revision with verified service citations belongs in the operational view.
    db.execute(text("""
        INSERT INTO wn_report_evidence(id, revision_id, ref_label, source_system, source_type, source_id)
        SELECT gen_random_uuid(), v.id, 'ref', CASE WHEN r.kind='daily' THEN 'local_demo' ELSE 'wn_log' END,
               'event', 'fixture'
        FROM wn_report_revision v JOIN wn_report r ON r.id=v.report_id
        WHERE r.report_no IN (:urgent, :daily)
    """), {"urgent": urgent, "daily": daily})
    path = "/api/watch/dashboard/reports?operational=true&daily_date=2026-12-17"
    operational = production.get(path, headers=admin).json()
    assert operational["daily_missing"] is True
    assert [r["report_no"] for r in operational["reports"]] == [urgent]
    assert production.get(path, headers=login(first.login_id)).json()["reports"][0]["my_task"] == "approve"
    assert production.get(path, headers=login(outsider.login_id)).json()["reports"] == []
    db.execute(text("""
        INSERT INTO wn_report_evidence(id, revision_id, ref_label, source_system, source_type, source_id)
        SELECT gen_random_uuid(), revision_id, 'mixed', 'local_demo', 'event', 'demo'
        FROM wn_report_evidence WHERE source_system='wn_log'
    """))
    assert production.get(path, headers=admin).json()["reports"] == []
    db.execute(text("""
        INSERT INTO wn_report_revision(id,report_id,revision_no,title,body_markdown,status,source_type,created_by)
        VALUES(gen_random_uuid(), :report, 2, 'edited', 'internal-body', 'completed', 'human', :owner)
    """), {"report": rejected, "owner": owner.id})
    changed = reports(owner)[prior]
    assert changed["revision_no"] == 2 and changed["my_task"] is None

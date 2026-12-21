from datetime import date, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from local_demo.manage import seed


@pytest.fixture
def demo_db(db):
    if db.scalar(text("SELECT to_regnamespace('wn_log_demo')")):
        pytest.fail("Test database already contains wn_log_demo; refusing to overwrite")
    schema_dir = Path(__file__).resolve().parents[2] / "local_demo"
    for filename in ("log_schema.sql", "collection_run.sql"):
        db.connection().exec_driver_sql((schema_dir / filename).read_text())
    return db


def test_seed_has_four_domains_correlated_and_truthful_counts(demo_db):
    seed(demo_db)
    rows = dict(
        demo_db.execute(
            text("SELECT category, count(*) FROM wn_log_demo.event GROUP BY category")
        ).all()
    )
    assert rows == {"application": 22, "security": 2, "infrastructure": 4, "audit": 1}
    assert (
        demo_db.scalar(
            text(
                "SELECT count(*) FROM wn_log_demo.incident_event WHERE incident_id='SEC-20261217-001'"
            )
        )
        == 22
    )
    assert (
        demo_db.scalar(
            text(
                "SELECT value FROM wn_log_demo.daily_metric WHERE metric_name='login_failure_count'"
            )
        )
        == 20
    )
    assert (
        demo_db.scalar(
            text(
                "SELECT value FROM wn_log_demo.daily_metric WHERE metric_name='login_success_count'"
            )
        )
        == 1
    )
    assert (
        demo_db.scalar(
            text(
                "SELECT count(*) FROM wn_log_demo.daily_collection WHERE status='complete'"
            )
        )
        == 4
    )
    assert (
        demo_db.scalar(
            text(
                "SELECT count(*) FROM wn_log_demo.incident_note WHERE author_type='ai' AND certainty='suspected'"
            )
        )
        == 1
    )
    assert (
        demo_db.scalar(
            text(
                "SELECT count(*) FROM wn_log_demo.event WHERE substring(event_id::text,15,1) <> '4'"
            )
        )
        == 0
    )
    seed(demo_db)
    assert demo_db.scalar(text("SELECT count(*) FROM wn_log_demo.event")) == 29


def test_links_reject_missing_events(demo_db):
    seed(demo_db)
    with pytest.raises(IntegrityError), demo_db.begin_nested():
        demo_db.execute(
            text(
                "INSERT INTO wn_log_demo.incident_event (incident_id,event_id,link_type) VALUES (:incident,:event,'evidence')"
            ),
            {"incident": "SEC-20261217-001", "event": uuid4()},
        )


def test_missing_collection_and_unavailable_are_not_zero(demo_db):
    seed(demo_db)
    row = demo_db.execute(
        text("SELECT id FROM wn_log_demo.daily_collection WHERE category='security'")
    ).scalar_one()
    demo_db.execute(
        text(
            "INSERT INTO wn_log_demo.daily_metric (id,collection_id,metric_name,value,unit,status,generated_at) VALUES (:id,:collection,'unknown_metric',NULL,'건','unavailable',now())"
        ),
        {"id": uuid4(), "collection": row},
    )
    assert demo_db.execute(
        text(
            "SELECT value,status FROM wn_log_demo.daily_metric WHERE metric_name='unknown_metric'"
        )
    ).one() == (None, "unavailable")


def test_home3_reads_synthetic_db(demo_db, monkeypatch):
    from app.features.watch_demo import home

    seed(demo_db)

    # The request uses the test connection without committing fixture rows.
    class ReadConnection:
        def __enter__(self):
            return demo_db.connection()

        def __exit__(self, *args):
            return False

    class ReadEngine:
        def connect(self):
            return ReadConnection()

    monkeypatch.setattr(home, "source_engine", lambda: ReadEngine())
    result = home.home3()
    assert result["report_date"] == "2026-12-17"
    assert len(result["incidents"]) == 2
    assert sum(row["count"] for row in result["hourly"]) == 29
    metrics = {row["metric_name"]: row for row in result["metrics"]}
    assert metrics["login_failure_count"]["value"] == 20
    assert metrics["request_count"]["value"] == 22

    day = date(2026, 12, 17)
    collection = home.home3(collection_date=day)
    assert collection["report_date"] == "2026-12-17"
    rows = {row["target"]: row for row in collection["collections"]}
    assert {key: (row["status"], row["count"]) for key, row in rows.items()} == {
        "infrastructure": ("complete", 4),
        "security": ("complete", 2),
        "security_incident": ("complete", 1),
    }
    assert rows["security"]["last_received_at"] is not None
    assert rows["security_incident"]["last_received_at"] is None

    demo_db.execute(text("""
        UPDATE wn_log_demo.daily_metric m
        SET value = 0
        FROM wn_log_demo.daily_collection c
        WHERE c.id = m.collection_id AND c.category = 'security' AND m.metric_name = 'event_count'
    """))
    zero_logs = next(
        row for row in home.home3(collection_date=day)["collections"] if row["target"] == "security"
    )
    assert (zero_logs["status"], zero_logs["count"]) == ("check", 0)
    missing = home.home3(collection_date=date(2026, 12, 18))["collections"]
    assert {row["target"]: (row["status"], row["count"]) for row in missing} == {
        "infrastructure": ("check", None),
        "security": ("check", None),
        "security_incident": ("complete", 0),
    }

    # A case detected before the dashboard day can still be resolved on it.
    demo_db.execute(text("""
        UPDATE wn_log_demo.incident
        SET detected_at = detected_at - INTERVAL '1 day',
            occurred_at = occurred_at - INTERVAL '1 day'
        WHERE incident_id = 'INC-20261217-001'
    """))
    incident_groups = home.home3(incidents_date=day)
    assert [(row["incident_id"], row["earlier"]) for row in incident_groups["open_incidents"]] == [
        ("SEC-20261217-001", False),
        ("SEC-20261211-001", True),
    ]
    assert [row["incident_id"] for row in incident_groups["completed_incidents"]] == [
        "INC-20261217-001",
    ]
    assert home.home3(incidents_date=day, incident_area="security")["completed_incidents"] == []
    assert home.home3(incidents_date=day, incident_area="infrastructure")["open_incidents"] == []
    assert home.home3(incidents_date=date(2026, 12, 18))["completed_incidents"] == []


def test_home3_rejects_non_local_source(monkeypatch):
    from app.features.watch_demo import home

    home.source_engine.cache_clear()
    monkeypatch.setattr(home.settings, "app_env", "production")
    with pytest.raises(RuntimeError):
        home.source_engine()
    home.source_engine.cache_clear()


def test_collection_overview_advances_only_after_the_kst_lookup_completes(demo_db):
    from app.features.watch_demo.home import read_home_collection_overview

    seed(demo_db)

    def overview(clock):
        return read_home_collection_overview(demo_db, now=datetime.fromisoformat(clock))

    before = overview("2026-12-18T23:29:00+00:00")
    assert (before["basis_date"], before["target_date"], before["status"]) == (
        "2026-12-17", "2026-12-18", "scheduled",
    )
    assert before["collections"] == []
    assert overview("2026-12-18T23:30:00+00:00")["status"] == "waiting"

    demo_db.execute(text("""
        INSERT INTO wn_log_demo.daily_lookup_run (report_date, status, started_at)
        VALUES ('2026-12-18', 'running', '2026-12-19 08:30+09')
    """))
    demo_db.execute(text("""
        INSERT INTO wn_log_demo.daily_collection (
            id, report_date, category, service, period_start, period_end,
            status, last_received_at, collected_at, provider
        )
        SELECT gen_random_uuid(), report_date + 1, category, service,
               period_start + interval '1 day', period_end + interval '1 day',
               status, last_received_at + interval '1 day', '2026-12-19 08:31+09', provider
        FROM wn_log_demo.daily_collection
        WHERE report_date = '2026-12-17' AND category IN ('infrastructure', 'security')
    """))
    demo_db.execute(text("""
        INSERT INTO wn_log_demo.daily_metric (id, collection_id, metric_name, value, unit, status, generated_at)
        SELECT gen_random_uuid(), id, 'event_count', 2, '건', 'available', collected_at
        FROM wn_log_demo.daily_collection WHERE report_date = '2026-12-18'
    """))
    after = "2026-12-19T08:32:00+09:00"
    running = overview(after)
    assert (running["basis_date"], running["status"], running["collections"]) == (
        "2026-12-17", "running", [],
    )
    demo_db.execute(text("""
        UPDATE wn_log_demo.daily_lookup_run
        SET status = 'failed', finished_at = '2026-12-19 08:31+09'
        WHERE report_date = '2026-12-18'
    """))
    failed = overview(after)
    assert (failed["basis_date"], failed["status"], failed["collections"]) == (
        "2026-12-17", "failed", [],
    )
    demo_db.execute(text("""
        UPDATE wn_log_demo.daily_lookup_run SET status = 'complete' WHERE report_date = '2026-12-18'
    """))
    completed = overview(after)
    assert (completed["basis_date"], completed["status"]) == ("2026-12-18", "complete")
    assert {row["target"]: row["count"] for row in completed["collections"]} == {
        "infrastructure": 2, "security": 2, "security_incident": 0,
    }
    assert overview("2026-12-20T00:05:00+09:00")["basis_date"] == "2026-12-18"


def test_report_seed_links_source_and_preserves_changes(demo_db):
    from local_demo.seed_reports import seed_reports

    seed(demo_db)
    created, skipped = seed_reports(demo_db, demo_db)
    assert len(created) == 3
    assert not skipped
    assert (
        demo_db.scalar(
            text(
                "SELECT count(*) FROM wn_report WHERE report_no IN ('RPT-D-20261217','RPT-I-INC-20261217-001','RPT-I-SEC-20261217-001')"
            )
        )
        == 3
    )
    assert demo_db.scalar(text("SELECT count(*) FROM wn_approval_request")) == 0
    assert (
        demo_db.scalar(
            text(
                "SELECT count(*) FROM wn_report_evidence WHERE source_system='local_demo'"
            )
        )
        == 13
    )
    assert (
        demo_db.scalar(
            text(
                "SELECT count(*) FROM wn_report_evidence e JOIN wn_log_demo.daily_metric m ON m.id::text=e.source_id WHERE e.source_type='metric_aggregate'"
            )
        )
        == 4
    )
    assert (
        demo_db.scalar(
            text(
                "SELECT count(*) FROM wn_report_evidence e JOIN wn_log_demo.event v ON v.event_id::text=e.source_id WHERE e.source_type='event'"
            )
        )
        == 5
    )
    demo_db.execute(
        text(
            "UPDATE wn_report_revision SET body_markdown='검토자가 변경한 본문' WHERE id=(SELECT id FROM wn_report_revision WHERE title='[가상] 2026-12-17 일일 종합 보고서')"
        )
    )
    created, skipped = seed_reports(demo_db, demo_db)
    assert not created
    assert len(skipped) == 3
    assert (
        demo_db.scalar(
            text(
                "SELECT body_markdown FROM wn_report_revision WHERE title='[가상] 2026-12-17 일일 종합 보고서'"
            )
        )
        == "검토자가 변경한 본문"
    )


def test_demo_report_detail_resolves_masked_evidence(
    demo_db, client, make_user, login, monkeypatch
):
    from app.core.config import settings
    from app.features.watch_demo import home
    from local_demo.seed_reports import seed_reports

    seed(demo_db)
    seed_reports(demo_db, demo_db)
    make_user("demoadmin", admin=True)
    monkeypatch.setattr(settings, "app_env", "local")
    monkeypatch.setattr(
        settings,
        "database_url",
        "postgresql+psycopg://example@localhost:55432/watchnyang_service",
    )

    class ReadConnection:
        def __enter__(self):
            return demo_db.connection()

        def __exit__(self, *args):
            return False

    class ReadEngine:
        def connect(self):
            return ReadConnection()

    monkeypatch.setattr(home, "source_engine", lambda: ReadEngine())
    response = client.get(
        "/api/watch-demo/reports/RPT-D-20261217", headers=login("demoadmin")
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert "가상 요청 22건" in data["report"]["body_markdown"]
    assert len(data["evidence"]) == 6
    assert all(e["source_status"] == "available" for e in data["evidence"])
    assert {e["source_type"] for e in data["evidence"]} == {
        "incident",
        "metric_aggregate",
    }
    assert all("ip_ref" not in (e["detail"] or {}) for e in data["evidence"])
    for day, expected_missing in (("2026-12-17", False), ("2026-12-18", True)):
        listing = client.get(
            "/api/watch-demo/home3/reports", headers=login("demoadmin"), params={"daily_date": day},
        )
        assert listing.status_code == 200
        assert listing.json()["daily_missing"] is expected_missing


def test_home_reports_assign_tasks_only_to_the_current_person(
    db, client, make_user, login, monkeypatch
):
    from app.core.config import settings
    from app.features.watch_demo.home import read_report_list
    from local_demo.seed_report_tasks import (
        APPROVAL_REPORT_NO,
        REWRITE_REPORT_NO,
        TASK_PREVIEW_ACCOUNTS,
        TASK_REPORT_IDS,
        seed_report_tasks,
    )

    monkeypatch.setattr(settings, "app_env", "local")
    monkeypatch.setattr(
        settings,
        "database_url",
        "postgresql+psycopg://example@localhost:55432/watchnyang_service",
    )
    security = make_user(TASK_PREVIEW_ACCOUNTS["security"])
    infra = make_user(TASK_PREVIEW_ACCOUNTS["infra"])
    make_user("workflowadmin", admin=True)
    assert seed_report_tasks(db, security_id=security.id, infra_id=infra.id) == 2
    assert seed_report_tasks(db, security_id=security.id, infra_id=infra.id) == 0

    def tasks(payload):
        return {row["report_no"]: row["my_task"] for row in payload["reports"] if row["my_task"]}

    reports_path = "/api/watch-demo/home3/reports"
    assert client.get(reports_path, params={"preview_role": "infra"}).status_code == 401
    security_headers = login(TASK_PREVIEW_ACCOUNTS["security"])
    infra_headers = login(TASK_PREVIEW_ACCOUNTS["infra"])
    assert tasks(client.get(
        reports_path, headers=security_headers, params={"preview_role": "infra"}
    ).json()) == {REWRITE_REPORT_NO: "revise"}
    assert tasks(client.get(reports_path, headers=infra_headers).json()) == {APPROVAL_REPORT_NO: "approve"}
    assert tasks(client.get(reports_path, headers=login("workflowadmin")).json()) == {}
    assert client.get(f"/api/watch-demo/reports/{REWRITE_REPORT_NO}", headers=security_headers).status_code == 200

    def preview_tasks(role):
        return tasks(read_report_list(
            db, None, fixture_ids=TASK_REPORT_IDS, preview_login=TASK_PREVIEW_ACCOUNTS.get(role),
        ))

    assert preview_tasks("infra") == {APPROVAL_REPORT_NO: "approve"}
    assert preview_tasks("security") == {REWRITE_REPORT_NO: "revise"}
    assert preview_tasks("admin") == {}

    db.execute(
        text("""
            INSERT INTO wn_report_revision (id, report_id, revision_no, title, body_markdown, status, source_type)
            SELECT :id, id, 1, title, '수정 중', 'draft', 'human'
            FROM wn_report WHERE report_no = :number
        """),
        {"id": uuid4(), "number": REWRITE_REPORT_NO},
    )
    assert tasks(client.get(reports_path, headers=security_headers).json()) == {}
    assert preview_tasks("security") == {}


def test_report_evidence_keeps_saved_summary_when_source_unavailable(monkeypatch):
    from app.features.watch_demo import home

    def unavailable():
        raise RuntimeError("source unavailable")

    monkeypatch.setattr(home, "source_engine", unavailable)
    evidence = [
        {
            "source_system": "local_demo",
            "source_type": "event",
            "source_id": str(uuid4()),
            "masked_excerpt": "저장된 가상 요약",
        },
        {
            "source_system": "external",
            "source_type": "event",
            "source_id": "foreign",
            "masked_excerpt": "외부 요약",
        },
    ]
    home._demo_details(evidence)
    assert evidence[0]["source_status"] == "unavailable"
    assert evidence[0]["masked_excerpt"] == "저장된 가상 요약"
    assert evidence[1]["source_status"] == "not_supported"

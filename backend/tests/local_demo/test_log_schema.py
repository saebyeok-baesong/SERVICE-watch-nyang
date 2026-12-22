from contextlib import contextmanager
from datetime import UTC, date, datetime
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
    assert "incident_info" not in data["report"]
    assert len(data["evidence"]) == 6
    assert all(e["source_status"] == "available" for e in data["evidence"])
    assert {e["source_type"] for e in data["evidence"]} == {
        "incident",
        "metric_aggregate",
    }
    assert all("ip_ref" not in (e["detail"] or {}) for e in data["evidence"])
    urgent = client.get(
        "/api/watch-demo/reports/RPT-I-INC-20261217-001", headers=login("demoadmin")
    )
    assert urgent.status_code == 200, urgent.text
    urgent_data = urgent.json()
    incident_info = urgent_data["report"]["incident_info"]
    assert incident_info["incident_id"] == "INC-20261217-001"
    assert incident_info["domain"] == "infrastructure"
    assert incident_info["target"] == "maemusae-api"
    assert incident_info["status"] == "resolved"
    assert incident_info["detected_at"] and incident_info["resolved_at"]
    event_roles = {
        item["detail"]["event_name"]: item["detail"]["link_type"]
        for item in urgent_data["evidence"] if item["source_type"] == "event"
    }
    assert event_roles["infra.rollback_completed"] == "action"
    assert event_roles["infra.recovery_confirmed"] == "recovery"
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


def confirm_working_version_changes(api, path, saved, late_ids, foreign_id):
    original = api.get(f"{path}/versions").json()["versions"][-1]
    options = api.get(f"{path}/evidence-options", params={"revision_no": 1})
    assert options.status_code == 200, options.text
    logs = options.json()["events"]
    assert len(logs) == 8
    assert {row["event_id"] for row in logs if row["arrived_after_analysis"]} == set(late_ids)
    assert foreign_id not in {row["event_id"] for row in logs}
    source_body = saved["latest_revision"]["body_markdown"]
    body_001 = source_body + "\n\n롤백 직후 정상 응답을 확인했습니다. [근거-8]"
    edit = {"kind": "save_working_version", "actor": "author", "mode": "current", "revision_no": 1,
            "expected_body": source_body, "body": body_001,
            "evidence_additions": [{"event_id": late_ids[0], "ref_label": "근거-8"}]}
    assert api.post(f"{path}/approval", json={**edit, "actor": "first"}).status_code == 403
    assert api.post(f"{path}/approval", json={**edit, "evidence_additions": [
        {"event_id": foreign_id, "ref_label": "근거-8"},
    ]}).status_code == 422
    assert api.post(f"{path}/approval", json={**edit, "evidence_additions": []}).status_code == 422
    current_save = api.post(f"{path}/approval", json=edit)
    assert current_save.status_code == 200, current_save.text
    assert api.post(f"{path}/approval", json=edit).json() == current_save.json()
    current = current_save.json()["latest_revision"]
    assert (current["id"], current["revision_no"], current["body_markdown"]) == (saved["latest_revision"]["id"], 1, body_001)
    assert [version["revision_no"] for version in api.get(f"{path}/versions").json()["versions"]] == [1, 0]
    assert api.post(f"{path}/approval", json={**edit, "body": source_body + " [근거-1]"}).status_code == 409

    body_002 = body_001 + "\n\n추가 관찰에서도 오류가 없었습니다. [근거-9]"
    create = {**edit, "mode": "new", "expected_body": body_001, "body": body_002,
              "evidence_additions": [{"event_id": late_ids[1], "ref_label": "근거-9"}]}
    new_save = api.post(f"{path}/approval", json=create)
    assert new_save.status_code == 200, new_save.text
    new_state = new_save.json()
    assert new_state == api.post(f"{path}/approval", json=create).json()
    edited, previous, saved_original = api.get(f"{path}/versions").json()["versions"]
    assert [version["revision_no"] for version in (edited, previous, saved_original)] == [2, 1, 0]
    assert (edited["body_markdown"], previous["body_markdown"]) == (body_002, body_001)
    assert edited["appendix_markdown"] == previous["appendix_markdown"] == original["appendix_markdown"]
    assert saved_original == original
    assert previous["evidence"][:-1] == original["evidence"]
    assert edited["evidence"][:-1] == previous["evidence"]
    for position, (evidence, source_id) in enumerate(zip(edited["evidence"][-2:], late_ids, strict=True), 8):
        assert (evidence["ref_label"], evidence["source_id"], evidence["added_by_author"]) == (f"근거-{position}", source_id, True)
        assert evidence["source_status"] == "available"
    assert api.get(path).json()["evidence"] == edited["evidence"]
    return new_state, {**create, "revision_no": 2, "expected_body": body_002}, body_001, body_002


def check_rejection_and_resubmission(api, path, decision, detail, foreign_id):
    endpoint = f"{path}/approval"
    wrong_id = str(uuid4())
    rejection = {**decision, "action": "reject", "reason": "복구 후 추가 관찰 결과와 근거를 보완해 주세요."}
    for changes, code in (({"reason": "  "}, 422), ({"reviewed": False}, 422), ({"actor": "first"}, 403)):
        assert api.post(endpoint, json={**rejection, **changes}).status_code == code
    assert api.get(endpoint).json()["requests"][0]["steps"][1]["decision"] == "pending"
    returned = api.post(endpoint, json=rejection).json()
    assert api.post(endpoint, json=rejection).json() == returned
    assert api.post(endpoint, json=decision).status_code == 409
    assert returned["correction_request_id"] == rejection["request_id"]
    assert not returned["working_version_editable"]
    assert returned["working_evidence_addable"]
    assert api.get(path).json()["report"]["rejection_reason"] == rejection["reason"]
    before = api.get(f"{path}/versions").json()["versions"]
    assert before[0]["status"] == "rejected" and before[0]["evidence"] == detail["evidence"]
    assert before[0]["rejection_reason"] == rejection["reason"]
    events = api.get(f"{path}/evidence-options", params={"revision_no": 1}).json()["events"]
    metric = next(item for item in events if item["event_name"] == "infra.checkout_followup_metric")
    assert metric["arrived_after_analysis"] and foreign_id not in {item["event_id"] for item in events}
    original = before[0]["body_markdown"]
    edit = {"kind": "save_working_version", "actor": "author", "mode": "new", "revision_no": 1,
            "previous_request_id": rejection["request_id"], "expected_body": original,
            "body": original + "\n추가 관찰 50건 중 5xx 0건입니다. [근거-8]",
            "evidence_additions": [{"event_id": metric["event_id"], "ref_label": "근거-8"}]}
    for changes, code in (({"mode": "current"}, 409), ({"previous_request_id": wrong_id}, 409),
                          ({"actor": "second"}, 403), ({"body": original}, 422),
                          ({"evidence_additions": [{"event_id": foreign_id, "ref_label": "근거-8"}]}, 422)):
        assert api.post(endpoint, json={**edit, **changes}).status_code == code
    saved = api.post(endpoint, json=edit).json()
    assert saved["latest_revision"]["revision_no"] == 2 and saved["working_version_editable"]
    assert api.post(endpoint, json=edit).json() == saved
    submit = {"kind": "submit", "actor": "author", "revision_no": 2, "approver": "first",
              "previous_request_id": rejection["request_id"]}
    for reference in (None, wrong_id):
        assert api.post(endpoint, json={**submit, "previous_request_id": reference}).status_code == 409
    result = api.post(endpoint, json=submit).json()
    assert api.post(endpoint, json=submit).json() == result == api.get(endpoint).json()
    new, old = result["requests"]
    assert old == returned["requests"][0]
    assert old["id"] == new["previous_request_id"] and old["id"] != new["id"]
    assert [(step["action"], step["reason_text"]) for step in old["steps"]] == [("next", None), ("reject", rejection["reason"])]
    assert new["status"] == "pending" and new["revision_no"] == 2
    assert [(s["step_no"], s["approver"], s["decision"]) for s in new["steps"]] == [(1, "first", "pending")]
    assert not result["working_version_editable"] and not result["working_evidence_addable"]
    assert api.post(endpoint, json=edit).status_code == 409
    assert api.get(f"{path}/evidence-options", params={"revision_no": 2}).status_code == 409
    current = api.get(path).json()
    assert current["report"]["pending_step"] == 1 and not current["report"].get("rejection_reason")
    after = api.get(f"{path}/versions").json()["versions"]
    assert after[1:] == before and not after[0].get("rejection_reason")
    assert after[0]["body_markdown"] == edit["body"]
    assert after[0]["evidence"][:-1] == before[0]["evidence"]
    citation = after[0]["evidence"][-1]
    assert citation["source_id"] == metric["event_id"] and citation["added_by_author"]
    assert citation["source_status"] == "available" and citation["ref_label"] == "근거-8"


@pytest.mark.parametrize("report_no, edit_body, can_finalize, first_action", [
    ("RPT-I-SEC-20261216-955", False, True, "approve"),
    ("RPT-I-SEC-20261216-955", False, False, "forward"),
    ("RPT-I-INC-20261216-954", True, False, "forward"),
    ("RPT-I-INC-20261216-956", True, False, "forward"),
    ("RPT-I-INC-20261216-957", False, False, "forward"),
])
def test_urgent_ai_review_and_approval(demo_db, monkeypatch, report_no, edit_body, can_finalize, first_action):
    from fastapi import HTTPException
    from fastapi.encoders import jsonable_encoder
    from fastapi.testclient import TestClient

    from app.core.config import settings
    from app.features.watch_demo import home
    from app.features.watch_demo import workflow as report_approval
    from app.features.watch_demo.versions import version_history
    from app.users import service as user_service
    from local_demo import ai_report, preview
    from local_demo.seed_report_document_preview import seed_documents
    from local_demo.seed_urgent_report_comparison import (
        PRACTICE_EVIDENCE_REPORT_NO,
        RESUBMISSION_REPORT_NO,
        REVIEW_SAMPLES,
        review_report_id,
        seed_practice_evidence_events,
        seed_resubmission,
        seed_sample_events,
    )

    class ReadEngine:
        @contextmanager
        def connect(self):
            yield demo_db.connection()

    monkeypatch.setattr(home, "source_engine", ReadEngine)
    monkeypatch.setattr(report_approval, "source_engine", ReadEngine)
    monkeypatch.setattr(settings, "app_env", "local")
    monkeypatch.setattr(settings, "database_url", "postgresql+psycopg://example@localhost:55432/watchnyang_service")
    schema = Path(__file__).resolve().parents[2] / "local_demo" / "report_analysis.sql"
    demo_db.connection().exec_driver_sql(schema.read_text())
    for login_id, display in report_approval.ACTORS.values():
        user = user_service.create_user(
            demo_db, login_id=login_id, email=f"{login_id}@watchnyang.invalid",
            name=f"{display} (로컬 결재)", password=None, commit=False,
        )
        user.is_active = False
    demo_db.flush()

    if can_finalize:
        for code in ("WATCH_REPORT_FIRST", "WATCH_REPORT_FINAL"):
            demo_db.execute(text("INSERT INTO roles(code,name) VALUES (:code,:code) ON CONFLICT (code) DO NOTHING"),
                            {"code": code})
            demo_db.execute(text("""
                INSERT INTO user_roles(user_id,role_id)
                SELECT u.id,r.id FROM users u CROSS JOIN roles r WHERE u.login_id=:login AND r.code=:code
            """), {"login": report_approval.ACTORS["first"][0], "code": code})
    sample = REVIEW_SAMPLES[report_no]
    report_id = review_report_id(report_no)
    document = seed_sample_events(demo_db, sample)
    resubmission = report_no == RESUBMISSION_REPORT_NO
    if resubmission:
        assert seed_resubmission(demo_db, demo_db) == 1
        assert seed_resubmission(demo_db, demo_db) == 0
        document["body"] = demo_db.scalar(text("SELECT body_markdown FROM wn_report_revision WHERE report_id=:id"),
                                           {"id": report_id})
    else:
        document["source_type"] = "ai"
    is_practice = report_no == PRACTICE_EVIDENCE_REPORT_NO
    if is_practice:
        demo_db.connection().exec_driver_sql(schema.with_name("ai_report.sql").read_text())
        ready, _, _ = ai_report.prepare_attempt(demo_db, ReadEngine(), report_no, datetime.now(UTC), False, "openai", None, None)
        assert ready == "ready"
        late_ids = [str(event_id) for event_id in seed_practice_evidence_events(demo_db)]
        assert late_ids == [str(event_id) for event_id in seed_practice_evidence_events(demo_db)]
    if is_practice or resubmission:
        foreign_document = seed_sample_events(demo_db, REVIEW_SAMPLES["RPT-I-INC-20261216-954"])
        foreign_id = str(foreign_document["refs"][-1][1])
    if not resubmission:
        seed_documents(demo_db, (document,), report_ids={report_no: report_id})
    process = report_approval.process_approval
    submit = report_approval.Submit(kind="submit", actor="author", revision_no=1, approver="first")
    with pytest.raises(HTTPException) as early:
        process(demo_db, report_no, submit)
    assert early.value.status_code == 409
    with pytest.raises(HTTPException) as unknown_citation:
        process(demo_db, report_no, report_approval.Confirm(
            kind="confirm", actor="author", confirmed=True, body="근거를 바꾼 본문 [근거-999]",
        ))
    assert unknown_citation.value.status_code == 422

    updated_body = document["body"] + "\n\n담당자가 인용 근거를 확인했습니다. [근거-1]" if edit_body else None
    expected_body = updated_body or document["body"]
    working_edit = None
    confirm = report_approval.Confirm(kind="confirm", actor="author", confirmed=True, body=updated_body)
    connection = demo_db.connection()
    monkeypatch.setattr(preview, "create_engine", lambda *args, **kwargs: connection)
    path = f"/api/watch-demo/reports/{report_no}"
    with TestClient(preview.create_preview_app(), base_url="http://localhost", client=("127.0.0.1", 50000)) as api:
        assert api.post(f"{path}/approval", json=confirm.model_dump()).status_code == 403
        api.headers["Origin"] = "http://localhost:3001"
        saved_response = api.post(f"{path}/approval", json=confirm.model_dump())
        assert saved_response.status_code == 200, saved_response.text
        saved = saved_response.json()
        assert saved["latest_revision"]["status"] == "completed"
        assert saved["requests"] == []
        repeated_save = api.post(f"{path}/approval", json=confirm.model_dump())
        assert repeated_save.json()["latest_revision"]["id"] == saved["latest_revision"]["id"]
        if is_practice:
            saved, working_edit, expected_body, expected_new_body = confirm_working_version_changes(api, path, saved, late_ids, foreign_id)
            assert api.post(f"{path}/approval", json=submit.model_dump()).status_code == 409
            submit = submit.model_copy(update={"revision_no": 2})

        demo_db.execute(text("UPDATE wn_log_demo.incident SET status='mitigating' WHERE incident_id=:id"), {"id": sample.incident})
        assert api.post(f"{path}/approval", json=submit.model_dump()).status_code == 409
        demo_db.execute(text("UPDATE wn_log_demo.incident SET status='resolved' WHERE incident_id=:id"), {"id": sample.incident})
        submit_response = api.post(f"{path}/approval", json=submit.model_dump())
        assert submit_response.status_code == 200, submit_response.text
        submitted = submit_response.json()
        assert submitted == api.post(f"{path}/approval", json=submit.model_dump()).json()
        detail = api.get(path).json()
        assert detail["initial_review_preview"] and detail["approval_preview"]
        assert (detail["report"]["revision_no"], detail["report"]["pending_step"]) == (submit.revision_no, 1)
        if working_edit:
            assert api.get(f"{path}/evidence-options", params={"revision_no": 2}).status_code == 409
            for mode in ("current", "new"):
                assert api.post(f"{path}/approval", json={**working_edit, "mode": mode}).status_code == 409
            assert api.get(path).json()["evidence"] == detail["evidence"]
        assert submitted["first_stage_review"] == {"can_finalize": can_finalize, "second_approvers": ["second"]}
        pending = submitted["requests"][0]
        decision = {"kind": "decision", "actor": "first", "request_id": pending["id"], "step_no": 1}
        assert api.post(f"{path}/approval", json={**decision, "action": first_action,
                        "next_approver": "second"}).status_code == 422
        decision["reviewed"] = True
        assert api.post(f"{path}/approval", json={**decision, "actor": "author", "action": "forward",
                        "next_approver": "second"}).status_code == 403
        assert api.post(f"{path}/approval", json={**decision, "action": "forward",
                        "next_approver": "first"}).status_code == 422
        if not can_finalize:
            assert api.post(f"{path}/approval", json={**decision, "action": "approve"}).status_code == 403

        action = {**decision, "action": first_action}
        if first_action == "forward":
            action["next_approver"] = "second"
        first_result = api.post(f"{path}/approval", json=action)
        assert first_result.status_code == 200, first_result.text
        state = first_result.json()
        assert state == api.post(f"{path}/approval", json=action).json()
        assert state == api.get(f"{path}/approval").json()
        assert state["first_stage_review"] is None
        assert len(state["requests"]) == 1
        decided_request = state["requests"][0]
        decided_steps = [(step["step_no"], step["approver"], step["decision"], step["action"])
                         for step in decided_request["steps"]]
        if first_action == "approve":
            assert decided_request["status"] == state["latest_revision"]["status"] == "approved"
            assert decided_steps == [(1, "first", "approved", "final")]
            assert "body_markdown" not in state["latest_revision"]
            assert "appendix_markdown" not in state["latest_revision"]
            approved_detail = api.get(path)
            assert approved_detail.status_code == api.get(f"{path}/versions").status_code == 403
            assert approved_detail.headers["X-Watch-Approval-Preview"] == "status"
        else:
            assert decided_request["status"] == "pending"
            assert state["latest_revision"]["status"] == "approval_pending"
            assert decided_steps == [(1, "first", "approved", "next"), (2, "second", "pending", None)]
            assert api.get(path).json()["report"]["pending_step"] == 2
            final_action = {**decision, "actor": "second", "step_no": 2, "action": "approve"}
            if resubmission:
                assert state["second_stage_rejectable"]
                check_rejection_and_resubmission(api, path, final_action, detail, foreign_id)
            else:
                assert state["second_stage_review"] is True and state["second_stage_rejectable"] is True
                assert api.post(f"{path}/approval", json={**final_action, "reviewed": False}).status_code == 422
                assert api.post(f"{path}/approval", json={**final_action, "actor": "first"}).status_code == 403
                final_response = api.post(f"{path}/approval", json=final_action)
                assert final_response.status_code == 200, final_response.text
                completed = final_response.json()
                assert completed == api.get(f"{path}/approval").json()
                assert completed == api.post(f"{path}/approval", json=final_action).json()
                assert completed["second_stage_review"] is False
                assert len(completed["requests"]) == 1
                final_request = completed["requests"][0]
                assert final_request["id"] == pending["id"]
                assert completed["latest_revision"]["id"] == saved["latest_revision"]["id"]
                assert final_request["status"] == completed["latest_revision"]["status"] == "approved"
                assert [(step["step_no"], step["approver"], step["decision"], step["action"]) for step in final_request["steps"]] == [
                    (1, "first", "approved", "next"), (2, "second", "approved", "final"),
                ]
                assert all(step["decided_at"] for step in final_request["steps"])
                assert "body_markdown" not in completed["latest_revision"]
                assert "appendix_markdown" not in completed["latest_revision"]
                approved_detail = api.get(path)
                assert approved_detail.status_code == api.get(f"{path}/versions").status_code == 403
                assert approved_detail.headers["X-Watch-Approval-Preview"] == "status"

    assert submitted["latest_revision"]["status"] == "approval_pending"
    assert len(submitted["requests"]) == 1
    request = submitted["requests"][0]
    assert request["requested_by"] == "author"
    assert [(step["step_no"], step["approver"], step["decision"]) for step in request["steps"]] == [(1, "first", "pending")]

    versions = {version["revision_no"]: version for version in version_history(demo_db, report_no)["versions"]}
    original, edited = versions[0], versions[1]
    assert original["status"] == "draft"
    assert original["body_markdown"] == document["body"]
    assert edited["body_markdown"] == expected_body
    if working_edit:
        assert versions[2]["body_markdown"] == expected_new_body
        assert versions[2]["status"] == "approved"
        assert jsonable_encoder(versions[2]["evidence"]) == detail["evidence"]
    assert edited["appendix_markdown"] == original["appendix_markdown"]
    assert [item for item in edited["evidence"] if not item.get("added_by_author")] == original["evidence"]
    assert demo_db.scalar(text("SELECT count(*) FROM wn_delivery_batch")) == 0


@pytest.fixture
def signed_flow(demo_db, client, login, make_user, monkeypatch):
    """Use the normal password/token path; both adapters see the same rolled-back test rows."""
    from app.core.config import settings
    from app.features.watch_demo import home, workflow
    from local_demo.grant_report_roles import grant_report_roles

    class ReadEngine:
        @contextmanager
        def connect(self):
            yield demo_db.connection()

    monkeypatch.setattr(home, "source_engine", ReadEngine)
    monkeypatch.setattr(workflow, "source_engine", ReadEngine)
    monkeypatch.setattr(settings, "app_env", "local")
    monkeypatch.setattr(settings, "database_url", "postgresql+psycopg://example@localhost:55432/watchnyang_service")
    schema = Path(__file__).resolve().parents[2] / "local_demo" / "report_analysis.sql"
    demo_db.connection().exec_driver_sql(schema.read_text())
    for login_id, display in workflow.ACTORS.values():
        make_user(login_id, name=f"{display} (로컬 결재)")
    make_user("otherreader")
    assert grant_report_roles(demo_db) == 3
    assert grant_report_roles(demo_db) == 0
    demo_db.commit()
    headers = {actor: login(account) for actor, (account, _) in workflow.ACTORS.items()}
    headers["other"] = login("otherreader")
    return headers


def test_authenticated_urgent_workflow(demo_db, client, signed_flow, monkeypatch):
    from fastapi.testclient import TestClient

    from local_demo import preview
    from local_demo.seed_urgent_report_comparison import (
        RESUBMISSION_REPORT_NO,
        seed_resubmission,
    )

    seed_resubmission(demo_db, demo_db)
    number = RESUBMISSION_REPORT_NO
    base = f"/api/watch-demo/reports/{number}"
    headers = signed_flow

    def post(role, payload, code=200):
        response = client.post(f"{base}/approval", json=payload, headers=headers[role])
        assert response.status_code == code, response.text
        return response.json()

    def get(role, path="", code=200):
        response = client.get(base + path, headers=headers[role])
        assert response.status_code == code, response.text
        return response.json()

    for path in ("/approval", "/versions", "/evidence-options?revision_no=1"):
        assert client.get(base + path).status_code == 401
        get("other", path, 403)
    confirm = {"kind": "confirm", "confirmed": True}
    assert client.post(base + "/approval", json=confirm).status_code == 401
    assert get("author")["workflow"]["actor"] == "author"
    assert number in [r["report_no"] for r in client.get("/api/watch-demo/reports", headers=headers["author"]).json()["reports"]]
    get("second", "", 404)
    post("other", {**confirm, "actor": "author"}, 403)
    post("first", confirm, 403)
    post("author", {**confirm, "actor": "second"}, 403)
    first = post("author", confirm)
    original = first["latest_revision"]["body_markdown"]
    edited = original + "\n담당자 확인 [근거-1]"
    change = {"kind": "save_working_version", "mode": "current", "revision_no": 1,
              "body": edited, "expected_body": original}
    assert post("author", change)["latest_revision"]["body_markdown"] == edited
    submit = {"kind": "submit", "revision_no": 1, "approver": "first"}
    assert len(first["candidates"]) == 1
    post("author", {**submit, "approver_id": 99999999}, 409)
    submit["approver_id"] = first["candidates"][0]["id"]
    pending = post("author", submit)["requests"][0]
    post("author", change, 409)
    get("second", "/approval", 403)
    get("first", "/evidence-options?revision_no=1", 403)
    assert get("first")["workflow"]["actor"] == "first"
    forward = {"kind": "decision", "request_id": pending["id"], "step_no": 1, "action": "forward",
               "next_approver": "second", "reviewed": True}
    post("author", {**forward, "actor": "first"}, 403)
    post("author", forward, 403)
    post("first", {**forward, "next_approver_id": submit["approver_id"]}, 409)
    forward["next_approver_id"] = get("first", "/approval")["candidates"][0]["id"]
    post("first", forward)
    assert get("second")["workflow"]["actor"] == "second"
    rejection = {"kind": "decision", "request_id": pending["id"], "step_no": 2,
                 "action": "reject", "reviewed": True, "reason": "복구 관찰 자료를 추가해 주세요."}
    post("first", rejection, 403)
    post("second", {**rejection, "reason": " "}, 422)
    post("second", rejection)
    assert get("author")["report"]["rejection_reason"] == rejection["reason"]
    options = get("author", "/evidence-options?revision_no=1")["events"]
    evidence = next(row for row in options if row["event_name"] == "infra.checkout_followup_metric")
    edit = {**change, "mode": "new", "previous_request_id": pending["id"], "expected_body": edited,
            "body": edited + "\n추가 50건 중 오류 0건 [근거-8]",
            "evidence_additions": [{"event_id": evidence["event_id"], "ref_label": "근거-8"}]}
    post("author", {**edit, "mode": "current"}, 409)
    saved = post("author", edit)
    assert saved["latest_revision"]["revision_no"] == 2
    assert post("author", edit) == saved
    resubmit = {**submit, "revision_no": 2, "previous_request_id": pending["id"]}
    latest = post("author", resubmit)
    assert post("author", resubmit) == latest
    new, rejected = latest["requests"]
    assert new["previous_request_id"] == rejected["id"] == pending["id"]
    assert len(new["steps"]) == 1 and new["steps"][0]["decision"] == "pending"
    assert [v["revision_no"] for v in get("second", "/versions")["versions"]] == [1]
    assert get("second", "/approval")["latest_revision"]["revision_no"] == 1
    assert get("second")["report"]["revision_no"] == 1
    assert get("first", "/versions")["versions"][0]["evidence"][-1]["added_by_author"]
    assert get("first", "/approval")["first_stage_review"] is not None
    assert get("author", "/approval")["first_stage_review"] is None
    connection = demo_db.connection()
    monkeypatch.setattr(preview, "create_engine", lambda *args, **kwargs: connection)
    with TestClient(preview.create_preview_app(), base_url="http://localhost", client=("127.0.0.1", 50000)) as ui:
        assert ui.get(base + "/approval").json()["requests"] == latest["requests"]
        assert ui.get(base + "/versions").json() == get("author", "/versions")
    post("first", {**forward, "request_id": new["id"]})
    approve = {**rejection, "request_id": new["id"], "action": "approve", "reason": ""}
    assert post("second", approve)["latest_revision"]["status"] == "approved"
    for role in ("author", "first", "second"):
        assert get(role)["report"]["status"] == "approved"
        assert get(role, "/versions")["versions"][0]["body_markdown"] == edit["body"]
    get("other", "", 403)
    get("other", "/versions", 403)
    post("author", edit, 409)
    assert demo_db.scalar(text("SELECT count(*) FROM wn_delivery_batch")) == 0


def test_signed_selection_assignment_and_role_revocation(demo_db, client, signed_flow):
    from local_demo.seed_urgent_report_comparison import (
        RESUBMISSION_REPORT_NO,
        seed_resubmission,
    )

    seed_resubmission(demo_db, demo_db)
    path = f"/api/watch-demo/reports/{RESUBMISSION_REPORT_NO}/approval"
    author = signed_flow["author"]
    other = signed_flow["other"]
    demo_db.execute(text("""
        INSERT INTO user_roles (user_id, role_id)
        SELECT u.id, r.id FROM users u CROSS JOIN roles r
        WHERE u.login_id IN ('wn_flow_demo_author', 'otherreader')
          AND r.code IN ('WATCH_REPORT_FIRST', 'WATCH_REPORT_FINAL')
    """))
    demo_db.commit()
    demo_db.expire_all()
    other_id = demo_db.scalar(text("SELECT id FROM users WHERE login_id='otherreader'"))
    confirmed = client.post(path, headers=author, json={"kind": "confirm", "confirmed": True}).json()
    assert len(confirmed["candidates"]) == 2
    assert other_id in [person["id"] for person in confirmed["candidates"]]
    submit = {"kind": "submit", "revision_no": 1, "approver": "first"}
    assert client.post(path, headers=author, json=submit).status_code == 409
    pending = client.post(path, headers=author, json={**submit, "approver_id": other_id}).json()["requests"][0]
    assert client.get(path, headers=signed_flow["first"]).status_code == 403
    assigned = client.get(path, headers=other).json()
    assert assigned["actor"] == "first"
    assert len(assigned["candidates"]) == 1 and assigned["candidates"][0]["id"] != other_id
    forward = {"kind": "decision", "request_id": pending["id"], "step_no": 1,
               "action": "forward", "next_approver": "second", "reviewed": True}
    assert client.post(path, headers=signed_flow["first"], json=forward).status_code == 403
    demo_db.execute(text("""
        DELETE FROM user_roles WHERE user_id=:id AND role_id=(
            SELECT id FROM roles WHERE code='WATCH_REPORT_FIRST'
        )
    """), {"id": other_id})
    demo_db.commit()
    demo_db.expire_all()
    assert client.post(path, headers=other, json=forward).status_code == 403
    assert client.get(path, headers=author).json()["requests"][0] == pending


def test_signed_daily_report_and_restricted_approval(demo_db, client, signed_flow):
    from local_demo.ai_report import daily_report_id
    from local_demo.seed_report_document_preview import seed_documents

    number = "RPT-D-20261220"
    seed_documents(demo_db, [{"number": number, "kind": "daily", "day": date(2026, 12, 20),
                             "incident": None, "stage": None, "title": "일일보고서", "generated": datetime.now(UTC),
                             "body": "일일 요약 [근거-1]", "appendix": "상세 기록", "source_type": "system",
                             "refs": [("event", uuid4(), "테스트 로그")]}], report_ids={number: daily_report_id(number)})
    path = f"/api/watch-demo/reports/{number}/approval"
    author = signed_flow["author"]
    assert client.post(path, headers=author, json={"kind": "confirm", "confirmed": True}).status_code == 200
    submitted = client.post(path, headers=author, json={"kind": "submit", "approver": "first", "revision_no": 1}).json()
    decision = {"kind": "decision", "request_id": submitted["requests"][0]["id"], "step_no": 1, "action": "approve", "reviewed": True}
    assert client.post(path, headers=signed_flow["second"], json=decision).status_code == 403
    assert client.post(path, headers=signed_flow["first"], json=decision).status_code == 403
    demo_db.execute(text("""
        INSERT INTO user_roles(user_id,role_id)
        SELECT u.id,r.id FROM users u CROSS JOIN roles r
        WHERE u.login_id='wn_flow_demo_first' AND r.code='WATCH_REPORT_FINAL'
    """))
    demo_db.commit()
    demo_db.expire_all()
    assert client.post(path, headers=signed_flow["first"], json=decision).json()["latest_revision"]["status"] == "approved"
    assert client.get(path, headers=signed_flow["other"]).status_code == 403


@pytest.mark.parametrize("number,domain", [
    ("RPT-D-20261218", None),
    ("RPT-I-SEC-20261221-861", "security"),
    ("RPT-I-INC-20261221-862", "infrastructure"),
])
def test_unregistered_report_with_login(demo_db, client, signed_flow, make_user, login, monkeypatch, number, domain):
    """Independent IDs and ordinary accounts, without any registration in the demo catalog."""
    from fastapi.testclient import TestClient

    from local_demo import preview

    db = demo_db
    incident = number.removeprefix("RPT-I-") if domain else None
    report_id, original, event_id = uuid4(), uuid4(), uuid4()
    if incident:
        db.execute(text("""
            INSERT INTO wn_log_demo.incident
                (incident_id,domain,title,service,environment,status,detected_at,resolved_at)
            VALUES (:incident,:domain,'신규 사건','unregistered','demo','resolved',now()-interval '5 min',now())
        """), {"incident": incident, "domain": domain})
        db.execute(text("""
            INSERT INTO wn_log_demo.event
                (event_id,timestamp,observed_at,schema_version,service,environment,source,category,
                 event_name,level,outcome,summary)
            VALUES (:event,now(),now(),'1.0','unregistered','demo','new-source',:domain,
                    'recovered','INFO','success','복구 확인')
        """), {"event": event_id, "domain": domain})
        db.execute(text("""
            INSERT INTO wn_log_demo.incident_event(incident_id,event_id,link_type)
            VALUES (:incident,:event,'recovery')
        """), {"incident": incident, "event": event_id})
    db.execute(text("""
        INSERT INTO wn_report(id,report_no,kind,report_date,incident_id,title)
        VALUES (:id,:number,:kind,:day,:incident,'신규 보고서')
    """), {"id": report_id, "number": number, "kind": "incident" if domain else "daily",
           "day": None if domain else date(2026, 12, 18), "incident": incident})
    db.execute(text("""
        INSERT INTO wn_report_revision(id,report_id,revision_no,title,body_markdown,report_stage,source_type)
        VALUES (:id,:report,0,'신규 보고서','최초 분석 [근거-1]',:stage,'ai')
    """), {"id": original, "report": report_id, "stage": "final" if domain else None})
    db.execute(text("""
        INSERT INTO wn_report_evidence(id,revision_id,ref_label,source_system,source_type,source_id,masked_excerpt)
        VALUES (gen_random_uuid(),:id,'근거-1','local_demo',:kind,:source,'신규 근거')
    """), {"id": original, "kind": "incident" if incident else "event", "source": incident or str(event_id)})
    users = {}
    for name, code in (("writer", "WATCH_REPORT_AUTHOR"), ("first", "WATCH_REPORT_FIRST"),
                       ("second", "WATCH_REPORT_FINAL")):
        user = make_user(f"newreport{name}")
        users[name] = user.id
        db.execute(text("""
            INSERT INTO user_roles(user_id,role_id) SELECT :uid,id FROM roles WHERE code=:code
        """), {"uid": user.id, "code": code})
    db.commit()
    headers = {name: login(f"newreport{name}") for name in users}
    base = "/api/watch-demo/reports/" + number

    def get(name, suffix=""):
        res = client.get(base + suffix, headers=headers[name])
        assert res.status_code == 200, res.text
        return res.json()

    def post(name, payload, expected=200):
        res = client.post(base + "/approval", json=payload, headers=headers[name])
        assert res.status_code == expected, res.text
        return res.json()

    assert number in {item["report_no"] for item in client.get(
        "/api/watch-demo/reports", headers=headers["writer"]).json()["reports"]}
    assert get("writer")["workflow"]["initial_review"]
    assert client.get(base, headers=headers["first"]).status_code == 404
    confirm = {"kind": "confirm", "confirmed": True, "body": "담당자 검토 [근거-1]"}
    connection = db.connection()
    monkeypatch.setattr(preview, "create_engine", lambda *args, **kwargs: connection)
    with TestClient(preview.create_preview_app(), base_url="http://localhost", client=("127.0.0.1", 50000)) as ui:
        assert ui.get(base + "/versions").status_code == 404
        assert ui.post(base + "/approval", json={**confirm, "actor": "author"},
                       headers={"Origin": "http://localhost:3001"}).status_code == 404

    if domain:
        db.execute(text("UPDATE wn_report_revision SET report_stage='progress' WHERE id=:id"), {"id": original})
        post("writer", confirm, 404)
        db.execute(text("UPDATE wn_report_revision SET report_stage='final' WHERE id=:id"), {"id": original})
    assert post("writer", confirm)["latest_revision"]["revision_no"] == 1
    assert client.post(base + "/approval", headers=signed_flow["author"], json=confirm).status_code == 403
    submit = {"kind": "submit", "revision_no": 1, "approver": "first", "approver_id": users["first"]}
    if domain:
        db.execute(text("UPDATE wn_log_demo.incident_event SET link_type='action' WHERE event_id=:event"), {"event": event_id})
        post("writer", submit, 409)
        db.execute(text("UPDATE wn_log_demo.incident_event SET link_type='recovery' WHERE event_id=:event"), {"event": event_id})
        events = get("writer", "/evidence-options?revision_no=1")["events"]
        assert [row["event_id"] for row in events] == [str(event_id)]
    request = post("writer", submit)["requests"][0]
    assert post("writer", submit)["requests"][0]["id"] == request["id"]
    approve = {"kind": "decision", "request_id": request["id"], "step_no": 1, "action": "approve", "reviewed": True}
    assert not get("first", "/approval")["first_stage_review"]["can_finalize"]
    post("first", approve, 403)
    post("writer", approve, 403)
    assert client.post(base + "/approval", json=approve, headers=signed_flow["first"]).status_code == 403
    if domain == "security":
        post("first", {**approve, "action": "reject", "reason": " "}, 422)
        post("first", {**approve, "action": "reject", "reason": "복구 확인 내용 보완"})
        correction = {"kind": "save_working_version", "mode": "new", "revision_no": 1,
                      "previous_request_id": request["id"], "expected_body": confirm["body"],
                      "body": "복구 확인 [근거-1] [근거-2]",
                      "evidence_additions": [{"event_id": str(event_id), "ref_label": "근거-2"}]}
        post("writer", correction)
        submission = post("writer", {**submit, "revision_no": 2, "previous_request_id": request["id"]})
        current, previous = submission["requests"]
        assert current["previous_request_id"] == previous["id"] == request["id"]
        assert previous["steps"][0]["reason_text"] == "복구 확인 내용 보완"
        assert current["steps"][0]["step_no"] == 1
        assert get("first")["evidence"][-1]["added_by_author"]
        db.execute(text("""
            INSERT INTO user_roles(user_id,role_id) SELECT :uid,id FROM roles WHERE code='WATCH_REPORT_FINAL'
        """), {"uid": users["first"]})
        db.commit()
        db.expire_all()
        assert get("first", "/approval")["first_stage_review"]["can_finalize"]
        post("first", {**approve, "request_id": current["id"]})
    else:
        forward = {**approve, "action": "forward", "next_approver": "second", "next_approver_id": users["second"]}
        post("first", {**forward, "reviewed": False}, 422)
        post("first", forward)
        assert get("second", "/approval")["second_stage_rejectable"]
        post("second", {**approve, "step_no": 2})
        assert get("second")["report"]["status"] == "approved"
    assert get("writer")["report"]["status"] == get("first")["report"]["status"] == "approved"
    history = get("writer", "/versions")["versions"]
    assert history[-1]["body_markdown"] == "최초 분석 [근거-1]"
    assert history[-1]["evidence"][0]["source_id"] == (incident or str(event_id))
    assert len(history) == (3 if domain == "security" else 2)
    assert db.scalar(text("SELECT count(*) FROM wn_delivery_batch")) == 0


def test_legacy_analysis_and_new_review_share_history(demo_db, client, signed_flow, monkeypatch):
    """Existing stored analysis inputs still lead to a reviewable, citable 001."""
    import json

    from app.features.watch_demo import analysis, home
    from local_demo.report_analysis import LATE_ID, seed_late_log
    from local_demo.seed_infra_urgent_preview import (
        INCIDENT_NO,
        REPORT_ID,
        REPORT_NO,
        SOURCE,
        build_document,
        seed_incident,
    )
    from local_demo.seed_report_document_preview import seed_documents

    monkeypatch.setattr(analysis, "source_engine", home.source_engine)
    db = demo_db
    seed_incident(db)
    document = build_document(db)
    seed_documents(db, [document], report_ids={REPORT_NO: REPORT_ID})
    original = db.scalar(text("SELECT id FROM wn_report_revision WHERE report_id=:id"), {"id": REPORT_ID})
    inputs = analysis.source_logs(db, incident_id=INCIDENT_NO, initial_source=SOURCE)
    assert len(inputs) == 25
    db.execute(text("""
        INSERT INTO wn_report_demo.analysis_input(revision_id,input_no,logs) VALUES (:id,1,CAST(:logs AS jsonb))
    """), {"id": original, "logs": json.dumps(inputs)})
    seed_late_log(db)
    path = f"/api/watch-demo/reports/{REPORT_NO}"
    author = signed_flow["author"]
    assert client.get(path, headers=author).json()["workflow"]["analysis"]
    attempt = str(uuid4())
    response = client.post(path + "/analysis", headers=author, json={"request_id": attempt, "mode": "latest"})
    assert response.status_code == 200, response.text
    late = response.json()["candidate"]["added_evidence"]
    assert [(item["ref_label"], item["id"]) for item in late] == [("근거-10", str(LATE_ID))]
    assert client.post(path + "/versions", headers=author, json={"attempt_id": attempt}).json()["revision_no"] == 1
    saved, first = client.get(path + "/versions", headers=author).json()["versions"]
    assert len(first["evidence"]) == 9 and len(saved["evidence"]) == 10
    assert not any(item.get("added_by_author") for item in saved["evidence"])
    assert client.get(path + "/approval", headers=author).json()["working_version_editable"]


def test_daily_edit_uses_frozen_input_and_keeps_citations(demo_db, client, signed_flow):
    from local_demo import ai_report
    from local_demo.report_inputs import daily_window, read_logs
    from local_demo.seed_report_document_preview import seed_documents

    db = demo_db
    db.connection().exec_driver_sql((Path(__file__).resolve().parents[2] / "local_demo/ai_report.sql").read_text())
    day = date(2026, 12, 23)
    start, end, cutoff = daily_window(day)
    number = f"RPT-D-{day:%Y%m%d}"
    path = "/api/watch-demo/reports/" + number
    author = signed_flow["author"]
    security, event, late, outside = [uuid4() for _ in range(4)]
    db.execute(text("""
        CREATE TABLE public.sec_event_log(event_id uuid, incident_id text, service_id text, occurred_at timestamptz,
            received_at timestamptz, event_name text, level text)
    """))
    db.execute(text("""
        INSERT INTO public.sec_event_log VALUES (:event,NULL,'maemusae-api',:start,:cutoff,'login.blocked','WARN')
    """), {"event": security, "start": start, "cutoff": cutoff})
    insert = text("""
        INSERT INTO wn_log_demo.event(event_id,timestamp,observed_at,schema_version,service,environment,
                source,category,event_name,level,outcome,summary)
        VALUES (:id,:at,:at,'1.0','maemusae-api','demo','example','application','recovered','INFO',
                'success','복구 확인 token=test-private')
    """)
    db.execute(insert, {"id": event, "at": start})
    rows = read_logs(db, start, end, cutoff)
    ready, _, attempt = ai_report.prepare_attempt(db, None, number, cutoff, False, "openai", None, None, daily_logs=rows)
    assert ready == "ready"
    db.execute(insert, {"id": late, "at": start})
    db.execute(insert, {"id": outside, "at": end})
    seed_documents(db, [{"number": number, "kind": "daily", "day": day, "incident": None, "stage": None,
                         "title": "일일보고서", "generated": cutoff, "body": "최초 분석 [근거-1]", "appendix": "별첨",
                         "refs": [("event", event, "복구 확인")]}], report_ids={number: ai_report.daily_report_id(number)})
    revision = db.scalar(text("SELECT id FROM wn_report_revision WHERE report_id=:rid"),
                         {"rid": ai_report.daily_report_id(number)})
    ai_report.finish_attempt(db, number, attempt, revision=revision)
    db.commit()

    def post(payload, status=200):
        res = client.post(path + "/approval", headers=author, json=payload)
        assert res.status_code == status, res.text
        return res.json()

    def versions():
        return client.get(path + "/versions", headers=author).json()["versions"]

    original, = versions()
    saved = post({"kind": "confirm", "confirmed": True})
    assert saved["working_evidence_addable"]
    options = client.get(path + "/evidence-options?revision_no=1", headers=author)
    assert {row["event_id"] for row in options.json()["events"]} == {str(event), str(security)}
    assert "test-private" not in options.text
    body = "인증 차단 [근거-2] 이후 복구 확인 [근거-1]"
    edit = {"kind": "save_working_version", "revision_no": 1, "mode": "current",
            "expected_body": original["body_markdown"], "body": body}
    for candidate in (outside, late, event, security):
        result = post({**edit, "evidence_additions": [{"event_id": str(candidate), "ref_label": "근거-2"}]},
                      200 if candidate == security else 422)
    assert result["latest_revision"]["id"] == saved["latest_revision"]["id"]
    newer = {**edit, "mode": "new", "expected_body": body, "body": body + " · 담당자 검토 완료"}
    assert post(newer) == post(newer)
    second, first, untouched = versions()
    assert untouched == original
    assert (first["body_markdown"], second["body_markdown"]) == (body, newer["body"])
    assert len(first["evidence"]) == 2 and first["evidence"] == second["evidence"]
    added = second["evidence"][-1]
    assert added["added_by_author"] and added["source_type"] == "security_event"
    assert added["source_status"] == "available" and added["source_id"] == str(security)
    assert client.get(path + "/evidence-options?revision_no=1", headers=author).status_code == 409


def test_daily_ai_uses_lookup_rows_and_freezes_ids(demo_db):
    from datetime import timedelta

    from local_demo import ai_report
    from local_demo.daily_report import report_window
    from local_demo.report_inputs import daily_window, read_logs

    db = demo_db
    db.connection().exec_driver_sql((Path(__file__).resolve().parents[2] / "local_demo/ai_report.sql").read_text())
    start, end, cutoff = daily_window(date(2026, 12, 21))
    tick = timedelta(microseconds=1)
    assert report_window(cutoff - tick) is None
    assert report_window(cutoff) == (start, end, cutoff)

    def add(when, received, environment="demo"):
        event = uuid4()
        db.execute(text("""
            INSERT INTO wn_log_demo.event
                (event_id, timestamp, observed_at, schema_version, service, environment, source,
                 category, event_name, level, outcome, summary, attributes)
            VALUES (:id,:at,:received,'1.0','maemusae-api',:env,'previously-unknown',
                    'infrastructure','monitor.lag','WARN','unknown','지연 12건 token=private-value',
                    jsonb_build_object('raw','internal-only'))
        """), {"id": event, "at": when, "received": received, "env": environment})
        return event

    first = add(start, start)
    last = add(end - tick, cutoff)
    add(end, cutoff)
    add(start - tick, start)
    add(start, cutoff + tick)
    add(start, start, "other")
    assert db.scalar(text("SELECT to_regclass('public.sec_event_log')")) is None
    db.execute(text("""
        CREATE TABLE public.sec_event_log (event_id uuid, incident_id text, service_id text, occurred_at timestamptz,
            received_at timestamptz, event_name text, level text)
    """))
    security = uuid4()
    for event in (first, security):
        db.execute(text("""
            INSERT INTO public.sec_event_log VALUES (:event,'SEC-20261221-135','maemusae-api',
                :at,:received,'security.auth_event','INFO')
        """), {"event": event, "at": start + tick, "received": cutoff})
    rows = read_logs(db, start, end, cutoff)
    assert [row["event_id"] for row in rows] == [first, security, last]
    add(start + tick, cutoff)
    number = "RPT-D-20261221"
    ready, snapshot, attempt = ai_report.prepare_attempt(db, None, number, cutoff, False, "openai", None, None,
                                                        daily_logs=rows)
    assert ready == "ready"
    assert [row["source_id"] for row in snapshot["sources"]] == [str(first), str(security), str(last)]
    assert all(x not in snapshot["request_text"] for x in ("internal-only", "private-value", str(first), str(security)))
    ai_report.finish_attempt(db, number, attempt, error="LLM_TIMEOUT")
    ready, retry, second = ai_report.prepare_attempt(db, None, number, cutoff, True, "openai", None, None)
    assert second == 2 and retry == snapshot
    analysis = ai_report.DraftAnalysis(summary=[{"text": "보안 기록 조회", "ref_ids": ["L02"]}],
                                       findings=[], actions=[], review=[])
    draft = ai_report.render_draft(retry, analysis, cutoff)
    assert draft["refs"][0][:2] == ("security_event", str(security))


@pytest.mark.parametrize("index,incident_id", [(0, "SEC-20261216-131"), (1, "INC-20261216-821")])
def test_ai_cards_use_database_incident_and_linked_logs(demo_db, index, incident_id):
    import json
    from dataclasses import replace

    from app.llm.errors import LLMError
    from local_demo.ai_report import capture, render_draft
    from local_demo.report_inputs import InputUnavailable
    from local_demo.seed_urgent_report_comparison import SAMPLES, seed_sample_events
    from local_demo.urgent_ai import UrgentAnalysis, recovery_still_valid

    db = demo_db
    sample = replace(SAMPLES[index], incident=incident_id, title="아직 등록하지 않은 새 사건")
    seed_sample_events(db, sample)
    seed_sample_events(db, SAMPLES[1-index])
    db.execute(text("UPDATE wn_log_demo.incident SET status='closed' WHERE incident_id=:id"), {"id": incident_id})
    db.execute(text("""
        UPDATE wn_log_demo.event SET source='different-collector',summary='원본 확인 기록'
        WHERE event_id IN (SELECT event_id FROM wn_log_demo.incident_event WHERE incident_id=:id AND link_type='evidence')
    """), {"id": incident_id})

    class Source:
        @contextmanager
        def connect(self):
            yield db.connection()

    now = datetime.now(UTC)
    payload = capture(Source(), sample.report_no, now, "openai")
    sources = json.loads(payload["sources"])
    assert sources[0]["source_id"] == incident_id
    assert len(sources) == 1+len(sample.events)
    assert "원본 확인 기록" in payload["request_text"]
    snapshot = dict(payload, sources=sources, sample_day=payload["day"], report_no=sample.report_no, incident_id=incident_id)
    refs = {row["role"]: row["ref"] for row in sources}
    output = UrgentAnalysis(
        detection={"text": "탐지 확인", "ref_ids": [refs["detection"]]},
        judgment={"text": "추가 확인 필요", "ref_ids": [refs["evidence"]]},
        impact={"ref_ids": [refs["evidence"]]},
        response={"text": "복구 확인", "ref_ids": [refs["action"], refs["recovery"]]},
        review={"text": "조치 이력 검토", "ref_ids": [refs["action"]]},
    )
    draft = render_draft(snapshot, output, now)
    assert draft["title"] == sample.title and draft["incident"] == incident_id and draft["stage"] == "final"
    assert {ref[1] for ref in draft["refs"]} == {item["source_id"] for item in sources}
    output.response.ref_ids = [refs["action"]]
    with pytest.raises(LLMError, match="근거"):
        render_draft(snapshot, output, now)
    assert recovery_still_valid(db, snapshot)
    db.execute(text("UPDATE wn_log_demo.incident SET status='mitigating' WHERE incident_id=:id"), {"id": incident_id})
    assert not recovery_still_valid(db, snapshot)
    with pytest.raises(InputUnavailable):
        capture(Source(), sample.report_no, now, "openai")
    db.execute(text("UPDATE wn_log_demo.incident SET status='resolved' WHERE incident_id=:id"), {"id": incident_id})
    db.execute(text("""
        UPDATE wn_log_demo.incident_event SET link_type='context' WHERE incident_id=:id AND link_type='recovery'
    """), {"id": incident_id})
    assert not recovery_still_valid(db, snapshot)
    with pytest.raises(InputUnavailable):
        capture(Source(), sample.report_no, now, "openai")

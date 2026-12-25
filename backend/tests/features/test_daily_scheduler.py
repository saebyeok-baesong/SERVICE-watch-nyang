"""A production-mode worker using only synthetic rows in a rollback-only test DB."""

import json
from contextlib import nullcontext
from datetime import UTC, date, timedelta
from pathlib import Path
from secrets import token_urlsafe
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import text

from app.core.config import settings
from app.features.ops import daily
from app.features.ops.client import get_client, utc
from app.features.watch_demo.home import read_home_collection_overview
from app.features.watch_reports import ai_report, daily_report, daily_scheduler
from app.features.watch_reports.report_inputs import daily_window
from app.llm.config import llm_settings

DAY = date(2026, 12, 23)
START, END, CUTOFF = daily_window(DAY)
NUMBER = "RPT-D-20261223"
TICK = timedelta(microseconds=1)


@pytest.fixture
def worker(production, db, monkeypatch, fake_llm):
    conn = db.get_bind()
    monkeypatch.setattr(conn, "begin", conn.begin_nested)
    engine = SimpleNamespace(connect=lambda: nullcontext(conn), dispose=lambda: None)
    monkeypatch.setattr(daily_scheduler, "create_engine", lambda url, **kwargs: engine)
    monkeypatch.setattr(llm_settings, "openai_api_key", token_urlsafe())
    monkeypatch.setattr(llm_settings, "llm_base_url", "")
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    return engine


def sample_events():
    kinds = (
        [("infrastructure", "infra.status")] * 3
        + [("security", "security.event")] * 2
        + [("application", "auth.login_failed")] * 2
        + [("application", "http.request_completed")] * 4
        + [("audit", "report.viewed")]
    )
    return [
        {"id": uuid4(), "at": START + timedelta(minutes=i + 1), "category": category,
         "name": name, "level": "INFO", "outcome": "success", "summary": f"검증용 기록 {i + 1}",
         "attributes": json.dumps({"http_status_code": 503 if i == 7 else 200} if name.startswith("http.") else {})}
        for i, (category, name) in enumerate(kinds)
    ]


def add_event(db, row, dataset, *, received=None):
    data = {
        "event_id": str(row["id"]), "category": row["category"], "environment": dataset,
        "service": "maemusae-api", "event_name": row["name"], "level": row["level"],
        "outcome": row["outcome"], "summary": row["summary"],
        "attributes": {**json.loads(row["attributes"]), "internal_only": "must-not-send"},
    }
    params = {**row, "received": received or row["at"], "payload": json.dumps(data)}
    if row["category"] == "security":
        sql = """
            INSERT INTO wn_log.sec_event_log(event_id,occurred_at,received_at,service_id,event_name,level,payload)
            VALUES (:id,:at,:received,'maemusae-api',:name,:level,CAST(:payload AS jsonb))
        """
    elif row["category"] == "infrastructure":
        sql = """
            INSERT INTO wn_log.inf_telemetry(type,time,received_at,data)
            VALUES ('log',:at,:received,CAST(:payload AS jsonb))
        """
    else:
        sql = """
            INSERT INTO wn_log.inf_service_event(event_id,occurred_at,event_received_at,service,event_name,level,payload)
            VALUES (:id,:at,:received,'maemusae-api',:name,:level,CAST(:payload AS jsonb))
        """
    db.execute(text(sql), params)


def response():
    return {"summary": [{"text": "인프라와 보안 기록 확인", "ref_ids": ["L01", "L12"]}],
            "findings": [], "actions": [], "review": []}


def login_author(db, make_user, login):
    user = make_user("reportwriter")
    db.execute(text("""
        INSERT INTO user_roles(user_id,role_id) SELECT :uid,id FROM roles WHERE code='WATCH_REPORT_AUTHOR'
    """), {"uid": user.id})
    db.commit()
    return login("reportwriter")


def ops_event(category, received=CUTOFF):
    return {"received_at": utc(received), "incident_ids": [], "event": {
        "event_id": str(uuid4()), "category": category, "environment": "production",
        "timestamp": utc(START + timedelta(hours=1)), "service": "maemusae-api",
        "level": "WARN", "event_name": "sample.event", "attributes": {"secret": "never-send"},
    }}


def ops_page(*events, total=None, cursor=None):
    return httpx.Response(200, json={
        "start": utc(START), "end": utc(END), "total": len(events) if total is None else total,
        "events": events, "next_cursor": cursor,
    })


@pytest.fixture
def ops_pages(worker, db, monkeypatch):
    monkeypatch.setattr(settings, "ops_api_fullstack_token", SecretStr(token_urlsafe()))
    data = json.loads((Path(__file__).parent / "fixtures/ops/hours.json").read_text())
    data.update(start=utc(START), end=utc(END), computed_at=utc(END + timedelta(minutes=10)))
    data["total"].update(start=utc(START), end=utc(END))
    data["series"] += [data["series"][0].copy() for _ in range(19)]
    for hour, bucket in enumerate(data["series"]):
        bucket.update(start=utc(START+timedelta(hours=hour)), end=utc(START+timedelta(hours=hour+1)))

    pages = []

    def read(url, *, params, **kwargs):
        if url.endswith("/metrics/summary"):
            return httpx.Response(200, json=data)
        assert url.endswith("/events") and params["service"] == "maemusae-api"
        cursor, result = pages.pop(0)
        assert params.get("cursor") == cursor
        return result

    monkeypatch.setattr(httpx, "get", read)
    assert daily.collect(db, END+timedelta(minutes=10), get_client()) == "saved"
    db.commit()
    return pages


def test_ops_collection_to_revision_with_metric_evidence(
    worker, db, production, fake_llm, make_user, login, ops_pages,
):
    make_user("opswriter", admin=True)
    writer = login("opswriter")
    infra, security = ops_event("infrastructure"), ops_event("security", CUTOFF - TICK)
    late = ops_event("security", CUTOFF + TICK)
    ops_pages.extend([(None, ops_page(infra, total=3, cursor="next")), ("next", ops_page(security, late, total=3))])
    fake_llm.responses.append({"summary": [{"text": "집계와 이벤트 확인", "ref_ids": ["L01", "L02", "M01"]}],
                               "findings": [], "actions": [], "review": []})
    assert daily_report.run_daily(worker, CUTOFF) == ("created", NUMBER)
    assert daily_report.run_daily(worker, CUTOFF) == ("existing", NUMBER)
    assert not ops_pages and "never-send" not in str(fake_llm.calls)
    assert db.scalar(text("SELECT event_received_at FROM wn_log.inf_service_event")) == CUTOFF
    assert db.scalar(text("SELECT count(*) FROM wn_log.sec_event_log")) == 1
    stored = production.get("/api/watch/logs", headers=writer).json()
    assert {item["event_id"] for item in stored["items"]} == {
        infra["event"]["event_id"], security["event"]["event_id"],
    }
    res = production.get("/api/watch/reports/" + NUMBER, headers=writer)
    assert res.status_code == 200
    evidence = res.json()["evidence"]
    assert all(item["source_status"] == "available" for item in evidence)
    assert len([item for item in evidence if item["source_type"] == "metric_aggregate"]) == 4
    assert {item["source_id"] for item in evidence if item["source_type"] == "event"} == {
        infra["event"]["event_id"], security["event"]["event_id"],
    }
    assert "로그인 실패 9건" in res.json()["report"]["appendix_markdown"]


@pytest.mark.parametrize("category", ["infrastructure", "security", None, "late"])
def test_completed_ops_zero_counts_are_cited_in_daily_draft(
    worker, db, production, fake_llm, make_user, login, ops_pages, category,
):
    writer = login_author(db, make_user, login)
    events = []
    if category == "late":
        events.append(ops_event("security", CUTOFF + TICK))
    elif category:
        events.append(ops_event(category))
    ops_pages.append((None, ops_page(*events)))
    fake_llm.responses.append(dict(response(), summary=[{"text": "전일 이벤트 집계 확인", "ref_ids": ["M01"]}]))

    assert daily_report.run_daily(worker, CUTOFF) == ("created", NUMBER)
    assert daily_report.run_daily(worker, CUTOFF) == ("existing", NUMBER)
    assert not ops_pages and len(fake_llm.calls) == 1
    overview = read_home_collection_overview(db, now=CUTOFF, dataset="production")
    assert overview["status"] == "complete" and overview["basis_date"] == DAY.isoformat()
    targets = {row["target"]: row for row in overview["collections"]}
    path = "/api/watch/reports/" + NUMBER
    detail = production.get(path, headers=writer).json()
    assert detail["report"]["revision_no"] == 0 and detail["report"]["status"] == "draft"
    appendix = detail["report"]["appendix_markdown"]
    metrics = {item["source_id"]: item for item in detail["evidence"] if item["source_type"] == "metric_aggregate"}
    zeros = dict(db.execute(text("""
        SELECT c.category, m.id FROM wn_log.daily_metric m JOIN wn_log.daily_collection c ON m.collection_id=c.id
        WHERE m.metric_name='event_count' AND m.value=0 AND c.category IN ('security','infrastructure')
    """)).all())
    for area, name in (("security", "보안"), ("infrastructure", "인프라")):
        assert targets[area]["status"] == "complete" and targets[area]["count"] == int(category == area)
        if category != area:
            assert targets[area]["last_received_at"] is None
            assert metrics[str(zeros[area])]["source_status"] == "available"
            assert f"{name} 이벤트 0건 [근거-" in appendix
        else:
            assert area not in zeros
    if len(zeros) == 2:
        assert json.loads(fake_llm.calls[0][-1].content)["events"] == []
        assert len(metrics) == len(detail["evidence"]) and "## 주요 기록" not in appendix
        analysis = production.get(path + "/analysis", headers=writer)
        assert analysis.status_code == 200
        history = analysis.json()
        assert history["original"]["logs"] == []
        assert {item["source_id"] for item in history["evidence"]} == set(metrics)


@pytest.mark.parametrize(("failure", "code"), [
    ("unavailable", "OPS_UNAVAILABLE"),
    ("second_page", "OPS_UNAVAILABLE"),
    ("truncated", "OPS_EVENT_INCOMPLETE"),
    ("repeated_cursor", "OPS_EVENT_CURSOR"),
    ("storage", "OPS_EVENT_NOT_STORED"),
])
def test_incomplete_ops_read_is_never_a_successful_zero(worker, db, fake_llm, ops_pages, failure, code):
    infra = ops_event("infrastructure")
    if failure == "unavailable":
        ops_pages.append((None, httpx.Response(503)))
    elif failure == "truncated":
        ops_pages.append((None, ops_page(total=1)))
    elif failure == "storage":
        # A conflicting demo UUID is preserved, and cannot count as a stored production event.
        demo = sample_events()[3]
        add_event(db, demo, "demo")
        db.commit()
        security = ops_event("security")
        security["event"]["event_id"] = str(demo["id"])
        ops_pages.append((None, ops_page(security)))
    else:
        ops_pages.append((None, ops_page(infra, total=2, cursor="next")))
        second = (httpx.Response(503) if failure == "second_page"
                  else ops_page(ops_event("security"), total=2, cursor="next"))
        ops_pages.append(("next", second))
    with pytest.raises(RuntimeError, match=code):
        daily_report.run_daily(worker, CUTOFF)
    assert not ops_pages and not fake_llm.calls
    overview = read_home_collection_overview(db, now=CUTOFF, dataset="production")
    assert overview["status"] == "failed" and overview["collections"] == [] and overview["basis_date"] is None
    assert not db.scalar(text("SELECT count(*) FROM wn_log.daily_collection"))
    assert not db.scalar(text("SELECT count(*) FROM wn_log.inf_service_event"))
    assert db.scalar(text("SELECT count(*) FROM wn_log.sec_event_log")) == int(failure == "storage")
    assert not db.scalar(text("SELECT count(*) FROM wn_reporting.ai_report_input"))
    assert not db.scalar(text("SELECT count(*) FROM wn_report"))


def test_ops_retry_creates_one_draft_only_after_a_complete_empty_read(worker, db, ops_pages, fake_llm):
    ops_pages.extend([(None, httpx.Response(503)), (None, ops_page())])
    fake_llm.responses.append(dict(response(), summary=[{"text": "전일 이벤트 집계 확인", "ref_ids": ["M01", "M02"]}]))
    now = CUTOFF

    def before_retry(seconds):
        nonlocal now
        assert now == CUTOFF and seconds == 60 and not fake_llm.calls
        assert db.scalar(text("SELECT status FROM wn_log.daily_lookup_run")) == "failed"
        now += timedelta(seconds=seconds)

    assert daily_report.run_scheduler(worker, watch=False, clock=lambda: now, wait=before_retry) == 0
    assert not ops_pages and len(fake_llm.calls) == 1
    assert db.scalar(text("SELECT status FROM wn_log.daily_lookup_run")) == "complete"
    assert db.scalar(text("SELECT count(*) FROM wn_report_revision")) == 1


def test_missing_ops_http_summary_cannot_be_treated_as_zero(worker, db, fake_llm, monkeypatch):
    monkeypatch.setattr(settings, "ops_api_fullstack_token", SecretStr(token_urlsafe()))
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: pytest.fail("must wait for the 00:10 summary"))
    with pytest.raises(RuntimeError, match="OPS_DAILY_METRICS_MISSING"):
        daily_report.run_daily(worker, CUTOFF)
    assert db.scalar(text("SELECT status FROM wn_log.daily_lookup_run")) == "failed"
    assert not fake_llm.calls and not db.scalar(text("SELECT count(*) FROM wn_report"))


@pytest.mark.parametrize("dataset", ["production", "demo"])
def test_daily_clock_to_dashboard_and_citations(worker, db, production, fake_llm, make_user, login, monkeypatch, dataset):
    if dataset == "demo":
        monkeypatch.setattr(settings, "watch_log_dataset", "demo")
    writer = login_author(db, make_user, login)
    rows = sample_events()
    rows[0]["at"] = START
    rows[3]["at"] = END - TICK
    for row in rows:
        add_event(db, row, dataset, received=CUTOFF if row is rows[3] else None)
    # The import may finish after 08:30. Only the original source receipt time is the cutoff.
    db.execute(text("UPDATE wn_log.sec_event_log SET collected_at=:at"), {"at": CUTOFF + timedelta(minutes=2)})
    # Neither another dataset nor events on either side of the cutoff may enter the draft.
    for at, received, env in [(START - TICK, START, dataset), (END, END, dataset),
                              (START, CUTOFF + TICK, dataset),
                              (START, START, "demo" if dataset == "production" else "production")]:
        add_event(db, dict(rows[3], at=at, id=uuid4()), env, received=received)
    db.commit()
    fake_llm.responses.append(response())
    now = CUTOFF.astimezone(UTC) - timedelta(seconds=1)

    class StopAfterTick(Exception):
        pass

    def advance(seconds):
        nonlocal now
        if now >= CUTOFF:
            raise StopAfterTick
        assert seconds == 1 and not fake_llm.calls
        assert not db.scalar(text("SELECT count(*) FROM wn_log.daily_lookup_run"))
        now += timedelta(seconds=seconds)

    with pytest.raises(StopAfterTick):
        daily_report.run_scheduler(worker, watch=True, clock=lambda: now, wait=advance)
    assert now == CUTOFF
    assert daily_report.next_run_at(now, "created") == CUTOFF + timedelta(days=1)
    assert daily_report.run_daily(worker, now) == ("existing", NUMBER)
    assert len(fake_llm.calls) == 1 and "must-not-send" not in str(fake_llm.calls)
    totals = dict(db.execute(text("SELECT category, record_count FROM wn_log.daily_collection")).all())
    assert totals == {"infrastructure": 3, "security": 2, "application": 6, "audit": 1}
    provider = "service" if dataset == "production" else "synthetic"
    assert set(db.scalars(text("SELECT provider FROM wn_log.daily_collection"))) == {provider}
    assert read_home_collection_overview(db, now=CUTOFF, dataset=dataset)["basis_date"] == DAY.isoformat()
    metrics = production.get("/api/watch/dashboard", headers=writer, params={"metrics_date": DAY}).json()
    assert {m["metric_name"]: float(m["value"]) for m in metrics["metrics"]} == {
        "request_count": 4, "http_5xx_rate": 25, "login_failure_count": 2,
    }
    listing = production.get("/api/watch/dashboard/reports", headers=writer, params={"daily_date": DAY}).json()
    assert listing["daily_missing"] is False
    assert [r["report_no"] for r in listing["reports"]] == [NUMBER]
    detail = "/api/watch/reports/" + NUMBER
    draft = production.get(detail, headers=writer).json()
    assert draft["report"]["revision_no"] == 0 and draft["report"]["status"] == "draft"
    assert "근거-1" in draft["report"]["body_markdown"] and "근거-2" in draft["report"]["appendix_markdown"]
    assert {item["source_id"] for item in draft["evidence"]} == {str(rows[i]["id"]) for i in (0, 3)}
    assert all(item["source_status"] == "available" for item in draft["evidence"])
    assert {item["source_system"] for item in draft["evidence"]} == {"wn_log" if dataset == "production" else "local_demo"}
    history = production.get(detail + "/analysis", headers=writer).json()
    assert {item["id"] for item in history["original"]["logs"]} == {str(row["id"]) for row in rows}
    assert len(history["attempts"]) == 1
    assert db.scalar(text("SELECT count(*) FROM wn_report_revision")) == 1
    assert db.scalar(text("SELECT count(*) FROM wn_approval_request")) == 0
    assert db.scalar(text("SELECT count(*) FROM audit.sec_audit_log WHERE event_name='report.revision.created'")) == 1


def test_run_without_import_and_partial_delivery(worker, db, fake_llm, monkeypatch):
    # The service must never invent the missing half or fall back to the demo dataset.
    assert daily_report.run_daily(worker, CUTOFF) == ("check", NUMBER)
    rows = sample_events()
    add_event(db, rows[0], "production")
    add_event(db, rows[3], "demo")
    assert daily_report.run_daily(worker, CUTOFF) == ("check", NUMBER)
    lookup = read_home_collection_overview(db, now=CUTOFF, dataset="production")
    assert lookup["status"] == "check" and lookup["basis_date"] is None
    counts = {row["target"]: row["count"] for row in lookup["collections"]}
    assert counts["infrastructure"] == 1 and counts["security"] == 0
    assert not fake_llm.calls and not db.scalar(text("SELECT count(*) FROM wn_reporting.ai_report_input"))
    assert not db.scalar(text("SELECT count(*) FROM wn_report"))
    # A different dataset must not overwrite an unfinished lookup on the same day.
    before = db.execute(text("SELECT * FROM wn_log.daily_lookup_run")).all()
    monkeypatch.setattr(settings, "watch_log_dataset", "demo")
    assert daily_report.run_daily(worker, CUTOFF) == ("check", NUMBER)
    assert db.execute(text("SELECT * FROM wn_log.daily_lookup_run")).all() == before


def test_failed_analysis_uses_same_input_and_cannot_mix_datasets(worker, db, fake_llm, monkeypatch):
    for row in sample_events():
        add_event(db, row, "production")
    fake_llm.responses.extend([dict(response(), summary=[{"text": "잘못된 인용", "ref_ids": ["L99"]}]), response()])
    assert daily_report.run_daily(worker, CUTOFF) == ("failed", NUMBER)
    assert db.scalar(text("SELECT count(*) FROM wn_report")) == 0
    failed = db.execute(text("SELECT error_code, citation_errors FROM wn_reporting.ai_report_attempt")).one()
    assert failed.error_code == "REPORT_CITATION_NOT_FOUND"
    assert failed.citation_errors[0]["invalid_refs"] == ["L99"]
    assert len(failed.citation_errors[0]["allowed_refs"]) == 12
    frozen = db.scalar(text("SELECT sources FROM wn_reporting.ai_report_input"))
    assert len(frozen) == 12
    assert daily_report.run_daily(worker, CUTOFF) == ("retry_wait", NUMBER)
    monkeypatch.setattr(daily_report, "RETRY_DELAY", timedelta())
    monkeypatch.setattr(settings, "watch_log_dataset", "demo")
    assert daily_report.run_daily(worker, CUTOFF) == ("check", NUMBER)
    monkeypatch.setattr(settings, "watch_log_dataset", None)
    add_event(db, dict(sample_events()[0], id=uuid4()), "production")
    monkeypatch.setattr(daily_report, "read_logs", lambda *_: pytest.fail("retry must use the saved input"))
    assert daily_report.run_daily(worker, CUTOFF + timedelta(minutes=1)) == ("created", NUMBER)
    assert db.scalar(text("SELECT sources FROM wn_reporting.ai_report_input")) == frozen
    assert [call[-1].content for call in fake_llm.calls] == [fake_llm.calls[0][-1].content] * 2
    assert db.scalars(text("SELECT status FROM wn_reporting.ai_report_attempt ORDER BY attempt_no")).all() == [
        "failed", "succeeded",
    ]


def test_production_job_command_is_idempotent(worker, db, fake_llm, monkeypatch):
    for row in sample_events():
        add_event(db, row, "production")

    def run(engine, *, watch):
        assert not watch and llm_settings.llm_max_retries == llm_settings.llm_output_retries == 0
        return daily_report.run_scheduler(engine, watch=False, clock=lambda: CUTOFF)

    monkeypatch.setattr(daily_scheduler, "run_scheduler", run)
    fake_llm.responses.append(response())
    assert daily_scheduler.main(["--once"]) == 0
    assert daily_scheduler.main(["--once"]) == 0
    assert len(fake_llm.calls) == 1 and db.scalar(text("SELECT count(*) FROM wn_report")) == 1
    assert db.scalar(text("SELECT count(*) FROM wn_report_evidence")) == 2


def test_scheduler_refuses_preview_and_local_defaults(monkeypatch):
    monkeypatch.setattr(daily_scheduler, "create_engine", lambda *args, **kwargs: pytest.fail("unexpected DB"))
    monkeypatch.setattr(settings, "app_env", "local")
    with pytest.raises(SystemExit):
        daily_scheduler.main(["--watch"])
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(llm_settings, "llm_provider", "fake")
    with pytest.raises(SystemExit):
        daily_scheduler.main(["--once"])


def test_daily_worker_limits_attempts_and_protects_running_job(worker, db, fake_llm, monkeypatch):
    for row in sample_events():
        add_event(db, row, "production")
    with db.get_bind().engine.connect() as other:
        other.execute(text("SELECT pg_advisory_xact_lock(57106, hashtext(:report))"), {"report": NUMBER})
        assert daily_report.run_daily(worker, CUTOFF) == ("running", NUMBER)
        assert not fake_llm.calls
    monkeypatch.setattr(daily_report, "RETRY_DELAY", timedelta())
    fake_llm.responses.extend([dict(response(), summary=[{"text": "잘못된 근거", "ref_ids": ["L99"]}])] * 3)
    for attempt in range(3):
        assert daily_report.run_daily(worker, CUTOFF + timedelta(minutes=attempt)) == ("failed", NUMBER)
    assert daily_report.run_daily(worker, CUTOFF + timedelta(minutes=3)) == ("exhausted", NUMBER)
    assert len(fake_llm.calls) == 3
    assert db.scalar(text("SELECT count(*) FROM wn_reporting.ai_report_input")) == 1
    assert db.scalar(text("SELECT count(*) FROM wn_report")) == 0


def test_automatic_retry_waits_one_minute_then_replays_original_request(worker, db, fake_llm, monkeypatch):
    for row in sample_events():
        add_event(db, row, "production")
    fake_llm.responses.extend([RuntimeError("provider unavailable"), response()])
    now = CUTOFF

    def advance(seconds):
        nonlocal now
        assert seconds == 60 and now == CUTOFF and len(fake_llm.calls) == 1
        assert db.scalar(text("SELECT status FROM wn_reporting.ai_report_attempt")) == "failed"
        assert db.scalar(text("SELECT count(*) FROM wn_report_revision")) == 0
        # Advance the retry interval in both the worker clock and the isolated test transaction.
        db.execute(text("""
            UPDATE wn_reporting.ai_report_attempt
            SET started_at=started_at-interval '1 minute', finished_at=finished_at-interval '1 minute'
            WHERE report_no=:number
        """), {"number": NUMBER})
        now += timedelta(seconds=seconds)
        add_event(db, sample_events()[0], "production")
        monkeypatch.setattr(llm_settings, "llm_model", "other-model")
        monkeypatch.setattr(daily_report, "read_logs", lambda *_: pytest.fail("must not re-query logs"))

    assert daily_report.run_scheduler(worker, watch=False, clock=lambda: now, wait=advance) == 0
    assert now == CUTOFF + timedelta(minutes=1)
    assert len(fake_llm.calls) == 2
    assert [m.content for m in fake_llm.calls[0]] == [m.content for m in fake_llm.calls[1]]
    assert db.scalar(text("""
        SELECT i.model=r.ai_model AND jsonb_array_length(i.sources)=12
        FROM wn_reporting.ai_report_input i JOIN wn_report w USING(report_no)
        JOIN wn_report_revision r ON r.report_id=w.id WHERE w.report_no=:number
    """), {"number": NUMBER})
    assert daily_report.run_daily(worker, now) == ("existing", NUMBER)
    assert db.scalar(text("SELECT count(*) FROM wn_report_evidence")) == 2


def test_failure_saving_draft_is_atomic_and_retryable(worker, db, fake_llm, monkeypatch):
    for row in sample_events():
        add_event(db, row, "production")
    fake_llm.responses.extend([response(), response()])

    def unavailable(*args, **kwargs):
        raise RuntimeError("audit unavailable")

    with monkeypatch.context() as scoped:
        scoped.setattr(ai_report, "record_event", unavailable)
        with pytest.raises(RuntimeError, match="audit unavailable"):
            daily_report.run_daily(worker, CUTOFF)
    assert db.scalar(text("SELECT error_code FROM wn_reporting.ai_report_attempt")) == "REPORT_SAVE_FAILED"
    for table in ("wn_report", "wn_report_revision", "wn_report_evidence"):
        assert db.scalar(text(f"SELECT count(*) FROM {table}")) == 0
    monkeypatch.setattr(daily_report, "RETRY_DELAY", timedelta())
    assert daily_report.run_daily(worker, CUTOFF + timedelta(minutes=1)) == ("created", NUMBER)
    assert db.scalar(text("SELECT count(*) FROM wn_reporting.ai_report_input")) == 1
    assert db.scalar(text("SELECT count(*) FROM wn_report_revision")) == 1
    assert db.scalar(text("SELECT count(*) FROM wn_report_evidence")) == 2
    assert db.scalar(text("SELECT count(*) FROM audit.sec_audit_log WHERE event_name='report.revision.created'")) == 1


def test_worker_restarts_after_cutoff_without_overwriting_completed_day(worker, db, fake_llm):
    for row in sample_events():
        add_event(db, row, "production", received=CUTOFF)
    late = CUTOFF + timedelta(minutes=2)
    db.execute(text("UPDATE wn_log.sec_event_log SET collected_at=:late"), {"late": late})
    with db.get_bind().engine.begin() as other:
        other.execute(text("SELECT pg_advisory_xact_lock(57104, :day)"), {"day": DAY.toordinal()})
        assert daily_report.run_daily(worker, late) == ("running", NUMBER)
        assert not fake_llm.calls and not db.scalar(text("SELECT count(*) FROM wn_log.daily_lookup_run"))
    fake_llm.responses.append(response())
    assert daily_report.run_daily(worker, late) == ("created", NUMBER)
    before = db.execute(text("SELECT * FROM wn_report_revision")).all()
    totals = db.execute(text("SELECT * FROM wn_log.daily_metric ORDER BY id")).all()
    add_event(db, sample_events()[0], "production")
    assert daily_report.run_daily(worker, late + timedelta(hours=2)) == ("existing", NUMBER)
    assert db.execute(text("SELECT * FROM wn_report_revision")).all() == before
    assert db.execute(text("SELECT * FROM wn_log.daily_metric ORDER BY id")).all() == totals
    assert len(fake_llm.calls) == 1

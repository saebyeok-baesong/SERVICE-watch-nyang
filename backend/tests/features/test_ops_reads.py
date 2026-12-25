"""SPEC-watch-nyang fixtures/reads, fixtures/traces and fixtures/incident-metrics."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from secrets import token_urlsafe

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.core.exceptions import AppError
from app.features.ops import client, daily, router
from app.features.ops.client import get_client, utc
from app.features.ops.models import Metrics
from app.features.watch_reports import router as dashboard
from app.features.watch_reports.report_inputs import daily_window

BASE = "/api/watch/ops"
HOME_METRICS = "/api/watch/dashboard/ops-metrics"
WINDOW = {"start": "2026-12-22T04:00:00Z", "end": "2026-12-22T05:00:00Z"}


def sample(name):
    return json.loads((Path(__file__).parent / "fixtures" / "ops" / (name + ".json")).read_text())


@pytest.fixture
def upstream(monkeypatch):
    token = token_urlsafe()
    monkeypatch.setattr(settings, "ops_api_fullstack_token", SecretStr(token))
    calls = []
    replies = {}

    def read(url, *, headers, params, **kwargs):
        assert url.startswith("http://ops-api.watchnyang.svc:8000/api/v1/")
        assert headers["Authorization"] == "Bearer " + token
        assert kwargs["follow_redirects"] is False
        path = url.split("/api/v1/")[1]
        calls.append((path, params))
        reply = replies[path]
        if callable(reply):
            reply = reply(params)
        if isinstance(reply, int):
            return httpx.Response(reply, json={"detail": "private", "token": token})
        return httpx.Response(200, json=reply)

    monkeypatch.setattr(client.httpx, "get", read)
    return calls, replies


def test_concurrent_cache_and_metrics(upstream):
    calls, replies = upstream
    raw = sample("hours")
    replies["metrics/summary"] = dict(raw, unknown="ignored")
    model = Metrics.model_validate(raw)
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(lambda _: get_client().metrics(model.start, model.end, 3600), range(10)))
    assert len(calls) == 1 and results[0].login_failures == 9
    assert results[0].total.error_rate == 0.0192 and "unknown" not in results[0].display()
    assert results[0].series[0].requests == 0
    assert Metrics.model_validate(sample("no-data")).login_failures is None
    assert calls[0][1]["start"] == "2026-12-21T15:00:00Z"


def test_reject_missing_token_and_untrusted_address(upstream, monkeypatch):
    calls, _ = upstream
    monkeypatch.setattr(settings, "ops_api_base_url", "https://ops-api.watchnyang.click.invalid")
    with pytest.raises(AppError, match="조회 토큰"):
        get_client().incidents(date.today())
    monkeypatch.setattr(settings, "ops_api_base_url", "https://ops-api.watchnyang.click")
    monkeypatch.setattr(settings, "ops_api_fullstack_token", SecretStr(" "))
    with pytest.raises(AppError, match="조회 토큰"):
        get_client().incidents(date.today())
    assert not calls


@pytest.mark.parametrize("hours,step", [(1, 60), (24, 300)])
def test_live_metrics_window_and_cache(client, make_user, login, upstream, hours, step, monkeypatch):
    calls, replies = upstream
    make_user("metricsreader", admin=True)
    headers = login("metricsreader")

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 23, 1, 9, 38, tzinfo=UTC).astimezone(tz)

    monkeypatch.setattr(router, "datetime", Clock)

    def response(params):
        start, end = datetime.fromisoformat(params["start"]), datetime.fromisoformat(params["end"])
        assert end - start == timedelta(hours=hours) and end.second == end.microsecond == 0
        assert params["step"] == step
        data = sample("no-data")
        data.update(start=utc(start), end=utc(end), step_sec=step)
        data["total"].update(start=utc(start), end=utc(end))
        data["series"] = [
            dict(data["total"], start=utc(start + timedelta(seconds=t)), end=utc(start + timedelta(seconds=t + step)))
            for t in range(0, 3600 * hours, step)
        ]
        return data

    replies["metrics/summary"] = response
    for _ in range(2):
        res = client.get(BASE + "/metrics", params={"hours": hours}, headers=headers)
        assert res.status_code == 200 and res.json()["login_failures"] is None
        assert "routes" not in res.json()
    assert len(calls) == 1


def test_invalid_interval_does_not_store_or_use_stale_data(db, upstream):
    _, replies = upstream
    replies["metrics/summary"] = sample("hours")
    at = datetime(2026, 12, 23, 0, 10, tzinfo=daily.KST)
    with pytest.raises(AppError, match="응답 형식"):
        daily.collect(db, at, get_client())
    assert daily.stored_metrics(db, at.date() - timedelta(days=1)) is None


@pytest.mark.parametrize("status,code", [(401, "OPS_AUTH"), (403, "OPS_FORBIDDEN"), (422, "OPS_INVALID_QUERY"),
                                         (404, "OPS_NOT_FOUND"), (429, "OPS_RATE_LIMIT"), (502, "OPS_UNAVAILABLE"),
                                         (503, "OPS_UNAVAILABLE"), (504, "OPS_TIMEOUT"), (302, "OPS_ERROR")])
def test_upstream_errors_are_safe(upstream, status, code):
    calls, replies = upstream
    replies["logs"] = status
    for _ in range(2):
        with pytest.raises(AppError) as exc:
            get_client().logs(datetime.now(UTC)-timedelta(hours=1), datetime.now(UTC))
        assert exc.value.code == code and exc.value.status_code != 401 and "private" not in str(exc.value)
    assert len(calls) == 2


def test_access_audit_and_no_raw_fields(client, db, make_user, login, upstream, monkeypatch):
    calls, replies = upstream
    raw = sample("error-line")
    replies["logs"] = raw
    trace = sample("order-error")
    trace_id = trace["trace_id"]
    replies["traces/" + trace_id] = trace
    user = make_user("logreader")
    headers = login("logreader")

    def read(path, params=None):
        return client.get(BASE + path, params=params, headers=headers)

    assert client.get(BASE + "/logs", params=WINDOW).status_code == 401
    assert read("/logs", WINDOW).status_code == 403
    assert read("/traces/" + trace_id).status_code == 403
    db.execute(text("INSERT INTO user_roles(user_id,role_id) SELECT :uid,id FROM roles WHERE code='WATCH_INFRA'"),
               {"uid": user.id})
    db.commit()
    assert read("/events", {**WINDOW, "area": "security"}).status_code == 403
    assert read("/logs", {**WINDOW, "end": "2026-12-24T04:00:00Z"}).status_code == 422
    assert read("/traces/invalid").status_code == 422
    assert not calls
    for _ in range(2):
        response = read("/logs", WINDOW)
        assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
        assert response.json()["logs"][0]["log_id"] == "184467"
        assert all(key not in response.text for key in ('"attrs"', '"body"', "exception.message"))
    assert len(calls) == 1
    assert db.scalar(text("SELECT count(*) FROM audit.sec_audit_log WHERE event_name='ops.logs_read'")) == 2
    res = read("/traces/" + trace_id)
    assert res.status_code == 200 and len(res.json()["spans"]) == len(trace["spans"])
    assert "attrs" not in res.text and "db.statement" not in res.text

    def fail(*args, **kwargs):
        raise SQLAlchemyError()

    monkeypatch.setattr(router, "record_event", fail)
    assert read("/logs", WINDOW).status_code == 503


def test_event_scope_and_pagination(client, db, make_user, login, upstream):
    calls, replies = upstream
    user = make_user("secviewer")
    db.execute(text("INSERT INTO user_roles(user_id,role_id) SELECT :uid,id FROM roles WHERE code='WATCH_SECURITY'"),
               {"uid": user.id})
    db.commit()
    headers = login("secviewer")
    event = {"event_id": "3b0c2f6e-1d4a-4c8e-9a51-6f2e7d9b0c14", "timestamp": WINDOW["start"],
             "environment": "production", "service": "maemusae-api", "category": "security",
             "level": "WARN", "event_name": "auth.login_failed", "actor": {"ref": "restricted"}}
    replies["events"] = {**WINDOW, "events": [{"event": event, "received_at": WINDOW["end"],
                                              "incident_ids": ["INF-20261222-001", "SEC-20261222-001"]}],
                         "total": 1, "next_cursor": None}
    query = {**WINDOW, "area": "security", "event_name": "auth.login_failed", "cursor": "opaque+cursor="}
    result = client.get(BASE + "/events", params=query, headers=headers)
    assert result.status_code == 200
    assert result.json()["events"][0]["incident_ids"] == ["SEC-20261222-001"]
    assert "restricted" not in result.text
    assert calls[0][1]["cursor"] == query["cursor"] and calls[0][1]["category"] == "security"
    assert client.get(BASE + "/logs", params=WINDOW, headers=headers).status_code == 403


def test_incident_and_daily_projections(client, make_user, login, upstream):
    _, replies = upstream
    make_user("opsowner", admin=True)
    headers = login("opsowner")
    impact = sample("final")
    identifier = impact["incident_id"]
    path = "incidents/" + identifier
    item = {"incident_id": identifier, "display_id": "INF-20261217-001", "status": "runbook"}
    replies["incidents"] = {"incidents": [item]}
    replies[path] = dict(item, evidence="private")
    replies[path + "/metrics"] = impact
    replies[path + "/traces"] = dict(sample("with-errors"), incident_id=identifier)
    assert client.get(BASE + "/incidents?day=2026-12-17", headers=headers).json()[0]["incident_id"] == identifier
    res = client.get(BASE + "/" + path, headers=headers)
    assert res.json()["metrics"]["http"]["incident"]["error_rate"] == 0.12 and "private" not in res.text
    assert client.get(BASE + "/incidents/INF-20261217-001", headers=headers).status_code == 422
    replies["reports/daily/2026-12-21"] = {"date": "2026-12-21", "incidents": [], "security": None}
    replies["reports/daily/2026-12-21/traces"] = sample("day")
    assert client.get(BASE + "/daily/2026-12-21", headers=headers).json()["traces"]["server_spans"] == 1520


def _full_day(day):
    start, end, _ = daily_window(day)
    data = sample("hours")
    data["start"] = data["total"]["start"] = utc(start)
    data["end"] = data["total"]["end"] = utc(end)
    data["series"] = [
        dict(data["series"][i] if i < 5 else data["series"][0],
             start=utc(start + timedelta(hours=i)), end=utc(start + timedelta(hours=i+1)))
        for i in range(24)
    ]
    return data


def test_kst_metric_storage_is_idempotent(db, upstream):
    calls, replies = upstream
    day = date(2026, 12, 22)
    start, end, _ = daily_window(day)
    data = _full_day(day)
    replies["metrics/summary"] = data
    at = (end + timedelta(minutes=10)).astimezone(UTC)
    assert daily.collect(db, at - timedelta(seconds=1), get_client()) == "scheduled"
    assert not calls
    assert daily.collect(db, at, get_client()) == "saved"
    assert daily.collect(db, at + timedelta(hours=2), get_client()) == "existing"
    assert calls == [("metrics/summary", {"service": "maemusae-api", "step": 3600,
                                        "start": utc(start), "end": utc(end)})]
    assert daily.stored_metrics(db, day).login_failures == 9
    assert daily.stored_metrics(db, day + timedelta(days=1)) is None


@pytest.fixture
def yesterday(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            # UTC still has the previous date. KST has crossed midnight into January.
            return datetime(2026, 12, 31, 15, 3, tzinfo=UTC).astimezone(tz)

    monkeypatch.setattr(dashboard, "datetime", Clock)
    return date(2026, 12, 31)


@pytest.mark.parametrize("error,status,code", [
    (httpx.ReadTimeout, 504, "OPS_TIMEOUT"),
    (httpx.ConnectError, 503, "OPS_NETWORK"),
])
def test_dashboard_transient_failure_does_not_poison_cache(
    production, make_user, login, upstream, yesterday, error, status, code,
):
    make_user("retryreader", admin=True)
    headers = login("retryreader")
    calls, replies = upstream

    def fail_once(params):
        if len(calls) == 1:
            raise error("private upstream detail")
        return _full_day(yesterday)

    replies["metrics/summary"] = fail_once
    first = production.get(HOME_METRICS, headers=headers, params={"day": yesterday})
    assert first.status_code == status and first.json()["code"] == code
    assert "private upstream detail" not in first.text
    for _ in range(2):
        res = production.get(HOME_METRICS, headers=headers, params={"day": yesterday})
        assert res.status_code == 200 and res.json()["report_date"] == str(yesterday)
    assert len(calls) == 2 and calls[0] == calls[1]


def test_operational_overview_uses_yesterday_even_before_collection(production, make_user, login, yesterday, monkeypatch):
    make_user("overviewuser", admin=True)
    headers = login("overviewuser")
    path = "/api/watch/dashboard/overview"
    assert production.get(path).status_code == 401
    overview = production.get(path, headers=headers)
    assert "no-store" in overview.headers["cache-control"]
    assert overview.json() == {"target_date": str(yesterday), "status": "scheduled", "collections": []}
    monkeypatch.setattr(settings, "watch_log_dataset", "demo")
    res = production.get(path, headers=headers, params={"dataset": "production"})
    assert res.json() == {"target_date": str(yesterday), "status": "unconfigured", "collections": []}
    assert production.get("/api/watch/dashboard/reports?operational=true", headers=headers).status_code == 409


def test_home_incident_counts_and_role_boundaries(db, production, make_user, login, upstream, yesterday):
    calls, replies = upstream
    make_user("incidentadmin", admin=True)
    make_user("incidentviewer")
    admin = login("incidentadmin")
    path = "/api/watch/dashboard/ops-incidents"
    query = {"day": yesterday}
    assert production.get(path, params=query).status_code == 401
    assert production.get(path, headers=login("incidentviewer"), params=query).status_code == 403
    assert production.get(path, headers=admin, params={"day": yesterday - timedelta(days=1)}).status_code == 422
    assert not calls
    daily_path = f"reports/daily/{yesterday}"
    item = {"alert_started_at": "2026-12-30T15:00:00Z", "status": "runbook", "alertname": "private"}
    replies[daily_path] = {
        "date": str(yesterday), "security": {"new_count": 0, "posted_at": None},
        "incidents": [
            dict(item, incident_id="000000000001", display_id="INF-20261231-001", alert_resolved_at=None),
            dict(item, incident_id="000000000002", display_id=None, alert_resolved_at="2026-12-31T01:00:00Z"),
            dict(item, incident_id="000000000003", display_id="SEC-20261231-001"),
        ],
    }
    result = production.get(path, headers=admin, params=query)
    assert "no-store" in result.headers["cache-control"]
    infra = {"infra_open": 1, "infra_resolved": 1, "at_limit": False}
    security = {"security_new": 0}
    assert result.json() == {"report_date": str(yesterday), **infra, **security}
    for role, expected in (("WATCH_INFRA", infra), ("WATCH_SECURITY", security)):
        username = role.lower().replace("_", "")
        user = make_user(username)
        db.execute(text("INSERT INTO user_roles(user_id,role_id) SELECT :uid,id FROM roles WHERE code=:role"),
                   {"uid": user.id, "role": role})
        db.commit()
        res = production.get(path, headers=login(username), params=query)
        assert res.json() == {"report_date": str(yesterday), **expected}
    assert calls == [(daily_path, {})]


@pytest.mark.parametrize("scenario", ["no_summary", "wrong_day", "failed"])
def test_home_incidents_missing_and_error(production, make_user, login, upstream, yesterday, scenario):
    _, replies = upstream
    make_user("dailyops", admin=True)
    day = yesterday - timedelta(days=1) if scenario == "wrong_day" else yesterday
    replies[f"reports/daily/{yesterday}"] = (
        503 if scenario == "failed" else {"date": str(day), "incidents": [], "security": None}
    )
    res = production.get("/api/watch/dashboard/ops-incidents", headers=login("dailyops"), params={"day": yesterday})
    if scenario == "no_summary":
        assert res.json() == {"report_date": str(yesterday), "infra_open": 0, "infra_resolved": 0,
                              "at_limit": False, "security_new": None}
    else:
        assert res.status_code == (502 if scenario == "wrong_day" else 503)


@pytest.mark.parametrize("dataset", ["demo", "production"])
def test_home_ops_daily_window_roles_and_no_writes(db, production, make_user, login, upstream, yesterday, dataset, monkeypatch):
    monkeypatch.setattr(settings, "watch_log_dataset", dataset)
    calls, replies = upstream
    make_user("homeadmin", admin=True)
    make_user("homereader")
    admin, reader = login("homeadmin"), login("homereader")
    assert production.get(HOME_METRICS, params={"day": yesterday}).status_code == 401
    for diff in (1, -2):
        assert production.get(HOME_METRICS, params={"day": yesterday + timedelta(days=diff)}, headers=admin).status_code == 422
    assert not calls
    replies["metrics/summary"] = _full_day(yesterday)
    res = production.get(HOME_METRICS, params={"day": yesterday}, headers=admin)
    assert res.status_code == 200 and "no-store" in res.headers["cache-control"]
    assert res.json() == {
        "report_date": "2026-12-31", "source": "ops_api", "request_count": 52, "http_5xx_count": 1,
        "http_5xx_rate": pytest.approx(1.92), "login_failure_count": 9,
    }
    public = production.get(HOME_METRICS, params={"day": yesterday, "preview_role": "admin"}, headers=reader)
    assert public.status_code == 200 and "login_failure_count" not in public.json()
    assert calls == [("metrics/summary", {"service": "maemusae-api", "start": "2026-12-30T15:00:00Z",
                                         "end": "2026-12-31T15:00:00Z", "step": 3600})]
    assert daily.stored_metrics(db, yesterday) is None
    comparison_day = yesterday - timedelta(days=1)
    replies["metrics/summary"] = 503
    fail = production.get(HOME_METRICS, params={"day": comparison_day}, headers=admin)
    assert fail.status_code == 503 and fail.json()["code"] == "OPS_UNAVAILABLE"
    assert production.get(HOME_METRICS, params={"day": yesterday}, headers=admin).json() == res.json()


def test_home_production_prefers_saved_day_and_never_masks_storage_failure(
    db, production, make_user, login, upstream, yesterday, monkeypatch,
):
    calls, _ = upstream
    make_user("homeops", admin=True)
    headers = login("homeops")
    data = _full_day(yesterday)
    data["total"].update(requests=0, server_errors=0, error_rate=None)
    data["routes"] = []
    for bucket in data["series"]:
        bucket.update(requests=0, server_errors=0, error_rate=None)
    db.execute(text("INSERT INTO wn_log.daily_http_summary (report_date, summary) VALUES (:day, CAST(:data AS jsonb))"),
               {"day": yesterday, "data": json.dumps(data)})
    db.commit()
    res = production.get(HOME_METRICS, params={"day": yesterday}, headers=headers)
    assert res.status_code == 200
    assert res.json() == {
        "report_date": str(yesterday), "source": "ops_daily", "request_count": 0, "http_5xx_count": 0,
        "http_5xx_rate": None, "login_failure_count": 0,
    }

    def unavailable(*args):
        raise SQLAlchemyError()

    monkeypatch.setattr(dashboard, "stored_metrics", unavailable)
    res = production.get(HOME_METRICS, params={"day": yesterday}, headers=headers)
    assert res.status_code == 503 and res.headers["x-watch-error"] == "DB_UNAVAILABLE"
    assert not calls


@pytest.mark.parametrize("invalid", ["expired", "different_day"])
def test_home_rejects_expired_or_wrong_window(production, make_user, login, upstream, yesterday, invalid):
    _, replies = upstream
    make_user("checkops", admin=True)
    replies["metrics/summary"] = (dict(_full_day(yesterday), expired=True) if invalid == "expired"
                                  else _full_day(yesterday - timedelta(days=1)))
    res = production.get(HOME_METRICS, params={"day": yesterday}, headers=login("checkops"))
    assert res.status_code == 502 and res.json()["code"] == "OPS_RESPONSE"

"""통합 API 장애 알림 수신: 서명, 중복, 형식. OPS app/web_notify.py 와 같은 방식으로 서명한다."""

import json
import time

import pytest
from sqlalchemy import text

from app.core.config import settings
from app.features.watch.ops_notify import signature

SECRET = "test-only-web-notify-secret"
URL = "/api/ops/notifications"


@pytest.fixture(autouse=True)
def secret(monkeypatch):
    monkeypatch.setattr(settings, "web_notify_secret", SECRET)


def body(event="incident.created", incident_id="inc1", **extra) -> bytes:
    data = {
        "event_id": f"{incident_id}:{event}", "event": event, "detected_at": "2026-12-22T05:00:01.000Z",
        "incident_id": incident_id, "display_id": "INC-20261222-001", "alertname": "HighErrorRate", "app": "api",
        "namespace": "maemusae", "severity": "warning", "status": "analyzed",
        "alert_started_at": "2026-12-22T05:00:00.000Z", "alert_resolved_at": None, **extra,
    }
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()


def post(client, content: bytes, *, secret=SECRET, timestamp=None, sig=None, event_id=None):
    ts = int(time.time()) if timestamp is None else timestamp
    headers = {
        "Content-Type": "application/json", "X-Watchnyang-Timestamp": str(ts),
        "X-Watchnyang-Signature": sig or signature(secret, ts, content),
    }
    if event_id:
        headers["X-Watchnyang-Event-Id"] = event_id
    return client.post(URL, content=content, headers=headers)


def count(db) -> int:
    return db.execute(text("SELECT count(*) FROM wn_alert_receipt")).scalar()


def test_signed_notification_is_stored_and_answered_200(client, db):
    r = post(client, body(), event_id="inc1:incident.created")
    assert r.status_code == 200 and r.json() == {"received": True, "duplicate": False}
    row = db.execute(text("SELECT event, incident_id, display_id, processed_at FROM wn_alert_receipt")).one()
    assert tuple(row) == ("incident.created", "inc1", "INC-20261222-001", None)


def test_same_event_id_is_stored_once(client, db):
    assert post(client, body()).json()["duplicate"] is False
    again = post(client, body())
    assert again.status_code == 200 and again.json() == {"received": True, "duplicate": True}
    assert count(db) == 1


def test_production_keeps_signed_ops_and_authenticated_watch_routes_separate(production, db):
    assert production.get("/api/watch/reports").status_code == 401
    assert production.get("/api/watch-demo/settings/people").status_code == 404
    assert production.post(URL, content=body()).status_code == 401
    assert post(production, body()).status_code == 200
    assert count(db) == 1


def test_each_event_of_an_incident_is_kept(client, db):
    for event in ("incident.created", "incident.analyzed", "incident.resolved", "incident.metrics_final"):
        assert post(client, body(event)).status_code == 200
    assert count(db) == 4


def test_wrong_signature_is_rejected(client, db):
    assert post(client, body(), secret="other-secret").status_code == 401
    assert count(db) == 0


def test_tampered_body_is_rejected(client, db):
    ts = int(time.time())
    sig = signature(SECRET, ts, body())
    assert post(client, body(severity="critical"), timestamp=ts, sig=sig).status_code == 401
    assert count(db) == 0


def test_missing_headers_are_rejected(client):
    assert client.post(URL, content=body()).status_code == 401


def test_old_timestamp_is_rejected(client, db):
    assert post(client, body(), timestamp=int(time.time()) - 3600).status_code == 401
    assert count(db) == 0


def test_disabled_without_secret(client, monkeypatch):
    monkeypatch.setattr(settings, "web_notify_secret", "")
    assert post(client, body()).status_code == 503


def test_unknown_event_and_bad_json_are_400(client, db):
    assert post(client, body("incident.exploded")).status_code == 400
    assert post(client, b"not json").status_code == 400
    assert post(client, body(), event_id="other:incident.created").status_code == 400
    assert count(db) == 0

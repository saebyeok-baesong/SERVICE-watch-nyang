"""Incident detail uses the same authenticated dataset and case numbers as the dashboard."""

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from app.audit.models import AuditLog
from app.audit.service import hmac_ref
from app.core.config import settings
from app.features.watch_reports import incidents

URL = "/api/watch/incidents/"
END = datetime(2026, 12, 17, 3, tzinfo=UTC)


def _case(db, number, *, dataset="production", status="resolved", fallback=False):
    return db.scalar(text("""
        INSERT INTO wn_log.incident(domain,source_incident_id,display_id,title,service,environment,
            severity,status,detected_at,resolved_at,impact_summary)
        VALUES (:domain,:source,:display,'장애 점검 192.0.2.1','maemusae-api',:dataset,
            'high',:status,:start,:end,'영향 조사 중') RETURNING id
    """), {
        "domain": "security" if number.startswith("SEC-") else "infrastructure",
        "source": number if fallback else "internal-" + number,
        "display": None if fallback else number,
        "dataset": dataset, "status": status, "start": END - timedelta(hours=2),
        "end": END if status in ("resolved", "closed") else None,
    })


def _event(db, case, domain, role, *, at=END, outcome="success", dataset="production", service="maemusae-api"):
    key = uuid4()
    data = {
        "event_id": str(key), "category": domain, "environment": dataset, "service": service,
        "event_name": "sample.check", "summary": "점검 192.0.2.2", "level": "INFO", "outcome": outcome,
        "attributes": {"private": "not-for-display"},
    }
    args = {"case": case, "role": role, "event": key, "at": at, "data": json.dumps(data), "service": service}
    if domain == "infrastructure":
        tid = db.scalar(text("""
            INSERT INTO wn_log.inf_telemetry(type,time,received_at,data)
            VALUES ('log',:at,:at,CAST(:data AS jsonb)) RETURNING telemetry_id
        """), args)
        db.execute(text("""
            INSERT INTO wn_log.incident_evidence(incident_id,link_type,telemetry_id,telemetry_received_at)
            VALUES (:case,:role,:tid,:at)
        """), {**args, "tid": tid})
    else:
        table, column = {
            "security": ("sec_event_log", "sec_event_id"),
            "application": ("inf_service_event", "inf_event_id"),
            "audit": ("inf_service_event", "inf_event_id"),
        }[domain]
        field = "service_id" if domain == "security" else "service"
        db.execute(text(f"""
            INSERT INTO wn_log.{table}(event_id,occurred_at,{field},event_name,level,payload)
            VALUES (:event,:at,:service,'sample.check','INFO',CAST(:data AS jsonb))
        """), args)
        db.execute(text(f"""
            INSERT INTO wn_log.incident_evidence(incident_id,link_type,{column}) VALUES (:case,:role,:event)
        """), args)
    return str(key)


@pytest.mark.parametrize("prefix", ["SEC", "INF", "INC"])
def test_dashboard_to_detail_and_audit(db, production, make_user, login, prefix):
    dataset = "demo" if prefix == "INC" else "production"
    domain = "security" if prefix == "SEC" else "infrastructure"
    other_domain = "security" if prefix != "SEC" else "infrastructure"
    number = prefix + "-20261217-004"
    route = URL + number
    case = _case(db, number, dataset=dataset, fallback=prefix == "INC")
    db.execute(text("""
        INSERT INTO wn_log.incident_history(incident_id,source_history_id,entry_type,occurred_at,
            summary_text,detail_body,actor_ref)
        VALUES (:id,'2','action',:at,'조치 192.0.2.3','{"private":"not-for-display"}','internal-user'),
               (:id,'1','detection',:at,'최초 확인','{}',NULL)
    """), {"id": case, "at": END - timedelta(minutes=5)})
    detect = _event(db, case, domain, "detection", at=END - timedelta(minutes=5), dataset=dataset)
    action = _event(db, case, "audit", "action", at=END - timedelta(minutes=2), dataset=dataset)
    success = _event(db, case, domain, "recovery", dataset=dataset)
    _event(db, case, other_domain, "evidence", dataset=dataset)
    _event(db, case, domain, "context", dataset=dataset, service="unrelated")
    _event(db, case, domain, "evidence", dataset="demo" if dataset == "production" else "production")
    if dataset == "demo":
        # Client parameters must not select a different dataset.
        make_user("caseadmin", admin=True)
        assert production.get(route + "?dataset=demo", headers=login("caseadmin")).status_code == 404
    reader = make_user("casereader")
    make_user("bystander")
    db.execute(text("""
        INSERT INTO user_roles(user_id,role_id) SELECT :user,id FROM roles WHERE code=:role
    """), {"user": reader.id, "role": "WATCH_SECURITY" if prefix == "SEC" else "WATCH_INFRA"})
    headers = login("casereader")
    assert production.get(route).status_code == 401
    assert production.get(route, headers=login("bystander")).status_code == 403
    other = "INF" if prefix == "SEC" else "SEC"
    assert production.get(URL + other + "-20261217-004", headers=headers).status_code == 403
    assert production.get(URL + str(case), headers=headers).status_code == 404
    assert production.get(URL + prefix + "-20261217-999", headers=headers).status_code == 404
    if dataset == "demo":
        assert production.get(route, headers=headers).status_code == 404
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(settings, "watch_log_dataset", dataset)
        listing = production.get("/api/watch/dashboard?incidents_date=2026-12-17", headers=headers)
        row = listing.json()["completed_incidents"][0]
        assert row["incident_id"] == number and row["title"] == "장애 점검 [IP]"
        res = production.get(URL + row["incident_id"], headers=headers)
    assert res.status_code == 200 and "no-store" in res.headers["cache-control"]
    payload = res.json()
    assert payload["incident_id"] == number and payload["title"] == row["title"]
    assert payload["domain"] == domain and payload["recovery_confirmed"]
    assert [r["summary"] for r in payload["history"]] == ["최초 확인", "조치 [IP]"]
    assert [r["source_id"] for r in payload["events"]] == [detect, action, success]
    assert all(r["summary"] == "점검 [IP]" for r in payload["events"])
    for hidden in ("internal-", "not-for-display", "192.0.2.", str(case), "attributes", "detail_body", "payload"):
        assert hidden not in res.text
    audit = db.scalars(select(AuditLog).where(AuditLog.event_name == "incident.detail_read")).one()
    assert audit.category == "audit" and audit.actor_ref == hmac_ref("usr", str(reader.id))
    assert audit.resource_ref == hmac_ref("res", "incident:" + number)
    assert db.scalar(text("SELECT count(*) FROM wn_report")) == 0


def test_recovery_requires_matching_service_source_time_and_success(db, production, make_user, login):
    number = "INF-20261217-008"
    case = _case(db, number)
    make_user("reviewadmin", admin=True)
    headers = login("reviewadmin")

    def read():
        result = production.get(URL + number, headers=headers)
        assert result.status_code == 200
        return result.json()

    assert read()["events"] == []
    db.execute(text("""
        INSERT INTO wn_log.incident_history(incident_id,source_history_id,entry_type,occurred_at,summary_text)
        VALUES(:case,'1','recovery',:at,'복구 점검')
    """), {"case": case, "at": END})
    _event(db, case, "infrastructure", "recovery", at=END - timedelta(seconds=1))
    _event(db, case, "infrastructure", "recovery", outcome="failure")
    # The same telemetry_id with a different received_at is a different log.
    db.execute(text("""
        INSERT INTO wn_log.inf_telemetry(telemetry_id,type,time,received_at,data)
        SELECT telemetry_id, type, time, received_at + interval '1 minute',
               data || jsonb_build_object('outcome','success','event_id',gen_random_uuid())
        FROM wn_log.inf_telemetry WHERE time=:at
    """), {"at": END})
    _event(db, case, "infrastructure", "recovery", service="another-service")
    _event(db, case, "security", "recovery")
    _event(db, case, "application", "recovery", dataset="demo")
    data = read()
    assert not data["recovery_confirmed"] and len(data["events"]) == 2
    assert all(row["role"] == "recovery_check" for row in data["history"] + data["events"])
    _event(db, case, "application", "recovery")
    assert read()["recovery_confirmed"]
    db.execute(text("UPDATE wn_log.incident SET status='investigating' WHERE id=:id"), {"id": case})
    assert not read()["recovery_confirmed"]


def test_native_security_event_by_number_or_link_once(db, production, make_user, login):
    number = "SEC-20261217-009"
    case = _case(db, number, status="investigating")
    make_user("nativeadmin", admin=True)
    headers = login("nativeadmin")
    keys = []
    for direct, linked in ((True, False), (False, True), (True, True)):
        key = uuid4()
        keys.append(str(key))
        db.execute(text("""
            INSERT INTO wn_log.sec_event_log(event_id,occurred_at,service_id,event_name,level,incident_id,payload)
            VALUES (:key,:at,'maemusae-api','auth.check','WARN',:number,
                    '{"environment":"production","summary":"private-note","private":"omit"}')
        """), {"key": key, "at": END, "number": number if direct else None})
        if linked:
            db.execute(text("""
                INSERT INTO wn_log.incident_evidence(incident_id,sec_event_id,link_type)
                VALUES (:id,:key,'evidence')
            """), {"id": case, "key": key})
    result = production.get(URL + number, headers=headers)
    assert result.status_code == 200 and "private-note" not in result.text
    events = result.json()["events"]
    assert [r["source_id"] for r in events] == sorted(keys)
    assert all(r["summary"] == "auth.check" for r in events)


def test_no_detail_if_audit_cannot_be_saved(db, production, make_user, login, monkeypatch):
    number = "SEC-20261217-010"
    _case(db, number)
    make_user("auditreader", admin=True)

    def fail(*args, **kwargs):
        raise OperationalError("private-query", {}, RuntimeError())

    monkeypatch.setattr(incidents, "record_event", fail)
    res = production.get(URL + number, headers=login("auditreader"))
    assert res.status_code == 503 and "no-store" in res.headers["cache-control"]
    assert all(hidden not in res.text for hidden in ("장애 점검", number, "private-query"))

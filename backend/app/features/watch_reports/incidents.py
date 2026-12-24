"""Authenticated, audited incident details from the service DB."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.audit.service import record_event
from app.core.database import get_db
from app.core.principal import Principal, require_login
from app.features.watch_demo import home
from app.features.watch_demo.log_events import (
    CASE_NUMBER,
    EVENTS_CTE,
    EVIDENCE_MATCH,
    event_scope,
    log_dataset,
)
from app.features.watch_demo.log_roles import authorized_log_area
from app.features.watch_reports.sanitization import safe_text

router = APIRouter(prefix="/watch/incidents", tags=["watch-incidents"])
Database = Annotated[Session, Depends(get_db)]
Login = Annotated[Principal, Depends(require_login)]


def _case(db, principal, number, dataset):
    # Existing INC numbers remain valid. A display number never serves as the internal join key.
    if number.startswith("SEC-"):
        domain = "security"
    elif number.startswith(("INF-", "INC-")):
        domain = "infrastructure"
    else:
        raise HTTPException(404, "사건을 찾을 수 없습니다.")
    authorized_log_area(principal, domain)
    row = db.execute(text(f"""
        SELECT i.id, i.domain, i.service, i.title, i.severity, i.status,
               i.occurred_at, i.detected_at, i.resolved_at, i.impact_summary
        FROM wn_log.incident i
        WHERE i.environment=:dataset AND i.domain=:domain AND {CASE_NUMBER}=:number
    """), {"number": number, "domain": domain, "dataset": dataset}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "사건을 찾을 수 없습니다.")
    return row


# Only project permitted metadata. A security event can predate its incident link.
# An event copied into two feeds keeps one row, preferring the normalized record.
_INCIDENT_EVENTS = text(EVENTS_CTE + f"""
    SELECT DISTINCT ON (e.event_id)
           e.event_id, e.occurred_at, e.event_name, e.fields->>'summary' AS summary,
           e.fields->>'outcome' AS outcome, coalesce(l.link_type, 'evidence') AS role
    FROM events e
    LEFT JOIN wn_log.incident_evidence l ON l.incident_id=:id AND {EVIDENCE_MATCH}
    WHERE e.category IN (:domain, 'application', 'audit')
      AND e.service=:service AND e.event_id IS NOT NULL
      AND (l.id IS NOT NULL OR (e.category='security' AND e.raw_case=:number))
    ORDER BY e.event_id, (e.fields IS NOT NULL) DESC, (l.id IS NOT NULL) DESC,
             e.occurred_at, e.received_at, e.telemetry_id
""")


def _evidence(db, case, number, dataset):
    params = event_scope(dataset=dataset)
    if dataset == "demo" and case["domain"] == "security":
        params["replay"] = home.verified_replay_ids(db)
    rows = db.execute(_INCIDENT_EVENTS, {
        **params, "id": case["id"], "number": number, "domain": case["domain"], "service": case["service"],
    }).mappings()
    events = []
    for row in rows:
        role = row["role"]
        if role == "recovery" and not (
            case["status"] in ("resolved", "closed") and row["outcome"] == "success"
            and case["resolved_at"] is not None and case["resolved_at"] == row["occurred_at"]
        ):
            role = "recovery_check"
        name = safe_text(row["event_name"])
        events.append({
            "source_id": row["event_id"], "time": row["occurred_at"], "role": role,
            "event": name, "summary": safe_text(row["summary"]) or name,
        })
    return sorted(events, key=lambda event: (event["time"], event["source_id"]))


@router.get("/{number}")
def incident_detail(number: str, response: Response, db: Database, principal: Login):
    response.headers["Cache-Control"] = "private, no-store"
    dataset = log_dataset()
    with home.log_read_errors():
        case = _case(db, principal, number, dataset)
        events = _evidence(db, case, number, dataset)
        recovery_times = {event["time"] for event in events if event["role"] == "recovery"}
        history = []
        for row in db.execute(text("""
            SELECT occurred_at, entry_type, summary_text FROM wn_log.incident_history
            WHERE incident_id=:id ORDER BY occurred_at, source_history_id
        """), {"id": case["id"]}).mappings():
            role = safe_text(row["entry_type"])
            if role == "recovery" and row["occurred_at"] not in recovery_times:
                role = "recovery_check"
            history.append({"time": row["occurred_at"], "role": role, "summary": safe_text(row["summary_text"])})
        result = {
            "incident_id": number, "domain": case["domain"], "service": safe_text(case["service"]),
            "title": safe_text(case["title"]), "severity": safe_text(case["severity"]), "status": case["status"],
            "occurred_at": case["occurred_at"], "detected_at": case["detected_at"], "resolved_at": case["resolved_at"],
            "impact": safe_text(case["impact_summary"]), "recovery_confirmed": bool(recovery_times),
            "history": history, "events": events,
        }
        record_event(db, event_name="incident.detail_read", category="audit", actor_user_id=principal.user_id,
                     resource_type="incident", resource_id=number)
    return result

"""Scoped log projections for incident and daily reports."""

import re
from datetime import datetime, time, timedelta

from sqlalchemy import text

from app.features.watch_demo import home
from app.features.watch_demo.home import DAILY_LOOKUP_TIME, KST
from app.features.watch_demo.log_events import (
    CASE_NUMBER,
    EVENTS_CTE,
    EVIDENCE_MATCH,
    event_scope,
)
from app.features.watch_reports.sanitization import safe_text

SERVICE = "maemusae-api"


def daily_window(day):
    start = datetime.combine(day, time.min, KST)
    end = start + timedelta(days=1)
    return start, end, datetime.combine(end.date(), DAILY_LOOKUP_TIME, KST)


class InputUnavailable(ValueError):
    """The report does not have enough attributable input to be generated."""


# Only project permitted metadata. A security event can predate its incident link.
# An event copied into two feeds keeps one row, preferring the normalized record.
_INCIDENT_EVENTS = text(EVENTS_CTE + f"""
    SELECT DISTINCT ON (e.event_id)
           e.event_id, e.occurred_at, e.event_name, e.category, e.level,
           CASE WHEN e.fields IS NULL THEN 'security_event' ELSE 'event' END AS source_type,
           CAST(:number AS text) AS incident_id,
           coalesce(e.fields#>>'{{attributes,http,status_code}}', e.fields#>>'{{attributes,http_status_code}}') AS http_status,
           e.fields->>'summary' AS summary,
           e.fields->>'outcome' AS outcome, coalesce(l.link_type, 'evidence') AS role
    FROM events e
    LEFT JOIN wn_log.incident_evidence l ON l.incident_id=:id AND {EVIDENCE_MATCH}
    WHERE e.category IN (:domain, 'application', 'audit')
      AND e.service=:service AND e.event_id IS NOT NULL
      AND (l.id IS NOT NULL OR (e.category='security' AND e.raw_case=:number))
    ORDER BY e.event_id, (e.fields IS NOT NULL) DESC, (l.id IS NOT NULL) DESC,
             e.occurred_at, e.received_at, e.telemetry_id
""")


def read_incident_logs(db, case, number, dataset):
    params = event_scope(dataset=dataset)
    if dataset == "demo" and case["domain"] == "security":
        params["replay"] = home.verified_replay_ids(db)
    rows = db.execute(_INCIDENT_EVENTS, {
        **params, "id": case["id"], "number": number, "domain": case["domain"], "service": case["service"],
    }).mappings()
    return sorted(rows, key=lambda row: (row["occurred_at"], row["event_id"]))


def is_recovery_proof(event, resolved_at):
    """Both timestamps come from the same KST projection of the incident and its logs."""
    return (resolved_at is not None and event.get("role") == "recovery"
            and event.get("outcome") == "success" and event.get("time") == resolved_at)


# Filter and project before returning rows. Only normalized events have fields.
# Native security events contribute metadata, never their raw payload.
_DAILY_EVENTS = text(EVENTS_CTE + f"""
    SELECT DISTINCT ON (e.event_id) e.event_id, e.occurred_at, e.received_at,
           e.category, e.event_name, e.level, e.fields->>'summary' AS summary,
           e.fields->>'outcome' AS outcome,
           coalesce(e.fields#>>'{{attributes,http,status_code}}',
                    e.fields#>>'{{attributes,http_status_code}}') AS http_status,
           CASE WHEN e.fields IS NULL THEN 'security_event' ELSE 'event' END AS source_type,
           CASE WHEN e.fields IS NULL THEN e.raw_case ELSE link.incident_id END AS incident_id,
           CASE WHEN e.fields IS NULL THEN 'evidence' ELSE link.link_type END AS role
    FROM events e
    LEFT JOIN LATERAL (
        SELECT {CASE_NUMBER} AS incident_id, l.link_type
        FROM wn_log.incident_evidence l JOIN wn_log.incident i ON i.id=l.incident_id
        WHERE e.fields IS NOT NULL AND {EVIDENCE_MATCH}
          AND i.environment=:dataset AND i.service=e.service
        ORDER BY 1, i.domain LIMIT 1
    ) link ON true
    WHERE e.service=:service AND e.event_id IS NOT NULL
      AND e.occurred_at>=:start AND e.occurred_at<:end AND e.received_at<=:cutoff
    ORDER BY e.event_id, (e.fields IS NOT NULL) DESC, e.occurred_at, e.received_at, e.telemetry_id
""")


def read_logs(db, start, end, cutoff):
    # Use the source receipt timestamp, even when the service persisted the batch later.
    params = event_scope()
    if params["dataset"] == "demo":
        params["replay"] = home.verified_replay_ids(db)
    rows = db.execute(_DAILY_EVENTS, {
        **params, "start": start, "end": end, "cutoff": cutoff, "service": SERVICE,
    }).mappings()
    return sorted(rows, key=lambda row: (row["occurred_at"], row["event_id"]))


def event_sources(rows):
    groups = {}
    result = []
    for index, row in enumerate(rows, 1):
        name = safe_text(row["event_name"])
        item = {
            "ref": f"L{index:02}", "source_type": row["source_type"], "source_id": str(row["event_id"]),
            "time": row["occurred_at"].astimezone(KST).isoformat(),
            "category": row["category"], "event": name, "level": safe_text(row["level"]),
            "summary": safe_text(row["summary"]) or name, "outcome": safe_text(row["outcome"]) if row["outcome"] else None,
        }
        if row["incident_id"]:
            item["case"] = groups.setdefault(row["incident_id"], f"C{len(groups)+1}")
        if row["role"]:
            item["role"] = row["role"]
        if row["http_status"] and re.fullmatch(r"[1-5][0-9]{2}", row["http_status"]):
            item["http_status"] = int(row["http_status"])
        result.append(item)
    return result

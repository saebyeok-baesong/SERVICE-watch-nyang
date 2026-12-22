"""Local report input selection, shared by the scheduler and report generator."""

import re
from datetime import datetime, time, timedelta

from sqlalchemy import text

from app.core.logging import redact_pii
from app.features.watch_demo.home import DAILY_LOOKUP_TIME, KST

SERVICE = "maemusae-api"


class InputUnavailable(ValueError):
    """The report does not have enough attributable input to be generated."""


def daily_window(day):
    start = datetime.combine(day, time.min, KST)
    end = start + timedelta(days=1)
    return start, end, datetime.combine(end.date(), DAILY_LOOKUP_TIME, KST)


def safe_text(value):
    # Free-form attributes, user IDs, addresses, request bodies and headers are never forwarded.
    value = redact_pii(" ".join((value or "").split()))
    value = re.sub(r"(?i)\b(password|token|secret|api[_-]?key|authorization)\s*[:=]\s*[^\s,;]+", r"\1=[REDACTED]", value)
    value = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "[IP]", value)
    return value.replace("[근거-", "근거-").lstrip("#").strip()


def security_rows(db, *, service, start=None, end=None, cutoff=None, incident=None):
    if db.scalar(text("SELECT to_regclass('public.sec_event_log')")) is None:
        return []
    # Only security event metadata is needed; no raw security payloads.
    sql = """
        SELECT event_id, occurred_at, received_at, 'security' AS category, event_name,
               level, NULL AS summary, 'security_event' AS source_type, NULL AS http_status,
               incident_id, NULL AS outcome, 'evidence' AS role
        FROM public.sec_event_log WHERE service_id=:service
    """
    params = {"service": service}
    if incident:
        sql += " AND incident_id=:incident"
        params["incident"] = incident
    else:
        sql += " AND occurred_at>=:start AND occurred_at<:end AND received_at<=:cutoff"
        params.update(start=start, end=end, cutoff=cutoff)
    return db.execute(text(sql), params).mappings().all()


def merge_events(rows, security):
    unique = {str(row["event_id"]): row for row in rows}
    for row in security:
        unique.setdefault(str(row["event_id"]), row)
    return sorted(unique.values(), key=lambda row: (row["occurred_at"], str(row["event_id"])))


def read_incident_logs(db, incident_id, incident):
    rows = db.execute(text("""
        SELECT e.event_id, e.timestamp AS occurred_at, e.observed_at AS received_at, e.category,
               e.event_name, e.level, e.outcome, e.summary, 'event' AS source_type,
               COALESCE(e.attributes->'http'->>'status_code',e.attributes->>'http_status_code') AS http_status,
               link.incident_id, link.link_type AS role
        FROM wn_log_demo.incident_event link
        JOIN wn_log_demo.event e ON e.event_id=link.event_id
        WHERE link.incident_id=:incident AND e.service=:service AND e.environment='demo'
    """), {"incident": incident_id, "service": incident["service"]}).mappings().all()
    security = security_rows(db, service=incident["service"], incident=incident_id) if incident["domain"] == "security" else []
    return merge_events(rows, security)


def read_logs(db, start, end, cutoff):
    params = {"start": start, "end": end, "cutoff": cutoff, "service": SERVICE}
    rows = db.execute(text("""
        SELECT e.event_id, e.timestamp AS occurred_at, e.observed_at AS received_at,
               e.category, e.event_name, e.level, e.summary, 'event' AS source_type,
               COALESCE(e.attributes->'http'->>'status_code', e.attributes->>'http_status_code') AS http_status,
               e.outcome, link.incident_id, link.link_type AS role
        FROM wn_log_demo.event e
        LEFT JOIN LATERAL (
            SELECT l.incident_id, l.link_type FROM wn_log_demo.incident_event l
            JOIN wn_log_demo.incident i USING (incident_id)
            WHERE l.event_id=e.event_id AND i.environment=e.environment AND i.service=e.service
            ORDER BY l.incident_id LIMIT 1
        ) link ON true
        WHERE e.environment='demo' AND e.service=:service
          AND e.timestamp>=:start AND e.timestamp<:end AND e.observed_at<=:cutoff
    """), params).mappings().all()
    return merge_events(rows, security_rows(db, **params))


def event_sources(rows):
    groups = {}
    result = []
    for index, row in enumerate(rows, 1):
        name = safe_text(row["event_name"])
        item = {
            "ref": f"L{index:02}", "source_type": row["source_type"], "source_id": str(row["event_id"]),
            "time": row["occurred_at"].astimezone(KST).isoformat(),
            "category": row["category"], "event": name, "level": safe_text(row["level"]),
            "summary": safe_text(row["summary"]) or name, "outcome": row["outcome"],
        }
        if row["incident_id"]:
            item["case"] = groups.setdefault(row["incident_id"], f"C{len(groups)+1}")
        if row["role"]:
            item["role"] = row["role"]
        if row["http_status"] and re.fullmatch(r"[1-5][0-9]{2}", row["http_status"]):
            item["http_status"] = int(row["http_status"])
        result.append(item)
    return result

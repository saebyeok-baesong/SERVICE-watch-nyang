"""Service DB report citations. Only selected fields may leave the service log DB."""

from collections import Counter, defaultdict
from datetime import date
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.features.watch_demo import home
from app.features.watch_demo.log_events import (
    EVENTS_CTE,
    EVIDENCE_MATCH,
    event_scope,
    evidence_system,
    incident_domain,
    log_dataset,
)
from app.features.watch_reports.report_inputs import SERVICE, daily_window
from app.features.watch_reports.sanitization import safe_text

_EVENTS = EVENTS_CTE + f"""
    SELECT e.event_id, e.occurred_at, e.received_at, e.event_name, e.level, e.category,
           e.fields->>'outcome' AS outcome, e.fields->>'outcome_subject' AS outcome_subject,
           e.fields->>'summary' AS summary, l.link_type,
           CASE WHEN e.fields IS NULL THEN 'security_event' ELSE 'event' END AS source_type
    FROM events e
    LEFT JOIN wn_log.incident_evidence l ON l.incident_id=CAST(:case_pk AS uuid)
      AND {EVIDENCE_MATCH}
    WHERE (e.fields IS NOT NULL OR e.service=:raw_service)
"""
_CASE_SCOPE = """
    AND e.service=:service AND e.category IN (:domain,'application','audit') AND
        (l.id IS NOT NULL OR (:security AND e.raw_case=:case_number))
"""
_DAY_SCOPE = """
    AND e.service=:service AND e.occurred_at>=:start AND e.occurred_at<:end
    AND e.received_at<=:cutoff
"""

_INCIDENTS = text("""
    SELECT id, coalesce(nullif(display_id,''),source_incident_id) AS incident_id,
           service, title, domain, status, severity, detected_at, resolved_at, impact_summary
    FROM wn_log.incident
    WHERE environment=:dataset
      AND coalesce(nullif(display_id,''),source_incident_id)=ANY(CAST(:numbers AS text[]))
""")
_METRICS = text("""
    SELECT m.id,m.metric_name,m.value,m.unit,m.status,m.numerator,m.denominator,m.method,c.report_date
    FROM wn_log.daily_metric m JOIN wn_log.daily_collection c ON c.id=m.collection_id
    WHERE m.id=ANY(CAST(:ids AS uuid[])) AND ((c.provider='synthetic')=(:dataset='demo'))
      AND c.report_date=:day AND (CAST(:case_service AS text) IS NULL OR c.service=:case_service)
""")
_EVENT_FIELDS = ("event_id", "category", "event_name", "level")
_EXTRA_FIELDS = ("outcome", "outcome_subject", "summary", "link_type")
_INCIDENT_FIELDS = (
    "incident_id",
    "title",
    "domain",
    "status",
    "severity",
    "detected_at",
    "resolved_at",
    "impact_summary",
)
_INFO_FIELDS = (
    "incident_id",
    "domain",
    "status",
    "severity",
    "detected_at",
    "resolved_at",
)
_SUPPORTED = {"incident", "event", "security_event", "metric_aggregate"}


def _incidents(conn, numbers):
    if not numbers:
        return {}
    rows = conn.execute(_INCIDENTS, {"numbers": list(numbers), "dataset": log_dataset()}).mappings().all()
    counts = Counter(row["incident_id"] for row in rows)
    # A display number shared by two domains cannot resolve an unqualified citation.
    return {row["incident_id"]: row for row in rows
            if counts[row["incident_id"]] == 1 and row["domain"] == incident_domain(row["incident_id"])}


def _events(conn, *, case=None, ids=None, day=None):
    params = {**event_scope(), "case_pk": case["id"] if case else None,
              "raw_service": case["service"] if case else SERVICE}
    if log_dataset() == "demo" and (not case or case["domain"] == "security"):
        params["replay"] = home.verified_replay_ids(conn)
    sql = _EVENTS
    if case:
        sql += _CASE_SCOPE
        params.update(
            service=case["service"],
            security=case["domain"] == "security", domain=case["domain"],
            case_number=case["incident_id"],
        )
    if ids is not None:
        sql += " AND e.event_id=ANY(CAST(:ids AS text[]))"
        params["ids"] = list(ids)
    if day is not None:
        start, end, cutoff = daily_window(day)
        sql += _DAY_SCOPE
        params.update(service=SERVICE, start=start, end=end, cutoff=cutoff)
    elif not case and ids is None:
        return []
    rows = (
        conn.execute(text(sql + " ORDER BY e.occurred_at,e.event_id"), params)
        .mappings()
        .all()
    )
    # Match the incident detail's preference for normalized records over a second raw feed.
    normalized = {row["event_id"] for row in rows if row["source_type"] == "event"}
    rows = [row for row in rows if row["source_type"] == "event" or row["event_id"] not in normalized]
    counts = Counter(row["event_id"] for row in rows)
    result = []
    for row in rows:
        if counts[row["event_id"]] != 1:
            continue
        try:
            key = UUID(str(row["event_id"]))
        except (ValueError, TypeError):
            continue
        result.append({**row, "event_id": key})
    return result


def evidence_options(*, report_date: date | None, incident_id: str | None, db):
    """Use the same authorized log scope for picking and saving new references."""
    try:
        with db.begin_nested():
            conn = db
            case = (
                _incidents(conn, {incident_id}).get(incident_id)
                if incident_id
                else None
            )
            rows = _events(conn, case=case, day=report_date)
    except (RuntimeError, SQLAlchemyError) as exc:
        raise HTTPException(503, "보고서에 추가할 근거를 조회할 수 없습니다.") from exc
    return [
        {
            "source_system": evidence_system(),
            "source_type": row["source_type"],
            "event_id": row["event_id"],
            "occurred_at": row["occurred_at"],
            "received_at": row["received_at"],
            "event_name": safe_text(row["event_name"]),
            "summary": safe_text(row["summary"]),
        }
        for row in rows
    ]


def enrich(
    evidence: list[dict], *, incident_id: str | None, final: bool, db, report_date: date | None = None
) -> dict | None:
    """Batch the citations of one authorized revision in one read-only snapshot."""
    refs = defaultdict(list)
    for item in evidence:
        kind = item["source_type"]
        item.update(source_status="not_supported", detail=None)
        if item["source_system"] != evidence_system():
            item["source_status"] = "unavailable"
            continue
        if kind not in _SUPPORTED:
            continue
        item["source_status"] = "not_found"
        key = item["source_id"]
        if kind != "incident":
            try:
                key = str(UUID(str(key)))
            except (ValueError, TypeError):
                continue
        refs[kind, key].append(item)
    if not refs and not (incident_id and final):
        return None

    def publish(kind, key, detail):
        for item in refs.get((kind, str(key)), ()):
            item.update(source_status="available", detail=detail)

    numbers = {key for kind, key in refs if kind == "incident"}
    if incident_id:
        numbers.add(incident_id)
    events = {key for kind, key in refs if kind in ("event", "security_event")}
    metrics = [UUID(key) for kind, key in refs if kind == "metric_aggregate"]
    try:
        with db.begin_nested():
            conn = db
            incidents = _incidents(conn, numbers)
            case = incidents.get(incident_id)
            for number, row in incidents.items():
                if not incident_id or number == incident_id:
                    info = {k: row[k] for k in _INCIDENT_FIELDS}
                    for field in ("title", "impact_summary"):
                        if info[field]:
                            info[field] = safe_text(info[field])
                    publish("incident", number, info)
            if metrics and (case or not incident_id):
                # Incident reports have no report_date. Match their service and KST detection day.
                params = {
                    "ids": metrics, "dataset": log_dataset(),
                    "day": case["detected_at"].astimezone(home.KST).date() if case else report_date,
                    "case_service": case["service"] if case else None,
                }
                for row in conn.execute(_METRICS, params).mappings():
                    publish("metric_aggregate", row["id"], dict(row))
            if events and (not incident_id or case):
                for row in _events(conn, case=case, ids=events, day=report_date):
                    kind = row["source_type"]
                    fields = (
                        _EVENT_FIELDS + _EXTRA_FIELDS
                        if kind == "event"
                        else _EVENT_FIELDS
                    )
                    detail = {k: row[k] for k in fields}
                    detail["timestamp"] = row["occurred_at"]
                    for field in ("event_name", "level", "outcome", "outcome_subject", "summary"):
                        if detail.get(field):
                            detail[field] = safe_text(detail[field])
                    publish(kind, row["event_id"], detail)
            if final and case:
                return {**{k: case[k] for k in _INFO_FIELDS}, "target": safe_text(case["service"])}
    except (RuntimeError, SQLAlchemyError):
        for group in refs.values():
            for item in group:
                item.update(source_status="unavailable", detail=None)
    return None

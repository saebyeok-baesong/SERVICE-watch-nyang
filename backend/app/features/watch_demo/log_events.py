"""Server-side dataset selection and event identity for wn_log reads."""

from typing import Literal

from sqlalchemy import text

from app.core.config import settings

LogDataset = Literal["demo", "production"]


def log_dataset() -> LogDataset:
    return settings.watch_log_dataset or ("demo" if settings.app_env == "local" else "production")


def event_scope(*, dataset: LogDataset | None = None) -> dict:
    selected = dataset or log_dataset()
    return {"dataset": selected, "allow_legacy": selected == "demo" and settings.app_env == "local", "replay": []}


# Raw security events and synthetic events share a destination table, but retain
# their original source types. Never expose an arbitrary security payload.
EVENTS_CTE = """
    WITH events AS (
        SELECT s.event_id::text AS event_id, s.occurred_at, s.received_at,
               s.service_id AS service, s.event_name, s.level, 'security' AS category,
               CASE WHEN s.payload->>'environment'=:dataset AND s.payload->>'category'='security'
                          AND s.payload->>'event_id'=s.event_id::text THEN s.payload END AS fields,
               s.incident_id AS raw_case, s.event_id AS sec_id, NULL::uuid AS app_id,
               NULL::bigint AS telemetry_id
        FROM wn_log.sec_event_log s
        WHERE s.payload->>'environment'=:dataset OR (:allow_legacy AND s.payload->>'environment' IS NULL)
           OR (:dataset='demo' AND s.event_id=ANY(CAST(:replay AS uuid[])))
        UNION ALL
        SELECT a.event_id::text, a.occurred_at, a.event_received_at, a.service, a.event_name, a.level,
               a.payload->>'category', a.payload, a.incident_id, NULL, a.event_id, NULL
        FROM wn_log.inf_service_event a
        WHERE a.payload->>'environment'=:dataset AND a.payload->>'category' IN ('application','audit','infrastructure')
          AND a.payload->>'event_id'=a.event_id::text
        UNION ALL
        SELECT t.data->>'event_id', t.time, t.received_at, t.data->>'service',
               t.data->>'event_name', t.data->>'level', 'infrastructure', t.data,
               NULL, NULL, NULL, t.telemetry_id
        FROM wn_log.inf_telemetry t
        WHERE t.type='log' AND t.data->>'environment'=:dataset
          AND t.data->>'category'='infrastructure'
    )
"""

# Both parts of the partitioned telemetry key identify a linked event.
EVIDENCE_MATCH = """
    (l.sec_event_id=e.sec_id OR l.inf_event_id=e.app_id OR
           (l.telemetry_id=e.telemetry_id AND l.telemetry_received_at=e.received_at))
"""

CASE_NUMBER = "coalesce(nullif(i.display_id,''),i.source_incident_id)"


def evidence_system() -> str:
    return "local_demo" if log_dataset() == "demo" else "wn_log"


def incident_domain(incident_id: str) -> str:
    return "security" if incident_id.startswith("SEC-") else "infrastructure"


def has_recovery(db, incident_id: str, *, event_ids: list[str] | None = None, resolved_at=None) -> bool:
    """A final report needs a matching recovery. AI retries must also match the frozen input."""
    return bool(db.scalar(text(EVENTS_CTE + f"""
        SELECT EXISTS (
            SELECT 1 FROM wn_log.incident i
            JOIN wn_log.incident_evidence l ON l.incident_id=i.id
            JOIN events e ON {EVIDENCE_MATCH}
            WHERE {CASE_NUMBER}=:incident AND i.domain=:domain
              AND i.environment=:dataset AND i.status IN ('resolved','closed')
              AND e.category IN (i.domain,'application','audit') AND e.event_id IS NOT NULL
              AND i.service=e.service AND l.link_type='recovery'
              AND e.fields->>'outcome'='success' AND e.occurred_at=i.resolved_at
              AND (CAST(:ids AS text[]) IS NULL OR e.event_id=ANY(CAST(:ids AS text[])))
              AND (CAST(:resolved AS timestamptz) IS NULL OR i.resolved_at=CAST(:resolved AS timestamptz))
        )
    """), {**event_scope(), "incident": incident_id, "domain": incident_domain(incident_id),
           "ids": event_ids, "resolved": resolved_at}))

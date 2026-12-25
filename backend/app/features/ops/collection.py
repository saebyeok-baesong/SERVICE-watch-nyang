"""Import only validated event metadata for the 08:30 production report."""

from sqlalchemy import text

from app.core.exceptions import AppError
from app.features.ops.client import get_client
from app.features.watch_reports.report_inputs import SERVICE

SECURITY = text("""
    INSERT INTO wn_log.sec_event_log
        (event_id, occurred_at, service_id, event_name, level, incident_id, payload, received_at)
    VALUES (:id, :at, :service, :name, :level, :case, CAST(:payload AS jsonb), :received)
    ON CONFLICT (event_id) DO NOTHING
""")
INFRA = text("""
    INSERT INTO wn_log.inf_service_event
        (event_id, occurred_at, service, event_name, level, incident_id, payload, event_received_at)
    VALUES (:id, :at, :service, :name, :level, :case, CAST(:payload AS jsonb), :received)
    ON CONFLICT (event_id) DO NOTHING
""")


def collect_events(db, start, end, cutoff):
    """Return the eligible event keys only after a complete OPS read, including an empty one."""
    client = get_client()
    cursors = set()
    event_ids = set()
    eligible = set()
    cursor = None
    try:
        while True:
            page = client.events(start, end, service=SERVICE, limit=200, cursor=cursor)
            if (page.start, page.end) != (start, end):
                raise RuntimeError("OPS_EVENT_PERIOD")
            batch = {SECURITY: [], INFRA: []}
            for row in page.events:
                event = row.event
                if event.service != SERVICE or not start <= event.timestamp < end:
                    raise RuntimeError("OPS_EVENT_SCOPE")
                event_ids.add(event.event_id)
                if event.environment != "production" or row.received_at > cutoff:
                    continue
                eligible.add((event.category, str(event.event_id)))
                security = event.category == "security"
                prefix = "SEC-" if security else "INF-"
                number = next((n for n in row.incident_ids if n.startswith(prefix)), None)
                batch[SECURITY if security else INFRA].append({
                    "id": event.event_id, "at": event.timestamp, "received": row.received_at,
                    "service": event.service, "name": event.event_name, "level": event.level,
                    "case": number, "payload": event.model_dump_json(),
                })
            for statement, items in batch.items():
                if items:
                    db.execute(statement, items)
            cursor = page.next_cursor
            if cursor is None:
                # total counts all matching rows before dataset and receipt-time filtering.
                # It can change between pages. Never certify a truncated result as zero.
                if len(event_ids) != page.total:
                    raise RuntimeError("OPS_EVENT_INCOMPLETE")
                return eligible
            if not cursor or cursor in cursors or not page.events:
                raise RuntimeError("OPS_EVENT_CURSOR")
            cursors.add(cursor)
    except AppError as error:
        raise RuntimeError(error.code) from None

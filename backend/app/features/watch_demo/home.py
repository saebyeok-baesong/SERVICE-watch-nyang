"""Dashboard summaries and log metadata. All reads use the authenticated service DB session."""

from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from hashlib import sha256
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException, Response
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import text
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.principal import ADMIN_ROLE, Principal
from app.features.watch_demo.log_events import CASE_NUMBER, LogDataset
from app.features.watch_demo.log_roles import LogArea
from app.features.watch_demo.report_roles import REPORT_ROLES
from app.features.watch_reports.sanitization import safe_text
from app.features.watch_reports.snapshot import valid_report_stage

LOG_PAGE_SIZE = 25
# The original security replay fixture uses production as its simulated environment.
# Only the isolated demo deployment imports those IDs. No other production rows are demo data.
REPLAY_IDS_DIGEST = "7abf88796e72f4a28afed1983b14ae5e4f2d8f467bd5153286c1c42c37d4f3ad"
REPLAY_SERVICES = (
    "watchnyang-replay", "watchnyang-rule-engine", "watchnyang-action-router",
    "watchnyang-notifier", "watchnyang-ai-analyzer",
)


def verified_replay_ids(conn) -> list[str]:
    """Service names alone cannot identify a demo row tagged as production."""
    ids = conn.scalars(text("""
        SELECT event_id::text FROM wn_log.sec_event_log
        WHERE payload->>'environment'='production' AND service_id=ANY(CAST(:services AS text[]))
        ORDER BY event_id LIMIT 98
    """), {"services": list(REPLAY_SERVICES)}).all()
    if not ids:
        return []
    if sha256(",".join(ids).encode()).hexdigest() != REPLAY_IDS_DIGEST:
        raise RuntimeError("Unverified security replay dataset")
    return list(ids)


class LogEvent(BaseModel):
    event_id: UUID
    occurred_at: datetime
    service_id: str
    event_name: str
    level: str


class SecurityLogIncident(BaseModel):
    incident_id: str
    event_count: int


class LocalLog(LogEvent):
    area: Literal["infrastructure", "security"]
    incident_ids: list[str]
    recorded_at: datetime


class LocalLogPage(BaseModel):
    items: list[LocalLog]
    incidents: list[SecurityLogIncident]
    total: int
    page_size: int


class LocalLogFilters(BaseModel):
    incident: str | None = Field(None, min_length=1, max_length=120)
    q: str | None = Field(None, max_length=120)
    level: Literal["DEBUG", "INFO", "WARN", "ERROR", "FATAL"] | None = None
    start_date: date | None = None
    end_date: date | None = None
    page: int = Field(1, ge=1, le=10_000)
    area: LogArea = "all"


# Project only the metadata used by the log menu. Raw security logs may carry
# an external case number without a corresponding incident row.
SECURITY_LOGS = """
    SELECT 'security' AS area, s.event_id, s.occurred_at, s.service_id, s.event_name, s.level,
           ARRAY(
               SELECT s.incident_id WHERE nullif(s.incident_id, '') IS NOT NULL
               UNION
               SELECT coalesce(nullif(i.display_id, ''), i.source_incident_id)
               FROM wn_log.incident_evidence ie
               JOIN wn_log.incident i ON i.id = ie.incident_id
               WHERE ie.sec_event_id = s.event_id AND i.domain = 'security'
                 AND i.environment = :dataset
               ORDER BY 1
           ) AS incident_ids,
           s.received_at AS recorded_at, s.id AS source_order
    FROM wn_log.sec_event_log s
    WHERE (
        s.payload->>'environment' = :dataset
        OR (:dataset = 'demo' AND (
            (:local AND s.payload->>'environment' IS NULL)
            OR s.event_id = ANY(CAST(:replay AS uuid[]))
        ))
    )
"""
# The copy preserves the original event UUID in data; incident links use both
# parts of the telemetry key. Metrics, spans and service/audit events stay out.
INFRASTRUCTURE_LOGS = """
    SELECT 'infrastructure' AS area, (t.data->>'event_id')::uuid AS event_id,
           t.time AS occurred_at, t.data->>'service' AS service_id,
           t.data->>'event_name' AS event_name, t.data->>'level' AS level,
           ARRAY(
               SELECT DISTINCT coalesce(nullif(i.display_id, ''), i.source_incident_id)
               FROM wn_log.incident_evidence ie
               JOIN wn_log.incident i ON i.id = ie.incident_id
               WHERE ie.telemetry_id = t.telemetry_id AND ie.telemetry_received_at = t.received_at
                 AND i.domain = 'infrastructure' AND i.environment = :dataset
               ORDER BY 1
           ) AS incident_ids,
           t.received_at AS recorded_at, NULL::bigint AS source_order
    FROM wn_log.inf_telemetry t
    WHERE t.type = 'log' AND t.data->>'category' = 'infrastructure'
      AND t.data->>'environment' = :dataset
    UNION ALL
    SELECT 'infrastructure', a.event_id, a.occurred_at, a.service, a.event_name, a.level,
           ARRAY(SELECT a.incident_id WHERE a.incident_id LIKE 'INF-%'),
           a.event_received_at, NULL::bigint
    FROM wn_log.inf_service_event a
    WHERE a.payload->>'category' = 'infrastructure' AND a.payload->>'environment' = :dataset
      AND a.payload->>'event_id' = a.event_id::text
      AND NOT EXISTS (
          SELECT 1 FROM wn_log.inf_telemetry t
          WHERE t.type='log' AND t.data->>'category'='infrastructure'
            AND t.data->>'environment'=:dataset AND t.data->>'event_id'=a.event_id::text
      )
"""


@contextmanager
def log_read_errors():
    try:
        yield
    except (RuntimeError, SQLAlchemyError, ValidationError) as exc:
        raise HTTPException(
            503, "서비스 DB에서 조회하지 못했습니다.",
            headers={"X-Watch-Error": "DB_UNAVAILABLE", "Cache-Control": "no-store"},
        ) from exc


def read_log_page(
    conn, response: Response, filters: LocalLogFilters, *, area: LogArea,
    dataset: LogDataset,
) -> LocalLogPage:
    """Read only the permitted areas from the service DB's wn_log schema."""
    conditions: list[str] = []
    params = {
        "dataset": dataset, "local": settings.app_env == "local",
        "offset": (filters.page - 1) * LOG_PAGE_SIZE,
        "limit": LOG_PAGE_SIZE,
    }
    sources: list[str] = []
    if area in ("all", "security"):
        params["replay"] = verified_replay_ids(conn) if dataset == "demo" else []
        sources.append(SECURITY_LOGS)
    if area in ("all", "infrastructure"):
        sources.append(INFRASTRUCTURE_LOGS)
    source_query = "WITH local_logs AS (" + " UNION ALL ".join(sources) + ")"
    if filters.incident is not None:
        conditions.append(":incident = ANY(incident_ids)")
        params["incident"] = filters.incident
    if filters.level is not None:
        conditions.append("level = :level")
        params["level"] = filters.level
    if filters.start_date is not None or filters.end_date is not None:
        if filters.start_date is None or filters.end_date is None:
            raise HTTPException(status_code=422, detail="시작일과 종료일을 모두 입력해 주세요.")
        if filters.start_date > filters.end_date:
            raise HTTPException(status_code=422, detail="종료일은 시작일과 같거나 이후여야 합니다.")
        conditions.append("occurred_at >= (CAST(:start_date AS timestamp) AT TIME ZONE 'Asia/Seoul')")
        conditions.append("occurred_at < (CAST(CAST(:end_date AS date) + 1 AS timestamp) AT TIME ZONE 'Asia/Seoul')")
        params.update(start_date=filters.start_date, end_date=filters.end_date)
    if filters.q and filters.q.strip():
        conditions.append("""(
            strpos(lower(event_name), :search) > 0
            OR strpos(lower(service_id), :search) > 0
            OR strpos(event_id::text, :search) > 0
            OR EXISTS (SELECT 1 FROM unnest(incident_ids) AS ids(incident_id)
                       WHERE strpos(lower(ids.incident_id), :search) > 0)
        )""")
        params["search"] = filters.q.strip().lower()
    where = " WHERE " + " AND ".join(conditions) if conditions else ""

    total = conn.execute(
        text(f"{source_query} SELECT count(*) FROM local_logs{where}"), params
    ).scalar_one()
    items = conn.execute(
        text(f"""
            {source_query}
            SELECT area, event_id, occurred_at, service_id, event_name, level, incident_ids, recorded_at
            FROM local_logs{where}
            ORDER BY occurred_at DESC, area, source_order DESC NULLS LAST, event_id DESC
            LIMIT :limit OFFSET :offset
            """),
        params,
    ).mappings()
    rows = [LocalLog.model_validate(row) for row in items]
    incidents = conn.execute(
        text(f"""
            {source_query}
            SELECT ids.incident_id, count(*) AS event_count
            FROM local_logs CROSS JOIN LATERAL unnest(incident_ids) AS ids(incident_id)
            GROUP BY ids.incident_id ORDER BY ids.incident_id
            """),
        params,
    ).mappings()
    incident_counts = [SecurityLogIncident.model_validate(row) for row in incidents]

    response.headers["Cache-Control"] = "private, no-store"
    return LocalLogPage(
        items=rows, incidents=incident_counts, total=total, page_size=LOG_PAGE_SIZE
    )


HOME_METRIC_COLUMNS = "c.category, m.id, m.metric_name, m.value, m.unit, m.status, m.numerator, m.denominator"
HOME_METRIC_SOURCE = """
    FROM wn_log.daily_metric m
    JOIN wn_log.daily_collection c ON c.id = m.collection_id
    WHERE ((c.provider = 'synthetic') = (:dataset = 'demo'))
"""


# A missing count is not an empty result. Older imports can lack record_count.
_COLLECTION_COMPLETE = """
    c.status = 'complete' AND (m.value = c.record_count OR (c.record_count IS NULL AND m.value > 0))
"""

# Use the same completion rule for the worker, dashboard rows and latest basis date.
HOME_COLLECTIONS = text(f"""
    WITH bounds AS (
        SELECT CAST(:day AS date)::timestamp AT TIME ZONE 'Asia/Seoul' AS starts_at,
               (CAST(:day AS date) + 1)::timestamp AT TIME ZONE 'Asia/Seoul' AS ends_at
    )
    SELECT target.category AS target,
           CASE WHEN {_COLLECTION_COMPLETE} THEN 'complete' ELSE 'check' END AS status,
           m.value::bigint AS count, c.last_received_at
    FROM (VALUES ('infrastructure'), ('security')) AS target(category)
    LEFT JOIN wn_log.daily_collection c
      ON c.category = target.category AND c.report_date = :day
      AND c.service = 'maemusae-api' AND ((c.provider = 'synthetic') = (:dataset = 'demo'))
    LEFT JOIN wn_log.daily_metric m
      ON m.collection_id = c.id AND m.metric_name = 'event_count' AND m.status = 'available'
    UNION ALL
    SELECT 'security_incident', 'complete', count(*), NULL::timestamptz
    FROM wn_log.incident i CROSS JOIN bounds
    WHERE i.domain = 'security' AND i.environment = :dataset AND i.service = 'maemusae-api'
      AND i.detected_at >= bounds.starts_at AND i.detected_at < bounds.ends_at
""").bindparams(dataset="demo")


HOME_COLLECTION_TIMING = text(f"""
    -- copy_wn_log supplies a parent for legacy aggregate-only days. Its zero-duration
    -- 'check' row is derived from the synthetic collection timestamps, not a lookup.
    WITH lookup_runs AS (
        SELECT r.report_date, r.status
        FROM wn_log.daily_lookup_run r
        WHERE r.report_date <= :target_day
          AND NOT EXISTS (
              SELECT 1 FROM wn_log.daily_collection foreign_set
              WHERE foreign_set.report_date = r.report_date AND foreign_set.service = 'maemusae-api'
                AND ((foreign_set.provider = 'synthetic') <> (:dataset = 'demo'))
          )
          AND NOT (
              r.status = 'check' AND r.started_at = r.finished_at
              AND EXISTS (
                  SELECT 1 FROM wn_log.daily_collection parent
                  WHERE parent.report_date = r.report_date
                  HAVING bool_and(parent.provider = 'synthetic' AND parent.record_count IS NULL
                                  AND parent.collected_at = r.started_at)
              )
          )
    ), completed_dates AS (
        SELECT c.report_date
        FROM wn_log.daily_collection c
        JOIN wn_log.daily_metric m ON m.collection_id = c.id
        LEFT JOIN lookup_runs r ON r.report_date = c.report_date
        WHERE c.report_date <= :eligible_day
          AND ((c.provider = 'synthetic') = (:dataset = 'demo')) AND c.service = 'maemusae-api'
          AND c.category IN ('infrastructure', 'security') AND {_COLLECTION_COMPLETE}
          AND c.collected_at <= :observed_at
          AND m.metric_name = 'event_count' AND m.status = 'available'
          AND (r.report_date IS NULL OR r.status = 'complete')
        GROUP BY c.report_date
        HAVING count(*) = 2
    )
    SELECT (SELECT max(report_date) FROM completed_dates) AS basis_date,
           (SELECT status FROM lookup_runs WHERE report_date = :target_day) AS run_status,
           EXISTS (
               SELECT 1 FROM wn_log.daily_collection c
               WHERE c.report_date = :target_day
                 AND ((c.provider = 'synthetic') = (:dataset = 'demo')) AND c.service = 'maemusae-api'
                 AND c.category IN ('infrastructure', 'security') AND c.collected_at <= :observed_at
           ) AS has_snapshot
""")
KST = ZoneInfo("Asia/Seoul")
DAILY_LOOKUP_TIME = time(8, 30)


def read_home_collection_overview(conn, *, now: datetime | None = None, dataset: LogDataset = "demo"):
    local_now = (now or datetime.now(KST)).astimezone(KST)
    target_day = local_now.date() - timedelta(days=1)
    scheduled = local_now.time() < DAILY_LOOKUP_TIME
    eligible_day = target_day - timedelta(days=1) if scheduled else target_day
    timing = conn.execute(HOME_COLLECTION_TIMING, {
        "dataset": dataset, "target_day": target_day, "eligible_day": eligible_day, "observed_at": local_now,
    }).mappings().one()
    basis_day = timing["basis_date"]
    rows = []
    if scheduled:
        status = "scheduled"
    elif timing["run_status"] in ("running", "failed"):
        status = timing["run_status"]
    elif basis_day == target_day:
        status = "complete"
    elif timing["has_snapshot"] or timing["run_status"] in ("check", "complete"):
        status = "check"
    else:
        status = "waiting"
    if status in ("check", "complete"):
        rows = [dict(row) for row in conn.execute(HOME_COLLECTIONS, {"day": target_day, "dataset": dataset}).mappings()]
    return {
        "basis_date": basis_day.isoformat() if basis_day else None,
        "target_date": target_day.isoformat(),
        "status": status,
        "collections": rows,
    }


HOME_INCIDENTS = text(f"""
    WITH bounds AS (
        SELECT CAST(:day AS date)::timestamp AT TIME ZONE 'Asia/Seoul' AS starts_at,
               (CAST(:day AS date) + 1)::timestamp AT TIME ZONE 'Asia/Seoul' AS ends_at
    )
    SELECT {CASE_NUMBER} AS incident_id,
           i.domain, i.title, i.severity, i.status, i.detected_at,
           COALESCE(i.occurred_at, i.detected_at) < bounds.starts_at AS earlier
    FROM wn_log.incident i CROSS JOIN bounds
    WHERE i.environment = :dataset AND (:area = 'all' OR i.domain = :area)
      AND (
          (i.status IN ('investigating', 'mitigating')
           AND COALESCE(i.occurred_at, i.detected_at) < bounds.ends_at)
          OR (i.status IN ('resolved', 'closed')
              AND i.resolved_at >= bounds.starts_at AND i.resolved_at < bounds.ends_at)
      )
    ORDER BY i.detected_at DESC, incident_id
""")


def read_dashboard_section(
    conn, *, dataset: LogDataset, metrics_date: date | None,
    incidents_date: date | None, incident_area: LogArea, collection_date: date | None, collection_overview: bool,
):
    """Only the selected section may be returned from the service API."""
    if collection_overview:
        return read_home_collection_overview(conn, dataset=dataset)

    if collection_date is not None:
        rows = conn.execute(HOME_COLLECTIONS, {"day": collection_date, "dataset": dataset}).mappings()
        return {"report_date": collection_date.isoformat(), "collections": [dict(row) for row in rows]}

    if incidents_date is not None:
        rows = conn.execute(
            HOME_INCIDENTS, {"dataset": dataset, "day": incidents_date, "area": incident_area}
        ).mappings()
        outcome: dict[str, list[dict]] = {"open_incidents": [], "completed_incidents": []}
        for row in rows:
            group = "open_incidents" if row["status"] in ("investigating", "mitigating") else "completed_incidents"
            outcome[group].append({**row, "title": safe_text(row["title"])})
        return {"report_date": incidents_date.isoformat(), **outcome}

    if metrics_date is not None:
        rows = conn.execute(
            text(f"""
            SELECT c.report_date, {HOME_METRIC_COLUMNS}
            {HOME_METRIC_SOURCE}
            AND c.report_date IN (:day, CAST(:day AS date) - 1)
            AND c.category = 'application' AND c.service = 'maemusae-api'
            AND m.metric_name IN ('request_count', 'http_5xx_rate', 'login_failure_count')
            ORDER BY c.report_date, m.metric_name
            """),
            {"day": metrics_date, "dataset": dataset},
        ).mappings().all()
        return {
            "report_date": metrics_date.isoformat(),
            "metrics": [dict(row) for row in rows if row["report_date"] == metrics_date],
            "previous_metrics": [dict(row) for row in rows if row["report_date"] != metrics_date],
        }

    raise HTTPException(422, "조회할 항목을 지정해 주세요.")


def _accessible_reports(db: Session, principal: Principal, *, report_no: str | None = None):
    """Latest visible revision per report. Pending work belongs only to its current assignee."""
    return db.execute(text("""
        WITH accessible AS (
            SELECT r.id AS report_id, r.report_no, r.kind, r.report_date,
                   v.id AS revision_id, v.revision_no, v.title, v.report_stage,
                   v.status, v.created_at, r.created_by AS report_author, v.created_by AS revision_author,
                   row_number() OVER (PARTITION BY r.id ORDER BY v.revision_no DESC) AS row_no
            FROM wn_report r JOIN wn_report_revision v ON v.report_id = r.id
            WHERE (CAST(:report_no AS text) IS NULL OR r.report_no=:report_no) AND v.deleted_yn='N' AND (
                :is_admin OR r.created_by=:user_id OR v.created_by=:user_id
                OR (
                    :is_author AND r.created_by IS NULL AND v.created_by IS NULL
                    AND v.revision_no=0 AND v.status='draft' AND v.source_type IN ('ai','system')
                    AND ((r.kind='daily' AND v.report_stage IS NULL)
                        OR (r.kind='incident' AND r.incident_id IS NOT NULL AND v.report_stage='final'))
                    AND NOT EXISTS (
                        SELECT 1 FROM wn_report_revision n WHERE n.report_id=r.id AND n.revision_no>0
                        AND (n.deleted_yn='N' OR n.created_by IS DISTINCT FROM :user_id)
                    )
                )
                OR EXISTS (
                    SELECT 1 FROM wn_approval_request ar
                    LEFT JOIN wn_approval_step ast ON ast.request_id=ar.id
                    WHERE ar.revision_id=v.id AND (ar.requested_by=:user_id OR ast.approver_id=:user_id)
                )
                OR (v.status='delivered' AND EXISTS (
                    SELECT 1 FROM wn_delivery_batch batch
                    JOIN wn_delivery_recipient rec ON rec.batch_id=batch.id
                    WHERE batch.revision_id=v.id AND rec.recipient_user_id=:user_id AND rec.status='sent'
                ))
            )
        )
        SELECT a.report_no, a.kind, a.report_date, a.revision_id, a.revision_no, a.title,
               a.report_stage, a.status, a.created_at,
               pending.step_no AS pending_step, COALESCE(pending.resubmitted,false) AS resubmitted,
               CASE WHEN NOT EXISTS (
                   SELECT 1 FROM wn_report_revision newer
                   WHERE newer.report_id=a.report_id AND newer.revision_no>a.revision_no AND newer.deleted_yn='N'
               ) THEN CASE
                   WHEN pending.approver_id=:user_id AND (
                       (pending.step_no=1 AND :is_first) OR (pending.step_no=2 AND :is_second)
                   ) THEN 'approve'
                   WHEN :is_author AND a.status='rejected'
                        AND COALESCE(a.revision_author,a.report_author,rejected.requested_by)=:user_id
                       THEN 'revise'
               END END AS my_task
        FROM accessible a
        LEFT JOIN LATERAL (
            SELECT ast.step_no, ast.approver_id, prev.request_id IS NOT NULL AS resubmitted
            FROM wn_approval_request ar
            LEFT JOIN wn_reporting.approval_resubmission prev ON prev.request_id=ar.id
            JOIN wn_approval_step ast ON ast.request_id=ar.id
            WHERE ar.revision_id=a.revision_id AND ar.status='pending' AND ast.decision='pending'
            ORDER BY ar.requested_at DESC, ast.step_no LIMIT 1
        ) pending ON a.status='approval_pending'
        LEFT JOIN LATERAL (
            SELECT ar.requested_by FROM wn_approval_request ar
            WHERE ar.revision_id=a.revision_id AND ar.status='rejected'
            ORDER BY ar.requested_at DESC, ar.id DESC LIMIT 1
        ) rejected ON a.status='rejected'
        WHERE a.row_no=1
        ORDER BY a.created_at DESC, a.report_no
    """), {
        "user_id": principal.user_id, "report_no": report_no,
        "is_admin": ADMIN_ROLE in principal.roles,
        "is_author": REPORT_ROLES["author"][0] in principal.roles,
        "is_first": REPORT_ROLES["first"][0] in principal.roles,
        "is_second": REPORT_ROLES["second"][0] in principal.roles,
    }).mappings().all()


def approved_documents(db: Session, *, user_id: int | None = None, report_no: str | None = None):
    """Resolve the exact revision approved by a completed request."""
    query = text("""
        SELECT DISTINCT ON (r.report_no)
            r.report_no, r.kind, r.report_date, v.id AS revision_id, v.revision_no, v.title,
            v.report_stage, v.status, v.created_at, a.id AS approval_request_id,
            finalized.decided_at AS approved_at,
            (a.requested_by=CAST(:user_id AS integer) OR finalized.in_line) AS can_read,
            (COALESCE(v.created_by, r.created_by)=CAST(:user_id AS integer)
             OR finalized.in_line) AS pdf_participant
        FROM wn_report r
        JOIN wn_report_revision v ON v.report_id=r.id AND v.status='approved'
        JOIN wn_approval_request a ON a.revision_id=v.id AND a.status='approved'
        JOIN LATERAL (
            SELECT max(s.decided_at) FILTER (WHERE s.action IN ('final','final_and_send')) AS decided_at,
                   bool_or(s.approver_id=CAST(:user_id AS integer)) AS in_line
            FROM wn_approval_step s
            WHERE s.request_id=a.id AND s.decision='approved' AND s.decided_at IS NOT NULL
              AND s.action IN ('next','final','final_and_send')
        ) finalized ON finalized.decided_at IS NOT NULL
        WHERE v.deleted_yn='N' AND (CAST(:report_no AS text) IS NULL OR r.report_no=:report_no)
        ORDER BY r.report_no DESC, v.revision_no DESC, finalized.decided_at DESC, a.id
    """)
    try:
        return db.execute(query, {"user_id": user_id, "report_no": report_no}).mappings().all()
    except OperationalError as exc:
        raise HTTPException(
            503, "보고서 DB에 연결할 수 없습니다.",
            headers={"X-Watch-Error": "DB_UNAVAILABLE", "Cache-Control": "private, no-store"},
        ) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(503, "승인본을 조회하지 못했습니다.") from exc


def can_download_pdf(row, principal: Principal) -> bool:
    """Only call with the exact finalized revision selected by approved_documents."""
    return (
        row["revision_no"] > 0 and valid_report_stage(row["kind"], row)
        and (ADMIN_ROLE in principal.roles or bool(row["pdf_participant"]))
    )


def can_open_report(db: Session, principal: Principal, report_no: str) -> bool:
    """Apply the same participant restriction as read_report_detail, without opening the document."""
    approved = approved_documents(db, user_id=principal.user_id, report_no=report_no)
    if approved:
        return bool(approved[0]["can_read"])
    return bool(_accessible_reports(db, principal, report_no=report_no))


def _add_report_authors(db: Session, rows: list[dict]) -> None:
    """Resolve only the revisions selected for this viewer, including finalized approvals."""
    if not rows:
        return
    authors = dict(db.execute(text("""
        SELECT v.id, CASE WHEN v.source_type IN ('ai', 'system') THEN '시스템'
                          ELSE NULLIF(btrim(u.name), '') END AS author_name
        FROM wn_report_revision v
        LEFT JOIN users u ON u.id = v.created_by AND u.deleted_at IS NULL
        WHERE v.id = ANY(CAST(:ids AS uuid[])) AND v.deleted_yn = 'N'
    """), {"ids": [row["revision_id"] for row in rows]}).all())
    for row in rows:
        row["author_name"] = authors.get(row["revision_id"])


# Apply this only after resolving the visible revision. A previous operational
# revision must never be substituted for an unverified current approval or task.
_OPERATIONAL_REVISION = """
    (SELECT bool_and(e.source_system = 'wn_log') FROM wn_report_evidence e WHERE e.revision_id = v.id)
"""


def visible_reports(db: Session, principal: Principal, *, include_author: bool = False, operational: bool = False):
    """The dashboard, list and detail resolve the same completed approval."""
    approved = {r["report_no"]: r for r in approved_documents(db, user_id=principal.user_id)}
    rows = [dict(row) for row in _accessible_reports(db, principal) if row["report_no"] not in approved]
    for item in approved.values():
        if item["can_read"]:
            row = dict(item)
            row.pop("can_read")
            row.pop("pdf_participant")
            row.pop("approved_at")
            row.pop("approval_request_id")
            rows.append({**row, "my_task": None, "pending_step": None})
    if operational and rows:
        verified = set(db.scalars(text(f"""
            SELECT v.id FROM wn_report_revision v
            WHERE v.id = ANY(CAST(:ids AS uuid[])) AND {_OPERATIONAL_REVISION}
        """), {"ids": [row["revision_id"] for row in rows]}))
        rows = [row for row in rows if row["revision_id"] in verified]
    if include_author:
        _add_report_authors(db, rows)
    for row in rows:
        row.pop("revision_id")
    return rows


def _report_menu_sort_key(row: dict) -> tuple[bool, str, int]:
    if row["kind"] == "daily":
        return True, row["report_no"], row["revision_no"]
    # RPT-I-{영역}-YYYYMMDD-NNN에서 판 번호와 별개인 사건 순번을 읽는다.
    _, incident_day, sequence = row["report_no"].rsplit("-", 2)
    return False, incident_day, int(sequence)


def read_report_menu(db: Session, principal: Principal):
    rows = visible_reports(db, principal, include_author=True)
    rows.sort(key=_report_menu_sort_key, reverse=True)
    return {"reports": rows}


def read_report_list(db: Session, principal: Principal, *, daily_date: date | None = None, operational: bool = False):
    rows = visible_reports(db, principal, operational=operational)
    daily_missing = None
    if daily_date is not None:
        daily_missing = not db.scalar(text(f"""
            SELECT EXISTS (
                SELECT 1 FROM wn_report r JOIN wn_report_revision v ON v.report_id = r.id
                WHERE r.kind='daily' AND r.report_date=:day AND v.deleted_yn='N'
                  AND (NOT :operational OR {_OPERATIONAL_REVISION})
            )
        """), {"day": daily_date, "operational": operational})
    return {"reports": rows, "daily_missing": daily_missing}

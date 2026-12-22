"""Read-only pages backed by the local preview databases."""

from datetime import date, datetime, time, timedelta
from functools import lru_cache
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.audit.service import record_event
from app.core.config import settings
from app.core.database import get_db
from app.core.exceptions import ForbiddenError
from app.core.principal import ADMIN_ROLE, Principal, require_login

router = APIRouter(prefix="/watch-demo", tags=["local-demo"])
LOG_PAGE_SIZE = 25
LogArea = Literal["all", "infrastructure", "security"]
SECURITY_LOG_ROLE = "WATCH_SECURITY"
INFRASTRUCTURE_LOG_ROLE = "WATCH_INFRA"
LOG_ROLE_AREAS: dict[str, LogArea] = {
    SECURITY_LOG_ROLE: "security",
    INFRASTRUCTURE_LOG_ROLE: "infrastructure",
}


class LogEvent(BaseModel):
    event_id: UUID
    occurred_at: datetime
    service_id: str
    event_name: str
    level: str


class SecurityLog(LogEvent):
    incident_id: str | None
    received_at: datetime


class SecurityLogIncident(BaseModel):
    incident_id: str
    event_count: int


class SecurityLogPage(BaseModel):
    items: list[SecurityLog]
    incidents: list[SecurityLogIncident]
    total: int
    page_size: int


class LocalLog(LogEvent):
    area: Literal["infrastructure", "security"]
    incident_ids: list[str]
    recorded_at: datetime


class LocalLogPage(BaseModel):
    items: list[LocalLog]
    incidents: list[SecurityLogIncident]
    total: int
    page_size: int


class SecurityLogFilters(BaseModel):
    incident: str | None = Field(None, min_length=1, max_length=120)
    q: str | None = Field(None, max_length=120)
    level: Literal["DEBUG", "INFO", "WARN", "ERROR", "FATAL"] | None = None
    start_date: date | None = None
    end_date: date | None = None
    page: int = Field(1, ge=1, le=10_000)


class LocalLogFilters(SecurityLogFilters):
    area: LogArea = "all"


def local_service_db_url():
    url = make_url(settings.database_url)
    if (
        settings.app_env != "local"
        or url.host not in ("localhost", "127.0.0.1", "::1")
        or url.port != 55432
        or url.database != "watchnyang_service"
    ):
        raise RuntimeError("demo source is only available for local development")
    return url


@lru_cache(maxsize=1)
def source_engine():
    return create_engine(
        local_service_db_url().set(database="watchnyang_source_local"),
        pool_pre_ping=True,
        connect_args={
            "connect_timeout": 3,
            "options": "-c default_transaction_read_only=on",
        },
    )


def authorized_log_area(principal: Principal, requested: LogArea) -> LogArea:
    if ADMIN_ROLE in principal.roles:
        return requested

    allowed = [area for role, area in LOG_ROLE_AREAS.items() if role in principal.roles]
    if requested in allowed:
        return requested
    if requested == "all" and allowed:
        return allowed[0] if len(allowed) == 1 else "all"
    raise ForbiddenError("FORBIDDEN", "이 영역의 로그를 조회할 권한이 없습니다.")


@router.get("/security-logs")
def security_logs(
    response: Response,
    filters: Annotated[SecurityLogFilters, Query()],
    principal: Principal = Depends(require_login),
) -> SecurityLogPage:
    authorized_log_area(principal, "security")
    return read_security_logs(response, filters)


def read_security_logs(
    response: Response, filters: SecurityLogFilters, *, service_ids: tuple[str, ...] = ()
) -> SecurityLogPage:
    page = read_local_logs(response, filters, area="security", service_ids=service_ids)
    return SecurityLogPage(
        items=[
            SecurityLog(
                **log.model_dump(),
                incident_id=next(iter(log.incident_ids), None),
                received_at=log.recorded_at,
            )
            for log in page.items
        ],
        incidents=page.incidents,
        total=page.total,
        page_size=page.page_size,
    )


@router.get("/logs")
def local_logs(
    response: Response,
    filters: Annotated[LocalLogFilters, Query()],
    principal: Principal = Depends(require_login),
) -> LocalLogPage:
    area = authorized_log_area(principal, filters.area)
    return read_local_logs(response, filters, area=area)


SECURITY_LOGS = """
    SELECT 'security' AS area, event_id, occurred_at, service_id, event_name, level,
           array_remove(ARRAY[nullif(incident_id, '')], NULL) AS incident_ids,
           received_at AS recorded_at, id AS source_order
    FROM public.sec_event_log
"""
INFRASTRUCTURE_LOGS = """
    SELECT 'infrastructure' AS area, e.event_id, e.timestamp AS occurred_at,
           e.service AS service_id, e.event_name, e.level,
           ARRAY(SELECT ie.incident_id FROM wn_log_demo.incident_event ie
                 JOIN wn_log_demo.incident i ON i.incident_id = ie.incident_id
                 WHERE ie.event_id = e.event_id AND i.environment = 'demo'
                 ORDER BY ie.incident_id) AS incident_ids,
           e.observed_at AS recorded_at, NULL::bigint AS source_order
    FROM wn_log_demo.event e
    WHERE e.category = 'infrastructure' AND e.environment = 'demo'
"""


def read_local_logs(
    response: Response, filters: SecurityLogFilters, *, area: LogArea,
    service_ids: tuple[str, ...] = (),
) -> LocalLogPage:
    """Read allowlisted metadata from the local sources in the chosen area."""
    conditions: list[str] = []
    params: dict[str, str | int | date | list[str]] = {
        "offset": (filters.page - 1) * LOG_PAGE_SIZE,
        "limit": LOG_PAGE_SIZE,
    }
    sources: list[str] = []
    if area in ("all", "security"):
        security = SECURITY_LOGS
        if service_ids:
            security += " WHERE service_id = ANY(CAST(:service_ids AS text[]))"
            params["service_ids"] = list(service_ids)
        sources.append(security)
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

    try:
        with source_engine().connect().execution_options(isolation_level="REPEATABLE READ") as conn:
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
    except (RuntimeError, SQLAlchemyError) as exc:
        raise HTTPException(status_code=503, detail="로컬 로그를 불러오지 못했습니다.") from exc

    response.headers["Cache-Control"] = "private, no-store"
    return LocalLogPage(
        items=rows, incidents=incident_counts, total=total, page_size=LOG_PAGE_SIZE
    )


HOME_METRIC_COLUMNS = "c.category, m.id, m.metric_name, m.value, m.unit, m.status, m.numerator, m.denominator"
HOME_METRIC_SOURCE = """
    FROM wn_log_demo.daily_metric m
    JOIN wn_log_demo.daily_collection c ON c.id = m.collection_id
    WHERE c.provider = 'synthetic'
"""
HOME_COLLECTIONS = text("""
    WITH bounds AS (
        SELECT CAST(:day AS date)::timestamp AT TIME ZONE 'Asia/Seoul' AS starts_at,
               (CAST(:day AS date) + 1)::timestamp AT TIME ZONE 'Asia/Seoul' AS ends_at
    )
    SELECT target.category AS target,
           CASE WHEN c.status = 'complete' AND m.value > 0 THEN 'complete' ELSE 'check' END AS status,
           m.value::bigint AS count, c.last_received_at
    FROM (VALUES ('infrastructure'), ('security')) AS target(category)
    LEFT JOIN wn_log_demo.daily_collection c
      ON c.category = target.category AND c.report_date = :day
      AND c.service = 'maemusae-api' AND c.provider = 'synthetic'
    LEFT JOIN wn_log_demo.daily_metric m
      ON m.collection_id = c.id AND m.metric_name = 'event_count' AND m.status = 'available'
    UNION ALL
    SELECT 'security_incident', 'complete', count(*), NULL::timestamptz
    FROM wn_log_demo.incident i CROSS JOIN bounds
    WHERE i.domain = 'security' AND i.environment = 'demo' AND i.service = 'maemusae-api'
      AND i.detected_at >= bounds.starts_at AND i.detected_at < bounds.ends_at
""")
HOME_COLLECTION_TIMING = text("""
    WITH completed_dates AS (
        SELECT c.report_date
        FROM wn_log_demo.daily_collection c
        JOIN wn_log_demo.daily_metric m ON m.collection_id = c.id
        LEFT JOIN wn_log_demo.daily_lookup_run r ON r.report_date = c.report_date
        WHERE c.report_date <= :eligible_day
          AND c.provider = 'synthetic' AND c.service = 'maemusae-api'
          AND c.category IN ('infrastructure', 'security') AND c.status = 'complete'
          AND c.collected_at <= :observed_at
          AND m.metric_name = 'event_count' AND m.status = 'available' AND m.value > 0
          AND (r.report_date IS NULL OR r.status = 'complete')
        GROUP BY c.report_date
        HAVING count(*) = 2
    )
    SELECT (SELECT max(report_date) FROM completed_dates) AS basis_date,
           (SELECT status FROM wn_log_demo.daily_lookup_run WHERE report_date = :target_day) AS run_status,
           EXISTS (
               SELECT 1 FROM wn_log_demo.daily_collection c
               WHERE c.report_date = :target_day
                 AND c.provider = 'synthetic' AND c.service = 'maemusae-api'
                 AND c.category IN ('infrastructure', 'security') AND c.collected_at <= :observed_at
           ) AS has_snapshot
""")
KST = ZoneInfo("Asia/Seoul")
DAILY_LOOKUP_TIME = time(8, 30)


def read_home_collection_overview(conn, *, now: datetime | None = None):
    local_now = (now or datetime.now(KST)).astimezone(KST)
    target_day = local_now.date() - timedelta(days=1)
    scheduled = local_now.time() < DAILY_LOOKUP_TIME
    eligible_day = target_day - timedelta(days=1) if scheduled else target_day
    timing = conn.execute(HOME_COLLECTION_TIMING, {
        "target_day": target_day, "eligible_day": eligible_day, "observed_at": local_now,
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
        rows = [dict(row) for row in conn.execute(HOME_COLLECTIONS, {"day": target_day}).mappings()]
    return {
        "basis_date": basis_day.isoformat() if basis_day else None,
        "target_date": target_day.isoformat(),
        "status": status,
        "collections": rows,
    }


HOME_INCIDENTS = text("""
    WITH bounds AS (
        SELECT CAST(:day AS date)::timestamp AT TIME ZONE 'Asia/Seoul' AS starts_at,
               (CAST(:day AS date) + 1)::timestamp AT TIME ZONE 'Asia/Seoul' AS ends_at
    )
    SELECT i.incident_id, i.domain, i.title, i.severity, i.status, i.detected_at,
           COALESCE(i.occurred_at, i.detected_at) < bounds.starts_at AS earlier
    FROM wn_log_demo.incident i CROSS JOIN bounds
    WHERE i.environment = 'demo' AND (:area = 'all' OR i.domain = :area)
      AND (
          (i.status IN ('investigating', 'mitigating')
           AND COALESCE(i.occurred_at, i.detected_at) < bounds.ends_at)
          OR (i.status IN ('resolved', 'closed')
              AND i.resolved_at >= bounds.starts_at AND i.resolved_at < bounds.ends_at)
      )
    ORDER BY i.detected_at DESC, i.incident_id
""")


@router.get("/home3")
def local_home3(
    request: Request, response: Response,
    metrics_date: date | None = None, incidents_date: date | None = None,
    collection_date: date | None = None, collection_overview: bool = False,
):
    area: LogArea = "all"
    if incidents_date is not None:
        area = authorized_log_area(require_login(request), area)
        response.headers["Cache-Control"] = "private, no-store"
    if collection_date is not None or collection_overview:
        response.headers["Cache-Control"] = "no-store"
    return home3(
        metrics_date, incidents_date=incidents_date, incident_area=area,
        collection_date=collection_date, collection_overview=collection_overview,
    )


def home3(
    metrics_date: date | None = None, *,
    incidents_date: date | None = None, incident_area: LogArea = "all", collection_date: date | None = None,
    collection_overview: bool = False,
):
    """Serve local sample data or a date-specific section of the home."""
    if sum(day is not None for day in (metrics_date, incidents_date, collection_date)) + collection_overview > 1:
        raise HTTPException(status_code=422, detail="홈의 각 항목은 따로 조회해 주세요.")
    try:
        with source_engine().connect() as conn:
            if collection_overview:
                conn.execution_options(isolation_level="REPEATABLE READ")
                return read_home_collection_overview(conn)

            if collection_date is not None:
                rows = conn.execute(HOME_COLLECTIONS, {"day": collection_date}).mappings()
                return {"report_date": collection_date.isoformat(), "collections": [dict(row) for row in rows]}

            if incidents_date is not None:
                rows = conn.execute(
                    HOME_INCIDENTS, {"day": incidents_date, "area": incident_area}
                ).mappings()
                outcome: dict[str, list[dict]] = {"open_incidents": [], "completed_incidents": []}
                for row in rows:
                    group = "open_incidents" if row["status"] in ("investigating", "mitigating") else "completed_incidents"
                    outcome[group].append(dict(row))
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
                    {"day": metrics_date},
                ).mappings().all()
                return {
                    "report_date": metrics_date.isoformat(),
                    "metrics": [dict(row) for row in rows if row["report_date"] == metrics_date],
                    "previous_metrics": [dict(row) for row in rows if row["report_date"] != metrics_date],
                }

            latest = conn.scalar(
                text(
                    "SELECT max(report_date) FROM wn_log_demo.daily_collection WHERE provider = 'synthetic'"
                )
            )
            if latest is None:
                return {
                    "report_date": None,
                    "collections": [],
                    "metrics": [],
                    "incidents": [],
                    "hourly": [],
                }
            collections = (
                conn.execute(
                    text("""
                SELECT category, status, service, last_received_at
                FROM wn_log_demo.daily_collection
                WHERE provider='synthetic' AND report_date=:day
                ORDER BY category
            """),
                    {"day": latest},
                )
                .mappings()
                .all()
            )
            metrics = (
                conn.execute(
                    text(f"""
                    SELECT {HOME_METRIC_COLUMNS}
                    {HOME_METRIC_SOURCE} AND c.report_date = :day
                    ORDER BY c.category, m.metric_name
                    """),
                    {"day": latest},
                )
                .mappings()
                .all()
            )
            incidents = (
                conn.execute(
                    text(
                        """
                SELECT i.incident_id, i.domain, i.title, i.severity, i.status, i.detected_at, i.resolved_at,
                       i.impact_summary, count(ie.event_id) AS event_count
                FROM wn_log_demo.incident i LEFT JOIN wn_log_demo.incident_event ie ON i.incident_id=ie.incident_id
                WHERE i.environment='demo' AND i.detected_at >= (:day::date::timestamp AT TIME ZONE 'Asia/Seoul')
                  AND i.detected_at < ((:day::date + 1)::timestamp AT TIME ZONE 'Asia/Seoul')
                GROUP BY i.incident_id ORDER BY i.detected_at DESC
            """.replace(":day::date", "CAST(:day AS date)")
                    ),
                    {"day": latest},
                )
                .mappings()
                .all()
            )
            hourly = (
                conn.execute(
                    text("""
                SELECT extract(hour FROM (e.timestamp AT TIME ZONE 'Asia/Seoul'))::integer AS hour,
                       e.category, count(*) AS count
                FROM wn_log_demo.event e
                WHERE e.environment='demo' AND e.timestamp >= (CAST(:day AS date)::timestamp AT TIME ZONE 'Asia/Seoul')
                  AND e.timestamp < ((CAST(:day AS date) + 1)::timestamp AT TIME ZONE 'Asia/Seoul')
                GROUP BY hour, e.category ORDER BY hour, e.category
            """),
                    {"day": latest},
                )
                .mappings()
                .all()
            )
        return {
            "report_date": latest.isoformat(),
            "collections": [dict(row) for row in collections],
            "metrics": [dict(row) for row in metrics],
            "incidents": [dict(row) for row in incidents],
            "hourly": [dict(row) for row in hourly],
        }
    except OperationalError as exc:
        raise HTTPException(
            status_code=503,
            detail="로컬 DB에 연결할 수 없습니다.",
            headers={"X-Watch-Error": "DB_UNAVAILABLE", "Cache-Control": "no-store"},
        ) from exc
    except (RuntimeError, SQLAlchemyError) as exc:
        raise HTTPException(
            status_code=503, detail="로컬 가상 데이터를 불러올 수 없습니다."
        ) from exc


def _accessible_reports(
    db: Session, principal: Principal | None, report_no: str | None = None,
    *, fixture_ids: tuple[UUID, ...] = (), preview_login: str | None = None,
    ai_fixture_ids: tuple[UUID, ...] = (), confirmed_fixture_ids: tuple[UUID, ...] = (),
):
    """Select report versions either by account access or by a local fixture allowlist."""
    try:
        local_service_db_url()
    except RuntimeError as exc:
        raise HTTPException(status_code=404, detail="찾을 수 없습니다.") from exc
    try:
        author_draft_ids = []
        if principal is not None:
            from app.features.watch_demo.access import author_drafts

            author_draft_ids = author_drafts(db, principal)
        rows = (
            db.execute(
                text("""
            WITH accessible AS (
                SELECT r.id AS report_id, r.report_no, r.kind, r.report_date,
                       v.id AS revision_id, v.revision_no, v.title, v.report_stage,
                       v.status, v.created_at, r.created_by AS report_author, v.created_by AS revision_author,
                       row_number() OVER (PARTITION BY r.id ORDER BY v.revision_no DESC) AS row_no
                FROM wn_report r JOIN wn_report_revision v ON v.report_id = r.id
                WHERE (
                    :fixture_only
                    AND r.created_by IS NULL
                    AND (
                        (v.revision_no=0 AND v.created_by IS NULL AND (
                            (r.id = ANY(CAST(:fixture_ids AS uuid[])) AND v.source_type = 'system')
                            OR (r.id = ANY(CAST(:ai_fixture_ids AS uuid[]))
                                AND v.source_type = 'ai' AND v.status = 'draft')
                        ))
                        OR (v.revision_no>0 AND v.source_type='human'
                            AND v.id = ANY(CAST(:confirmed_fixture_ids AS uuid[])))
                    )
                ) OR (NOT :fixture_only AND (
                   :is_admin OR r.created_by = :user_id OR v.created_by = :user_id
                   OR (r.id=ANY(CAST(:author_drafts AS uuid[])) AND v.revision_no=0 AND v.status='draft'
                       AND NOT EXISTS (SELECT 1 FROM wn_report_revision n WHERE n.report_id=r.id AND n.revision_no>0))
                   OR EXISTS (
                        SELECT 1 FROM wn_approval_request ar
                        LEFT JOIN wn_approval_step ast ON ast.request_id=ar.id
                        WHERE ar.revision_id=v.id AND (ar.requested_by=:user_id OR ast.approver_id=:user_id)
                   ) OR (
                        v.status='delivered' AND EXISTS (
                            SELECT 1 FROM wn_delivery_batch batch
                            JOIN wn_delivery_recipient rec ON rec.batch_id=batch.id
                            WHERE batch.revision_id=v.id AND rec.recipient_user_id=:user_id AND rec.status='sent'
                        )
                   )))
            ), viewer AS (
                SELECT COALESCE(CAST(:user_id AS integer), (
                    SELECT id FROM users WHERE login_id=:preview_login AND is_active
                )) AS task_user_id
            )
            SELECT a.revision_id, a.report_no, a.kind, a.report_date, a.revision_no, a.title,
                   a.report_stage, a.status, a.created_at,
                   pending.step_no AS pending_step,
                   CASE WHEN NOT EXISTS (
                       SELECT 1 FROM wn_report_revision newer
                       WHERE newer.report_id=a.report_id AND newer.revision_no>a.revision_no
                   ) THEN CASE
                       WHEN pending.approver_id=viewer.task_user_id THEN 'approve'
                       WHEN a.status='rejected'
                            AND COALESCE(a.revision_author,a.report_author,rejected.requested_by)=viewer.task_user_id
                           THEN 'revise'
                   END END AS my_task
            FROM accessible a CROSS JOIN viewer
            LEFT JOIN LATERAL (
                SELECT ast.step_no, ast.approver_id FROM wn_approval_request ar
                JOIN wn_approval_step ast ON ast.request_id=ar.id
                WHERE ar.revision_id=a.revision_id AND ar.status='pending' AND ast.decision='pending'
                ORDER BY ar.requested_at DESC, ast.step_no LIMIT 1
            ) pending ON a.status='approval_pending'
            LEFT JOIN LATERAL (
                SELECT ar.requested_by FROM wn_approval_request ar
                WHERE ar.revision_id=a.revision_id AND ar.status='rejected'
                ORDER BY ar.requested_at DESC, ar.id DESC LIMIT 1
            ) rejected ON a.status='rejected'
            WHERE a.row_no=1 AND (CAST(:report_no AS text) IS NULL OR a.report_no=:report_no)
            ORDER BY a.created_at DESC, a.report_no
            """),
                {
                    "user_id": principal.user_id if principal else None,
                    "is_admin": principal is not None and ADMIN_ROLE in principal.roles,
                    "fixture_only": principal is None,
                    "author_drafts": author_draft_ids,
                    "fixture_ids": list(fixture_ids),
                    "ai_fixture_ids": list(ai_fixture_ids),
                    "confirmed_fixture_ids": list(confirmed_fixture_ids),
                    "preview_login": preview_login if principal is None else None,
                    "report_no": report_no,
                },
            )
            .mappings()
            .all()
        )
        return [dict(row) for row in rows]
    except OperationalError as exc:
        raise HTTPException(
            status_code=503,
            detail="로컬 보고서 DB에 연결할 수 없습니다.",
            headers={"X-Watch-Error": "DB_UNAVAILABLE", "Cache-Control": "no-store"},
        ) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503, detail="보고서 상태를 불러올 수 없습니다."
        ) from exc


@router.get("/home3/reports")
def home3_reports(
    response: Response, daily_date: date | None = None,
    principal: Principal = Depends(require_login), db: Session = Depends(get_db),
):
    """Report metadata only. Local role-preview selections are never authorization."""
    response.headers["Cache-Control"] = "private, no-store"
    return read_report_list(db, principal, daily_date=daily_date)


def read_report_list(
    db: Session, principal: Principal | None, *,
    fixture_ids: tuple[UUID, ...] = (), preview_login: str | None = None, daily_date: date | None = None,
    confirmed_fixture_ids: tuple[UUID, ...] = (), ai_fixture_ids: tuple[UUID, ...] = (),
):
    rows = _accessible_reports(
        db, principal, fixture_ids=fixture_ids, preview_login=preview_login,
        confirmed_fixture_ids=confirmed_fixture_ids, ai_fixture_ids=ai_fixture_ids,
    )
    for row in rows:
        row.pop("revision_id", None)
    daily_missing = None
    if daily_date is not None:
        try:
            daily_missing = not db.scalar(text("""
                SELECT EXISTS (
                    SELECT 1 FROM wn_report r JOIN wn_report_revision v ON v.report_id = r.id
                    WHERE r.kind = 'daily' AND r.report_date = :day
                )
            """), {"day": daily_date})
        except SQLAlchemyError as exc:
            raise HTTPException(status_code=503, detail="일일 보고서 상태를 확인할 수 없습니다.") from exc
    return {"reports": rows, "daily_missing": daily_missing}


def _demo_details(evidence: list[dict], *, incident_id: str | None = None) -> None:
    """Only non-sensitive, allowlisted fields from the synthetic source are exposed."""
    local_rows = [row for row in evidence if row["source_system"] == "local_demo"]
    for row in evidence:
        row["source_status"] = "not_supported"
        row["detail"] = None
    if not local_rows:
        return
    try:
        with source_engine().connect() as source:
            for row in local_rows:
                kind = row["source_type"]
                value = row["source_id"]
                if kind == "incident":
                    statement = """SELECT incident_id,title,domain,status,severity,detected_at,resolved_at,impact_summary
                        FROM wn_log_demo.incident WHERE incident_id=:id AND environment='demo'"""
                elif kind in ("event", "security_event", "metric_aggregate"):
                    try:
                        value = UUID(value)
                    except ValueError:
                        row["source_status"] = "not_found"
                        continue
                    if kind == "event":
                        statement = """SELECT e.event_id,e.timestamp,e.category,e.event_name,e.level,
                                e.outcome,e.outcome_subject,e.summary,link.link_type
                            FROM wn_log_demo.event e
                            LEFT JOIN wn_log_demo.incident_event link
                                ON link.event_id=e.event_id AND link.incident_id=:incident_id
                            WHERE e.event_id=:id AND e.environment='demo'"""
                    elif kind == "security_event":
                        statement = """SELECT event_id,occurred_at AS timestamp,'security' AS category,event_name,level
                            FROM public.sec_event_log WHERE event_id=:id AND service_id='maemusae-api'"""
                    else:
                        statement = """SELECT m.id,m.metric_name,m.value,m.unit,m.status,m.numerator,m.denominator,m.method,c.report_date
                            FROM wn_log_demo.daily_metric m JOIN wn_log_demo.daily_collection c ON c.id=m.collection_id
                            WHERE m.id=:id AND c.provider='synthetic'"""
                else:
                    continue
                result = (
                    source.execute(text(statement), {"id": value, "incident_id": incident_id}).mappings().first()
                )
                row["source_status"] = "available" if result else "not_found"
                row["detail"] = dict(result) if result else None
    except (RuntimeError, SQLAlchemyError):
        for row in local_rows:
            row["source_status"] = "unavailable"
            row["detail"] = None


def _demo_incident_info(incident_id: str) -> dict | None:
    try:
        with source_engine().connect() as source:
            row = source.execute(text("""
                SELECT incident_id, domain, service AS target, status, severity, detected_at, resolved_at
                FROM wn_log_demo.incident WHERE incident_id=:incident_id AND environment='demo'
            """), {"incident_id": incident_id}).mappings().one_or_none()
    except (RuntimeError, SQLAlchemyError):
        return None
    return dict(row) if row else None


def approved_documents(db: Session, *, user_id: int | None = None, report_no: str | None = None):
    """Resolve the exact revision approved by a completed request."""
    try:
        local_service_db_url()
    except RuntimeError as exc:
        raise HTTPException(404, "찾을 수 없습니다.") from exc
    query = text("""
        SELECT DISTINCT ON (r.report_no)
            r.report_no, r.kind, r.report_date, v.id AS revision_id, v.revision_no, v.title,
            v.report_stage, v.status, v.created_at, a.id AS approval_request_id,
            finalized.decided_at AS approved_at,
            (a.requested_by=CAST(:user_id AS integer) OR EXISTS (
                SELECT 1 FROM wn_approval_step s
                WHERE s.request_id=a.id AND s.approver_id=CAST(:user_id AS integer)
                  AND s.decision='approved' AND s.decided_at IS NOT NULL
                  AND s.action IN ('next','final','final_and_send')
            )) AS can_read
        FROM wn_report r
        JOIN wn_report_revision v ON v.report_id=r.id AND v.status='approved'
        JOIN wn_approval_request a ON a.revision_id=v.id AND a.status='approved'
        JOIN LATERAL (
            SELECT s.decided_at FROM wn_approval_step s
            WHERE s.request_id=a.id AND s.decision='approved' AND s.decided_at IS NOT NULL
              AND s.action IN ('final','final_and_send')
            ORDER BY s.decided_at DESC LIMIT 1
        ) finalized ON true
        WHERE (CAST(:report_no AS text) IS NULL OR r.report_no=:report_no)
        ORDER BY r.report_no DESC, v.revision_no DESC, finalized.decided_at DESC, a.id
    """)
    try:
        return db.execute(query, {"user_id": user_id, "report_no": report_no}).mappings().all()
    except OperationalError as exc:
        raise HTTPException(
            503, "로컬 보고서 DB에 연결할 수 없습니다.",
            headers={"X-Watch-Error": "DB_UNAVAILABLE", "Cache-Control": "private, no-store"},
        ) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(503, "승인본을 조회하지 못했습니다.") from exc


def require_unapproved_preview(db: Session, report_no: str):
    if approved_documents(db, report_no=report_no):
        raise HTTPException(
            403, "승인본은 해당 보고서의 결재 참여 계정으로 로그인한 뒤 열람할 수 있습니다.",
            headers={"X-Watch-Error": "APPROVED_LOGIN_REQUIRED", "Cache-Control": "private, no-store"},
        )


@router.get("/reports/approved")
def approved_report_list(
    response: Response, principal: Principal = Depends(require_login), db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = "private, no-store"
    return {"reports": [
        {key: row[key] for key in ("report_no", "kind", "title", "revision_no", "approved_at")}
        for row in approved_documents(db, user_id=principal.user_id) if row["can_read"]
    ]}


def read_report_menu(
    db: Session, principal: Principal | None, *,
    fixture_ids: tuple[UUID, ...] = (), ai_fixture_ids: tuple[UUID, ...] = (),
    confirmed_fixture_ids: tuple[UUID, ...] = (),
):
    rows = _accessible_reports(
        db, principal, fixture_ids=fixture_ids, ai_fixture_ids=ai_fixture_ids,
        confirmed_fixture_ids=confirmed_fixture_ids,
    )
    # The detail route resolves an approved version before considering any other revision.
    approved = {
        row["report_no"]: row
        for row in approved_documents(db, user_id=principal.user_id if principal else None)
    }
    openable = [row for row in rows if row["report_no"] not in approved]
    openable.extend(dict(row) for row in approved.values() if row["can_read"])
    openable.sort(key=lambda row: (row["created_at"], row["report_no"]), reverse=True)
    fields = ("report_no", "kind", "report_date", "revision_no", "title", "status", "pending_step", "created_at")
    return {"reports": [{key: row.get(key) for key in fields} for row in openable]}


@router.get("/reports")
def report_menu(
    response: Response, principal: Principal = Depends(require_login), db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = "private, no-store"
    return read_report_menu(db, principal)


@router.get("/reports/{report_no}")
def report_detail(
    report_no: str,
    response: Response,
    principal: Principal = Depends(require_login),
    db: Session = Depends(get_db),
):
    """Read the user's accessible report version; never return masked originals."""
    from app.features.watch_demo.access import login_workflow

    result = read_report_detail(report_no, response, db, principal)
    if workflow := login_workflow(db, result["report"], principal):
        result["workflow"] = workflow
    return result


def read_report_detail(
    report_no: str, response: Response, db: Session, principal: Principal | None,
    *, fixture_ids: tuple[UUID, ...] = (), ai_fixture_ids: tuple[UUID, ...] = (),
    confirmed_fixture_ids: tuple[UUID, ...] = (),
):
    response.headers["Cache-Control"] = "private, no-store"
    if principal is None:
        require_unapproved_preview(db, report_no)
    else:
        approved = approved_documents(db, user_id=principal.user_id, report_no=report_no)
        if approved:
            row = dict(approved[0])
            permitted = row.pop("can_read")
            revision_id = row.pop("revision_id")
            audit = {
                "event_name": "report.approved_document_read", "category": "audit", "actor_user_id": principal.user_id,
                "resource_type": "report_revision", "resource_id": str(revision_id),
            }
            if not permitted:
                record_event(db, **audit, outcome="failure", level="WARN", error_code="REPORT_PARTICIPANT_REQUIRED")
                raise HTTPException(
                    403, "해당 승인본을 열람할 권한이 없습니다.",
                    headers={"Cache-Control": "private, no-store"},
                )
            content, evidence = read_revision_content(db, revision_id, include_all_sources=True)
            record_event(db, **audit)
            return {"report": {**row, **content, "pending_step": None}, "evidence": evidence}
    rows = _accessible_reports(
        db, principal, report_no, fixture_ids=fixture_ids, ai_fixture_ids=ai_fixture_ids,
        confirmed_fixture_ids=confirmed_fixture_ids,
    )
    if not rows:
        raise HTTPException(status_code=404, detail="보고서를 찾을 수 없습니다.")
    row = rows[0]
    row.pop("my_task")
    rev_id = row.pop("revision_id")
    content, evidence = read_revision_content(db, rev_id, include_all_sources=principal is not None)
    if row["status"] == "rejected":
        content["rejection_reason"] = read_rejection_reason(db, rev_id)
    return {"report": {**row, **content}, "evidence": evidence}


def read_rejection_reason(db: Session, revision_id: UUID) -> str | None:
    try:
        return db.scalar(
            text("""
                SELECT COALESCE(NULLIF(btrim(s.reason_text), ''), NULLIF(btrim(s.reason_code), ''))
                FROM wn_approval_request a
                JOIN wn_approval_step s ON s.request_id = a.id
                WHERE a.revision_id = :revision_id AND a.status = 'rejected' AND s.decision = 'rejected'
                ORDER BY s.decided_at DESC NULLS LAST, a.requested_at DESC, s.id DESC
                LIMIT 1
            """),
            {"revision_id": revision_id},
        )
    except SQLAlchemyError as exc:
        raise HTTPException(503, "반려 사유를 불러올 수 없습니다.") from exc


def read_revision_content(db: Session, revision_id: UUID, *, include_all_sources: bool):
    """Read document content after the caller has checked access to this exact version."""
    try:
        content = dict(
            db.execute(
                text("""SELECT v.body_markdown,v.appendix_markdown,v.source_type,v.report_stage,r.incident_id
                    FROM wn_report_revision v JOIN wn_report r ON r.id=v.report_id WHERE v.id=:id"""),
                {"id": revision_id},
            )
            .mappings()
            .one()
        )
        evidence = [
            dict(item)
            for item in db.execute(
                text("""SELECT ref_label,source_system,source_type,source_id,source_revision,
                           masked_excerpt,observed_at,retrieved_at
                    FROM wn_report_evidence WHERE revision_id=:id
                    AND (:include_all_sources OR source_system='local_demo')
                    ORDER BY CASE WHEN ref_label ~ '^근거-[0-9]{1,9}$'
                        THEN substring(ref_label FROM '[0-9]+$')::integer END NULLS LAST, ref_label"""),
                {"id": revision_id, "include_all_sources": include_all_sources},
            )
            .mappings()
            .all()
        ]
        if (content["source_type"] == "human"
                and db.scalar(text("SELECT to_regclass('wn_report_demo.revision_edit')"))):
            # Compare only human edits to their parent. A saved analysis candidate
            # can also contain new events, which were not added by the reviewer.
            added_events = set(db.execute(text("""
                SELECT e.source_type,e.source_id FROM wn_report_revision target
                JOIN wn_report_revision v ON v.report_id=target.report_id AND v.revision_no<=target.revision_no
                JOIN wn_report_demo.revision_edit edit ON edit.revision_id=v.id
                JOIN wn_report_evidence e ON e.revision_id=v.id
                WHERE target.id=:id AND e.source_system='local_demo' AND e.source_type IN ('event','security_event')
                  AND NOT EXISTS (
                      SELECT 1 FROM wn_report_evidence base WHERE base.revision_id=edit.base_revision_id
                          AND base.source_system=e.source_system AND base.source_type=e.source_type
                          AND base.source_id=e.source_id
                  )
            """), {"id": revision_id}))
            for item in evidence:
                if (item["source_system"] == "local_demo"
                        and (item["source_type"], item["source_id"]) in added_events):
                    item["added_by_author"] = True
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503, detail="보고서를 불러올 수 없습니다."
        ) from exc
    incident_id = content.pop("incident_id")
    if content.pop("report_stage") == "final" and incident_id:
        content["incident_info"] = _demo_incident_info(incident_id)
    _demo_details(evidence, incident_id=incident_id)
    return content, evidence

"""Role-filtered OPS API projections, including audit on every cache hit."""

from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import AwareDatetime
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.audit.service import record_event
from app.core.database import get_db
from app.core.exceptions import AppError
from app.core.principal import ADMIN_ROLE, Principal, require_login
from app.features.ops.client import OpsClient, get_client, invalid_response
from app.features.ops.daily import stored_metrics
from app.features.ops.models import IncidentId, TraceId
from app.features.watch_demo.log_roles import SECURITY_LOG_ROLE, authorized_log_area

router = APIRouter(prefix="/watch/ops", tags=["watch-ops"], dependencies=[Depends(require_login)])
Login = Annotated[Principal, Depends(require_login)]
Database = Annotated[Session, Depends(get_db)]
Client = Annotated[OpsClient, Depends(get_client)]
Cursor = Annotated[str | None, Query(min_length=1, max_length=2048)]


def audited(response, db, user, kind, key, data):
    response.headers["Cache-Control"] = "private, no-store"
    try:
        record_event(db, event_name=f"ops.{kind}_read", category="audit",
                     actor_user_id=user.user_id, resource_type=kind, resource_id=key)
    except SQLAlchemyError:
        db.rollback()
        raise AppError("OPS_AUDIT", "조회 기록을 저장할 수 없습니다.", status_code=503) from None
    return data


def check_range(start, end, days):
    if not timedelta(0) < end - start <= timedelta(days=days):
        raise AppError("OPS_WINDOW", f"조회 기간은 {days}일 이내로 지정해 주세요.", status_code=422)


@router.get("/metrics")
def metrics(response: Response, user: Login, client: Client, hours: Literal["1", "24"] = "1"):
    authorized_log_area(user, "all")
    end = datetime.now(UTC).replace(second=0, microsecond=0)
    start = end - timedelta(hours=int(hours))
    response.headers["Cache-Control"] = "private, no-store"
    return client.metrics(start, end, 60 if hours == "1" else 300).display()


@router.get("/logs")
def logs(response: Response, user: Login, db: Database, client: Client, start: AwareDatetime, end: AwareDatetime,
         cursor: Cursor = None, severity: Literal["DEBUG", "INFO", "WARN", "ERROR", "CRITICAL"] | None = None):
    authorized_log_area(user, "infrastructure")
    check_range(start, end, 1)
    data = client.logs(start, end, cursor, severity)
    return audited(response, db, user, "logs", f"{start}/{end}/{severity}/{cursor}", data)


@router.get("/events")
def events(response: Response, user: Login, db: Database, client: Client, start: AwareDatetime, end: AwareDatetime,
           area: Literal["infrastructure", "security"], cursor: Cursor = None,
           event_name: Literal["auth.login_failed"] | None = None):
    authorized_log_area(user, area)
    check_range(start, end, 31)
    if event_name and area != "security":
        raise AppError("OPS_FILTER", "로그인 탐지는 보안 영역에서 조회하세요.", status_code=422)
    page = client.events(start, end, category=area, event_name=event_name, cursor=cursor)
    if any(row.event.category != area or (event_name and row.event.event_name != event_name)
           for row in page.events):
        raise invalid_response()
    prefix = "SEC-" if area == "security" else "INF-"
    rows = [row.model_copy(update={"incident_ids": [n for n in row.incident_ids if n.startswith(prefix)]})
            for row in page.events]
    return audited(response, db, user, "events", f"{start}/{end}/{area}/{event_name}/{cursor}",
                   page.model_copy(update={"events": rows}))


@router.get("/traces/{trace_id}")
def trace(trace_id: TraceId, response: Response, user: Login, db: Database, client: Client):
    authorized_log_area(user, "infrastructure")
    return audited(response, db, user, "trace", trace_id, client.trace(trace_id))


@router.get("/incidents")
def incidents(day: date, response: Response, user: Login, db: Database, client: Client):
    authorized_log_area(user, "infrastructure")
    items = client.incidents(day).incidents
    return audited(response, db, user, "incidents", day.isoformat(),
                   [i for i in items if not i.display_id or i.display_id.startswith("INF-")])


@router.get("/incidents/{identifier}")
def incident(identifier: IncidentId, response: Response, user: Login, db: Database, client: Client):
    authorized_log_area(user, "infrastructure")
    return audited(response, db, user, "incident", identifier, client.incident(identifier))


@router.get("/daily/{day}/metrics")
def daily_metrics(day: date, response: Response, user: Login, db: Database):
    authorized_log_area(user, "all")
    response.headers["Cache-Control"] = "private, no-store"
    saved = stored_metrics(db, day)
    return saved.display() if saved else None


@router.get("/daily/{day}")
def daily(day: date, response: Response, user: Login, db: Database, client: Client):
    area = authorized_log_area(user, "all")
    report, traces = client.daily(day)
    result = {}
    if area != "security":
        result["incidents"] = [i for i in report.incidents if not i.display_id or i.display_id.startswith("INF-")]
        result["traces"] = traces
    if ADMIN_ROLE in user.roles or SECURITY_LOG_ROLE in user.roles:
        result["security"] = report.security
    return audited(response, db, user, "daily", day.isoformat(), result)

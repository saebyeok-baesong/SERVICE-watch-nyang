"""Authenticated dashboard and log reads from the service database."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.principal import Principal, require_login
from app.features.watch_demo import home
from app.features.watch_demo.log_events import log_dataset
from app.features.watch_demo.log_roles import authorized_log_area

router = APIRouter(prefix="/watch", dependencies=[Depends(require_login)])

Login = Annotated[Principal, Depends(require_login)]
Database = Annotated[Session, Depends(get_db)]


@router.get("/dashboard", tags=["watch-dashboard"])
def dashboard(
    response: Response,
    principal: Login,
    db: Database,
    metrics_date: date | None = None,
    incidents_date: date | None = None,
    collection_date: date | None = None,
    collection_overview: bool = False,
):
    """Request exactly one section. Never return the unfiltered preview dataset."""
    response.headers["Cache-Control"] = "private, no-store"
    sections = sum(day is not None for day in (metrics_date, incidents_date, collection_date)) + collection_overview
    if sections > 1:
        raise HTTPException(422, "종합 현황은 항목별로 조회해 주세요.")
    area = authorized_log_area(principal, "all") if incidents_date is not None else "all"
    with home.log_read_errors():
        return home.read_dashboard_section(
            db, dataset=log_dataset(), metrics_date=metrics_date, incidents_date=incidents_date,
            incident_area=area, collection_date=collection_date, collection_overview=collection_overview or sections == 0,
        )


@router.get("/logs", tags=["watch-logs"])
def logs(
    response: Response, filters: Annotated[home.LocalLogFilters, Query()], principal: Login, db: Database,
) -> home.LocalLogPage:
    area = authorized_log_area(principal, filters.area)
    response.headers["Cache-Control"] = "private, no-store"
    with home.log_read_errors():
        return home.read_log_page(db, response, filters, area=area, dataset=log_dataset())


@router.get("/dashboard/reports", tags=["watch-dashboard"])
def dashboard_reports(response: Response, principal: Login, db: Database, daily_date: date | None = None):
    response.headers["Cache-Control"] = "private, no-store"
    with home.log_read_errors():
        return home.read_report_list(db, principal, daily_date=daily_date)

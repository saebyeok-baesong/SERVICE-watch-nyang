"""Serve the local fixture screens without an account, from this computer only."""

from collections.abc import Iterator
from datetime import date
from typing import Annotated, Literal

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.features.watch_demo.home import (
    LocalLogFilters,
    LocalLogPage,
    SecurityLogFilters,
    SecurityLogPage,
    home3,
    local_service_db_url,
    read_local_logs,
    read_report_detail,
    read_report_list,
    read_security_logs,
    require_unapproved_preview,
)
from local_demo.ai_report import daily_report_id
from local_demo.manage import demo_id
from local_demo.report_analysis import (
    AnalysisRequest,
    CandidateSave,
    analysis_state,
    original_revision,
    run_analysis,
    save_candidate,
    version_history,
)
from local_demo.report_approval import ApprovalAction, approval_state, process_approval
from local_demo.seed_infra_urgent_preview import REPORT_ID as INFRA_URGENT_REPORT_ID
from local_demo.seed_infra_urgent_preview import REPORT_NO as INFRA_URGENT_REPORT_NO
from local_demo.seed_report_document_preview import PREVIEW_REPORT_IDS
from local_demo.seed_report_tasks import TASK_PREVIEW_ACCOUNTS, TASK_REPORT_IDS

PREFIX = "/api/watch-demo"
ANALYSIS_ORIGINS = {
    f"http://{host}:{port}" for host in ("localhost", "127.0.0.1") for port in (3000, 3001)
}
LOG_FIXTURE_SERVICES = (
    "watchnyang-replay", "watchnyang-rule-engine", "watchnyang-action-router",
    "watchnyang-notifier", "watchnyang-ai-analyzer",
)
REPORT_FIXTURE_IDS = tuple(
    demo_id(f"report:{number}")
    for number in ("RPT-D-20261217", "RPT-I-INC-20261217-001", "RPT-I-SEC-20261217-001")
) + TASK_REPORT_IDS + (INFRA_URGENT_REPORT_ID,)


def create_preview_app() -> FastAPI:
    report_db = create_engine(
        local_service_db_url(),
        pool_pre_ping=True,
        connect_args={"connect_timeout": 3, "options": "-c default_transaction_read_only=on"},
    )
    analysis_db = create_engine(local_service_db_url(), pool_pre_ping=True, connect_args={"connect_timeout": 3})
    preview = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    preview.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    @preview.middleware("http")
    async def local_read(request: Request, call_next):
        if request.client is None or request.client.host not in {"127.0.0.1", "::1"}:
            return JSONResponse({"detail": "이 컴퓨터의 로컬 미리보기 전용입니다."}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    def read_db() -> Iterator[Session]:
        with Session(report_db) as db:
            yield db

    def require_local_action(request: Request):
        if request.headers.get("origin") not in ANALYSIS_ORIGINS:
            raise HTTPException(403, "이 컴퓨터의 와치냥 화면에서만 로컬 샘플을 변경할 수 있습니다.")

    def report_fixtures(db: Session):
        rows = db.execute(text("SELECT id, report_no FROM wn_report WHERE kind='daily' AND created_by IS NULL"))
        daily = tuple(row.id for row in rows if row.id == daily_report_id(row.report_no))
        confirmed = ()
        if daily and db.scalar(text("SELECT to_regclass('wn_report_demo.revision_edit')")):
            confirmed = tuple(db.scalars(text("""
                SELECT v.id FROM wn_report_demo.revision_edit e
                JOIN wn_report_revision v ON v.id=e.revision_id
                JOIN wn_report_revision base ON base.id=e.base_revision_id AND base.report_id=v.report_id
                WHERE v.report_id=ANY(CAST(:daily AS uuid[])) AND v.revision_no=1 AND base.revision_no=0
            """), {"daily": list(daily)}))
        ai = ()
        if db.scalar(text("SELECT to_regclass('wn_report_demo.ai_report_attempt')")):
            ai = tuple(db.scalars(text("""
                SELECT DISTINCT v.report_id
                FROM wn_report_demo.ai_report_attempt t JOIN wn_report_revision v ON v.id=t.revision_id
                JOIN wn_report r ON r.id=v.report_id AND r.report_no=t.report_no
                WHERE t.status='succeeded' AND v.revision_no=0 AND v.source_type='ai'
            """)))
        return {"fixture_ids": REPORT_FIXTURE_IDS + daily, "confirmed_fixture_ids": confirmed, "ai_fixture_ids": ai}

    @preview.get(f"{PREFIX}/home3")
    def local_home(
        metrics_date: date | None = None, incidents_date: date | None = None,
        collection_date: date | None = None, collection_overview: bool = False,
    ):
        return home3(
            metrics_date, incidents_date=incidents_date,
            collection_date=collection_date, collection_overview=collection_overview,
        )

    @preview.get(f"{PREFIX}/security-logs")
    def logs(response: Response, filters: Annotated[SecurityLogFilters, Query()]) -> SecurityLogPage:
        return read_security_logs(response, filters, service_ids=LOG_FIXTURE_SERVICES)

    @preview.get(f"{PREFIX}/logs")
    def local_logs(response: Response, filters: Annotated[LocalLogFilters, Query()]) -> LocalLogPage:
        return read_local_logs(response, filters, area=filters.area, service_ids=LOG_FIXTURE_SERVICES)

    @preview.get(f"{PREFIX}/home3/reports")
    def reports(
        preview_role: Literal["admin", "security", "infra", "service"] | None = None,
        daily_date: date | None = None,
        db: Session = Depends(read_db),
    ):
        return read_report_list(
            db, None, preview_login=TASK_PREVIEW_ACCOUNTS.get(preview_role), daily_date=daily_date,
            **report_fixtures(db),
        )

    @preview.get(f"{PREFIX}/reports/{{report_no}}")
    def detail(report_no: str, response: Response, db: Session = Depends(read_db)):
        fixtures = report_fixtures(db)
        fixtures["ai_fixture_ids"] += tuple(PREVIEW_REPORT_IDS.values())
        result = read_report_detail(report_no, response, db, None, **fixtures)
        result["analysis_preview"] = report_no == INFRA_URGENT_REPORT_NO
        result["approval_preview"] = result["analysis_preview"] or daily_report_id(report_no) in fixtures["fixture_ids"]
        return result

    @preview.get(f"{PREFIX}/reports/{{report_no}}/analysis")
    def read_analysis(report_no: str, db: Session = Depends(read_db)):
        try:
            require_unapproved_preview(db, report_no)
            return analysis_state(db, original_revision(db, report_no)["id"])
        except SQLAlchemyError as exc:
            raise HTTPException(503, "로컬 분석 기록을 조회하지 못했습니다.") from exc

    @preview.post(f"{PREFIX}/reports/{{report_no}}/analysis")
    def start_analysis(report_no: str, action: AnalysisRequest, request: Request):
        require_local_action(request)
        try:
            with Session(analysis_db) as db, db.begin():
                original_revision(db, report_no, lock=True)
                require_unapproved_preview(db, report_no)
                revision = run_analysis(db, report_no, action)
                return analysis_state(db, revision)
        except SQLAlchemyError as exc:
            raise HTTPException(503, "로컬 분석 기록을 저장하지 못했습니다.") from exc

    @preview.get(f"{PREFIX}/reports/{{report_no}}/versions")
    def read_versions(report_no: str, db: Session = Depends(read_db)):
        try:
            require_unapproved_preview(db, report_no)
            return version_history(db, report_no)
        except SQLAlchemyError as exc:
            raise HTTPException(503, "로컬 버전 이력을 조회하지 못했습니다.") from exc

    @preview.post(f"{PREFIX}/reports/{{report_no}}/versions")
    def create_version(report_no: str, candidate: CandidateSave, request: Request):
        require_local_action(request)
        try:
            with Session(analysis_db) as db, db.begin():
                original_revision(db, report_no, lock=True, include_daily=True)
                require_unapproved_preview(db, report_no)
                return {"revision_no": save_candidate(db, report_no, candidate.attempt_id)}
        except SQLAlchemyError as exc:
            raise HTTPException(503, "새 버전을 저장하지 못했습니다.") from exc

    @preview.get(f"{PREFIX}/reports/{{report_no}}/approval")
    def read_approval(report_no: str, db: Session = Depends(read_db)):
        try:
            require_unapproved_preview(db, report_no)
            return approval_state(db, report_no)
        except SQLAlchemyError as exc:
            raise HTTPException(503, "로컬 결재 이력을 조회하지 못했습니다.") from exc

    @preview.post(f"{PREFIX}/reports/{{report_no}}/approval")
    def change_approval(report_no: str, action: ApprovalAction, request: Request):
        require_local_action(request)
        try:
            with Session(analysis_db) as db, db.begin():
                original_revision(db, report_no, lock=True, include_daily=True)
                require_unapproved_preview(db, report_no)
                result = process_approval(db, report_no, action)
                latest = result["latest_revision"]
                if latest and latest["status"] == "approved":
                    latest.pop("body_markdown", None)
                    result["requests"] = []
                return result
        except SQLAlchemyError as exc:
            raise HTTPException(503, "로컬 결재 상태를 저장하지 못했습니다.") from exc

    return preview


if __name__ == "__main__":
    uvicorn.run(create_preview_app(), host="127.0.0.1", port=8002, proxy_headers=False)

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

from app.features.watch_demo.analysis import (
    AnalysisRequest,
    CandidateSave,
    analysis_state,
    run_analysis,
    save_candidate,
)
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
    read_report_menu,
    read_security_logs,
    require_unapproved_preview,
)
from app.features.watch_demo.versions import (
    has_analysis_input,
    original_revision,
    version_history,
)
from app.features.watch_demo.workflow import (
    ACTORS,
    ApprovalAction,
    Decide,
    actor_ids,
    approval_state,
    process_approval,
    working_evidence_options,
)
from local_demo.ai_report import daily_report_id
from local_demo.manage import demo_id
from local_demo.seed_infra_urgent_preview import REPORT_ID as INFRA_URGENT_REPORT_ID
from local_demo.seed_report_document_preview import PREVIEW_REPORT_IDS
from local_demo.seed_report_tasks import TASK_PREVIEW_ACCOUNTS, TASK_REPORT_IDS
from local_demo.seed_urgent_report_comparison import (
    COMPARISON_REPORT_IDS,
    RESUBMISSION_SAMPLE,
    REVIEW_SAMPLES,
    review_report_id,
)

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

    def generated_incident_fixtures(db):
        # Only synthetic drafts created by the local generator, never account-owned reports.
        if not db.scalar(text("SELECT to_regclass('wn_report_demo.ai_report_attempt')")):
            return ()
        rows = db.execute(text("""
            SELECT DISTINCT r.id, r.report_no
            FROM wn_report_demo.ai_report_attempt t
            JOIN wn_report_demo.ai_report_input i ON i.report_no=t.report_no
            JOIN wn_report_revision v ON v.id=t.revision_id
            JOIN wn_report r ON r.id=v.report_id AND r.report_no=t.report_no AND r.incident_id=i.incident_id
            WHERE t.status='succeeded' AND i.kind='incident' AND r.kind=i.kind
              AND v.revision_no=0 AND v.source_type='ai' AND v.status='draft' AND v.report_stage='final'
              AND v.created_by IS NULL AND r.created_by IS NULL
              AND NOT EXISTS (
                  SELECT 1 FROM wn_report_revision edit WHERE edit.report_id=r.id AND edit.revision_no>0
                    AND NOT EXISTS (SELECT 1 FROM users u WHERE u.id=edit.created_by AND u.login_id=:author)
              )
        """), {"author": ACTORS["author"][0]})
        return tuple(row.id for row in rows if row.id == demo_id(f"ai-report:{row.report_no}"))

    def preview_original(db, report_no, *, lock=False):
        # Only fixtures may be accessed with a role switch and no login.
        original = original_revision(db, report_no, lock=lock)
        ids = {INFRA_URGENT_REPORT_ID, *(review_report_id(n) for n in REVIEW_SAMPLES)}
        if original["kind"] == "daily":
            ids.add(daily_report_id(report_no))
        elif original["report_id"] not in ids:
            ids.update(generated_incident_fixtures(db))
        if (original["report_id"] not in ids or original["report_owner"] is not None
                or original["draft_owner"] is not None):
            raise HTTPException(404, "역할 미리보기용 보고서를 찾을 수 없습니다.")
        return original

    def approval_preview_state(result):
        latest = result["latest_revision"]
        if latest and latest["status"] == "approved":
            latest.pop("body_markdown", None)
            latest.pop("appendix_markdown", None)
        return result

    def report_fixtures(db: Session, *, include_document_previews: bool = False):
        rows = db.execute(text("SELECT id, report_no FROM wn_report WHERE kind='daily' AND created_by IS NULL"))
        daily = tuple(row.id for row in rows if row.id == daily_report_id(row.report_no))
        reviewable = daily + (INFRA_URGENT_REPORT_ID,) + tuple(review_report_id(number) for number in REVIEW_SAMPLES)
        reviewable += generated_incident_fixtures(db)
        confirmed = ()
        if db.scalar(text("SELECT to_regclass('wn_report_demo.revision_edit')")):
            confirmed = tuple(db.scalars(text("""
                SELECT v.id FROM wn_report_demo.revision_edit e
                JOIN wn_report_revision v ON v.id=e.revision_id
                JOIN wn_report_revision base ON base.id=e.base_revision_id AND base.report_id=v.report_id
                WHERE v.report_id=ANY(CAST(:reviewable AS uuid[])) AND v.revision_no=base.revision_no+1
            """), {"reviewable": list(reviewable)}))
        if db.scalar(text("SELECT to_regclass('wn_report_demo.saved_candidate')")):
            confirmed += tuple(db.scalars(text("""
                SELECT v.id FROM wn_report_demo.saved_candidate c
                JOIN wn_report_revision v ON v.id=c.revision_id
                WHERE v.report_id=ANY(CAST(:reviewable AS uuid[]))
            """), {"reviewable": list(reviewable)}))
        ai = ()
        if db.scalar(text("SELECT to_regclass('wn_report_demo.ai_report_attempt')")):
            ai = tuple(db.scalars(text("""
                SELECT DISTINCT v.report_id
                FROM wn_report_demo.ai_report_attempt t JOIN wn_report_revision v ON v.id=t.revision_id
                JOIN wn_report r ON r.id=v.report_id AND r.report_no=t.report_no
                WHERE t.status='succeeded' AND v.revision_no=0 AND v.source_type='ai'
            """)))
        fixtures = REPORT_FIXTURE_IDS + daily + (review_report_id(RESUBMISSION_SAMPLE.report_no),)
        if include_document_previews:
            fixtures += tuple(COMPARISON_REPORT_IDS.values())
            ai += tuple(PREVIEW_REPORT_IDS.values())
        return {"fixture_ids": fixtures, "confirmed_fixture_ids": confirmed, "ai_fixture_ids": ai}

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

    @preview.get(f"{PREFIX}/reports")
    def report_menu(db: Session = Depends(read_db)):
        return read_report_menu(db, None, **report_fixtures(db, include_document_previews=True))

    @preview.get(f"{PREFIX}/reports/{{report_no}}")
    def detail(report_no: str, response: Response, db: Session = Depends(read_db)):
        fixtures = report_fixtures(db, include_document_previews=True)
        sample = REVIEW_SAMPLES.get(report_no)
        try:
            original = preview_original(db, report_no)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            original = None
        try:
            result = read_report_detail(report_no, response, db, None, **fixtures)
        except HTTPException as exc:
            if original and exc.headers and exc.headers.get("X-Watch-Error") == "APPROVED_LOGIN_REQUIRED":
                exc.headers = {**exc.headers, "X-Watch-Approval-Preview": "status"}
            raise
        incident_info = result["report"].get("incident_info")
        if sample and incident_info and incident_info["incident_id"] == sample.incident:
            incident_info["target"] = sample.target
        result["analysis_preview"] = bool(original and has_analysis_input(db, original["id"]))
        result["initial_review_preview"] = original is not None
        result["approval_preview"] = original is not None
        return result

    @preview.get(f"{PREFIX}/reports/{{report_no}}/analysis")
    def read_analysis(report_no: str, db: Session = Depends(read_db)):
        try:
            require_unapproved_preview(db, report_no)
            return analysis_state(db, preview_original(db, report_no)["id"])
        except SQLAlchemyError as exc:
            raise HTTPException(503, "로컬 분석 기록을 조회하지 못했습니다.") from exc

    @preview.post(f"{PREFIX}/reports/{{report_no}}/analysis")
    def start_analysis(report_no: str, action: AnalysisRequest, request: Request):
        require_local_action(request)
        try:
            with Session(analysis_db) as db, db.begin():
                preview_original(db, report_no, lock=True)
                require_unapproved_preview(db, report_no)
                revision = run_analysis(db, report_no, action)
                return analysis_state(db, revision)
        except SQLAlchemyError as exc:
            raise HTTPException(503, "로컬 분석 기록을 저장하지 못했습니다.") from exc

    @preview.get(f"{PREFIX}/reports/{{report_no}}/versions")
    def read_versions(report_no: str, db: Session = Depends(read_db)):
        try:
            require_unapproved_preview(db, report_no)
            preview_original(db, report_no)
            return version_history(db, report_no, include_all_sources=False)
        except SQLAlchemyError as exc:
            raise HTTPException(503, "로컬 버전 이력을 조회하지 못했습니다.") from exc

    @preview.post(f"{PREFIX}/reports/{{report_no}}/versions")
    def create_version(report_no: str, candidate: CandidateSave, request: Request):
        require_local_action(request)
        try:
            with Session(analysis_db) as db, db.begin():
                preview_original(db, report_no, lock=True)
                require_unapproved_preview(db, report_no)
                return {"revision_no": save_candidate(db, report_no, candidate.attempt_id, author_id=actor_ids(db)["author"])}
        except SQLAlchemyError as exc:
            raise HTTPException(503, "새 버전을 저장하지 못했습니다.") from exc

    @preview.get(f"{PREFIX}/reports/{{report_no}}/evidence-options")
    def read_evidence_options(report_no: str, revision_no: Annotated[int, Query(ge=1, le=999)],
                              db: Session = Depends(read_db)):
        try:
            preview_original(db, report_no)
            return working_evidence_options(db, report_no, revision_no)
        except SQLAlchemyError as exc:
            raise HTTPException(503, "근거로 선택할 로그를 불러오지 못했습니다.") from exc

    @preview.get(f"{PREFIX}/reports/{{report_no}}/approval")
    def read_approval(report_no: str, db: Session = Depends(read_db)):
        try:
            preview_original(db, report_no)
            return approval_preview_state(approval_state(db, report_no))
        except SQLAlchemyError as exc:
            raise HTTPException(503, "로컬 결재 이력을 조회하지 못했습니다.") from exc

    @preview.post(f"{PREFIX}/reports/{{report_no}}/approval")
    def change_approval(report_no: str, action: ApprovalAction, request: Request):
        require_local_action(request)
        try:
            with Session(analysis_db) as db, db.begin():
                preview_original(db, report_no, lock=True)
                if not isinstance(action, Decide):
                    require_unapproved_preview(db, report_no)
                return approval_preview_state(process_approval(db, report_no, action))
        except SQLAlchemyError as exc:
            raise HTTPException(503, "로컬 결재 상태를 저장하지 못했습니다.") from exc

    return preview


if __name__ == "__main__":
    uvicorn.run(create_preview_app(), host="127.0.0.1", port=8002, proxy_headers=False)

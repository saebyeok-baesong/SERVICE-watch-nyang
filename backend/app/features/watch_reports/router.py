"""Authenticated dashboard, logs and report management from the service database."""

from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal, Never

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.audit.service import record_event
from app.core.database import get_db
from app.core.principal import ADMIN_ROLE, Principal, require_login
from app.features.ops.client import OpsClient, get_client, invalid_response
from app.features.ops.daily import daily_metrics, stored_metrics
from app.features.ops.models import Count
from app.features.watch_demo import home
from app.features.watch_demo.log_events import log_dataset
from app.features.watch_demo.log_roles import SECURITY_LOG_ROLE, authorized_log_area
from app.features.watch_reports import approval, audit_history, editing, versions
from app.features.watch_reports.pdf import render_approved_pdf
from app.features.watch_reports.report_evidence import enrich as enrich_evidence
from app.features.watch_reports.sanitization import safe_text
from app.features.watch_reports.snapshot import approval_citations, approval_digest

router = APIRouter(prefix="/watch", dependencies=[Depends(require_login)])
router.include_router(audit_history.router)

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


@router.get("/dashboard/overview", tags=["watch-dashboard"])
def dashboard_overview(response: Response, db: Database):
    """The operational day advances at KST midnight, independently of the 08:30 collection."""
    response.headers["Cache-Control"] = "private, no-store"
    now = datetime.now(home.KST)
    if log_dataset() != "production":
        return {"target_date": now.date() - timedelta(days=1), "status": "unconfigured", "collections": []}
    with home.log_read_errors():
        overview = home.read_home_collection_overview(db, now=now, dataset="production")
    return {key: overview[key] for key in ("target_date", "status", "collections")}


class DashboardIncidents(BaseModel):
    report_date: date
    infra_open: Count | None = None
    infra_resolved: Count | None = None
    at_limit: bool | None = None
    security_new: Count | None = None


@router.get("/dashboard/ops-incidents", tags=["watch-dashboard"], response_model_exclude_unset=True)
def dashboard_ops_incidents(
    day: date, response: Response, principal: Login, client: Annotated[OpsClient, Depends(get_client)],
) -> DashboardIncidents:
    """Only expose counts. OPS groups by alert start day, and its status is the analysis state."""
    response.headers["Cache-Control"] = "private, no-store"
    area = authorized_log_area(principal, "all")
    if day != datetime.now(home.KST).date() - timedelta(days=1):
        raise HTTPException(422, "한국 시간 기준 어제만 조회할 수 있습니다.")
    summary = client.daily_summary(day)
    result = {"report_date": day}
    if area != "security":
        infra = [row for row in summary.incidents if not row.display_id or row.display_id.startswith("INF-")]
        if any(row.alert_started_at and row.alert_started_at.astimezone(home.KST).date() != day for row in infra):
            raise invalid_response()
        resolved = sum(row.alert_resolved_at is not None for row in infra)
        result.update(infra_open=len(infra) - resolved, infra_resolved=resolved, at_limit=len(summary.incidents) >= 200)
    if area != "infrastructure":
        result["security_new"] = summary.security.new_count if summary.security else None
    return DashboardIncidents.model_validate(result)


class DashboardMetrics(BaseModel):
    report_date: date
    source: Literal["ops_daily", "ops_api"]
    request_count: Count | None
    http_5xx_count: Count | None
    http_5xx_rate: float | None  # Percentage, as in the daily report.
    login_failure_count: Count | None = None


@router.get("/dashboard/ops-metrics", tags=["watch-dashboard"], response_model_exclude_unset=True)
def dashboard_ops_metrics(
    day: date, response: Response, principal: Login, db: Database, client: Annotated[OpsClient, Depends(get_client)],
) -> DashboardMetrics:
    """Expose only the dashboard totals for yesterday or its comparison day."""
    response.headers["Cache-Control"] = "private, no-store"
    if (datetime.now(home.KST).date() - day).days not in (1, 2):
        raise HTTPException(422, "한국 시간 기준 어제와 그 전날만 조회할 수 있습니다.")

    with home.log_read_errors():
        saved = stored_metrics(db, day) if log_dataset() == "production" else None
        # End this read-only transaction before waiting for OPS or another caller's cache fill.
        if saved is None:
            db.rollback()
    metrics = daily_metrics(day, client, saved=saved)
    total = metrics.total
    result = {
        "report_date": day, "source": "ops_daily" if saved is not None else "ops_api",
        "request_count": total.requests, "http_5xx_count": total.server_errors,
        "http_5xx_rate": total.error_rate * 100 if total.error_rate is not None else None,
    }
    if ADMIN_ROLE in principal.roles or SECURITY_LOG_ROLE in principal.roles:
        result["login_failure_count"] = metrics.login_failures
    return DashboardMetrics.model_validate(result)


@router.get("/logs", tags=["watch-logs"])
def logs(
    response: Response, filters: Annotated[home.LocalLogFilters, Query()], principal: Login, db: Database,
) -> home.LocalLogPage:
    area = authorized_log_area(principal, filters.area)
    response.headers["Cache-Control"] = "private, no-store"
    with home.log_read_errors():
        return home.read_log_page(db, response, filters, area=area, dataset=log_dataset())


@router.get("/dashboard/reports", tags=["watch-dashboard"])
def dashboard_reports(
    response: Response, principal: Login, db: Database, daily_date: date | None = None, operational: bool = False,
):
    response.headers["Cache-Control"] = "private, no-store"
    if operational and log_dataset() != "production":
        raise HTTPException(409, "운영 보고서가 연동되지 않았습니다.")
    with home.log_read_errors():
        return home.read_report_list(db, principal, daily_date=daily_date, operational=operational)


def audited(db, principal, number, event, result):
    record_event(db, event_name=f"report.{event}", category="audit", actor_user_id=principal.user_id,
                 resource_type="report", resource_id=number, commit=False)
    db.commit()
    return result


def _analysis_attempts(db: Session, revision_id):
    # Only report-owned metadata, never the prompts, request payload or original log attributes.
    return db.execute(text("""
        SELECT a.attempt_no, a.status, a.started_at, a.finished_at, a.error_code, a.citation_errors,
               i.captured_at, jsonb_array_length(i.sources) AS source_count
        FROM wn_reporting.ai_report_attempt a
        JOIN wn_reporting.ai_report_input i ON i.report_no=a.report_no
        WHERE EXISTS (
            SELECT 1 FROM wn_reporting.ai_report_attempt ok
            WHERE ok.report_no=a.report_no AND ok.status='succeeded' AND ok.revision_id=:revision_id
        )
        ORDER BY a.attempt_no
    """), {"revision_id": revision_id}).mappings().all()


@router.get("/reports", tags=["watch-reports"])
def report_menu(response: Response, db: Database, principal: Login):
    response.headers["Cache-Control"] = "private, no-store"
    with home.log_read_errors():
        return home.read_report_menu(db, principal)


@router.get("/reports/approved", tags=["watch-reports"])
def approved_report_list(response: Response, db: Database, principal: Login):
    """Show download-only entries without extending access to the interactive detail."""
    response.headers["Cache-Control"] = "private, no-store"
    reports = []
    for row in home.approved_documents(db, user_id=principal.user_id):
        can_download = home.can_download_pdf(row, principal)
        if row["can_read"] or can_download:
            item = {key: row[key] for key in ("report_no", "kind", "title", "revision_no", "approved_at", "can_read")}
            reports.append({**item, "can_download": can_download})
    return {"reports": reports}


@router.get(
    "/reports/{report_no}/pdf", tags=["watch-reports"], response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}},
)
def approved_pdf(
    report_no: str, principal: Login, db: Database,
    revision_no: Annotated[int | None, Query(ge=0, le=999)] = None,
    preview: bool = False,
):
    """Preview and download use the same verified approval and PDF permissions."""
    with home.log_read_errors():
        return _approved_pdf_response(db, principal, report_no, revision_no, preview=preview)


def _approved_pdf_response(
    db: Session, principal: Principal, report_no: str, revision_no: int | None, *, preview: bool,
):
    rows = home.approved_documents(db, user_id=principal.user_id, report_no=report_no)
    row = rows[0] if rows else None
    headers = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
    audit = {
        "event_name": "report.approved_pdf_preview" if preview else "report.approved_pdf_download",
        "category": "audit", "actor_user_id": principal.user_id,
        "resource_type": "report_revision" if row else "report",
        "resource_id": str(row["revision_id"]) if row else report_no,
    }

    def deny(status: int, code: str, message: str) -> Never:
        record_event(db, **audit, outcome="failure", level="WARN", error_code=code)
        raise HTTPException(status, message, headers=headers) from None

    if not row:
        deny(404, "APPROVED_REPORT_NOT_FOUND", "최종 승인된 보고서를 찾을 수 없습니다.")
    if not home.can_download_pdf(row, principal):
        deny(403, "REPORT_PDF_FORBIDDEN", "이 승인본의 PDF를 내려받을 권한이 없습니다.")
    if revision_no is not None and revision_no != row["revision_no"]:
        deny(409, "REPORT_PDF_VERSION_CHANGED", "최종 승인된 판을 다시 확인해 주세요.")

    # Verify the original package before looking up any supplementary details.
    content = db.execute(text("""
        SELECT v.title, v.body_markdown, v.appendix_markdown, a.content_digest
        FROM wn_report_revision v JOIN wn_approval_request a ON a.revision_id=v.id
        WHERE v.id=:revision AND a.id=:request AND v.status='approved' AND a.status='approved'
          AND v.deleted_yn='N'
    """), {"revision": row["revision_id"], "request": row["approval_request_id"]}).mappings().one_or_none()
    citations = approval_citations(db, row["revision_id"])
    if not content or approval_digest(content, citations) != content["content_digest"]:
        deny(409, "REPORT_PDF_MISMATCH", "결재 원본과 일치하지 않아 PDF를 만들 수 없습니다.")

    document_no = f"{row['report_no']}-{row['revision_no']:03d}"
    try:
        report = {**row, **content}
        references = [dict(ref) for ref in citations]
        # PDF-only access does not grant log access. Administrators already have all log areas.
        if references and (row["can_read"] or ADMIN_ROLE in principal.roles):
            incident = report_no.removeprefix("RPT-I-") if row["kind"] == "incident" else None
            enrich_evidence(references, db=db, incident_id=incident, report_date=row["report_date"], final=False)
            report["details_at"] = datetime.now(UTC)
        pdf = render_approved_pdf(report, references, document_no)
    except Exception:  # noqa: BLE001
        # Rendering exceptions can contain document text. Never return it or log it.
        deny(500, "REPORT_PDF_RENDER_FAILED", "PDF를 만들 수 없습니다.")
    record_event(db, **audit)
    disposition = "inline" if preview else "attachment"
    headers["Content-Disposition"] = f'{disposition}; filename="{document_no}.pdf"'
    return Response(content=pdf, media_type="application/pdf", headers=headers)


def _workflow(db, row, principal):
    try:
        access = editing.workflow_access(db, row["report_no"], principal)
    except HTTPException as exc:
        if exc.status_code in (403, 404):
            return None
        raise
    if access.visible is not None and row["revision_no"] not in access.visible:
        return None
    author = access.actor == "author" and not access.approved
    return {
        "actor": access.actor,
        "analysis": author and bool(_analysis_attempts(db, access.original_id)),
        "editing": editing.editing_state(db, row["report_no"], principal.user_id) if author else None,
    }


@router.get("/reports/{report_no}", tags=["watch-reports"])
def report_detail(report_no: str, response: Response, principal: Login, db: Database):
    response.headers["Cache-Control"] = "private, no-store"
    with home.log_read_errors():
        completed = home.approved_documents(db, report_no=report_no, user_id=principal.user_id)
        if completed:
            row = dict(completed[0])
            if not row.pop("can_read"):
                record_event(db, event_name="report.approved_document_read", category="audit",
                             actor_user_id=principal.user_id, resource_type="report_revision",
                             resource_id=str(row["revision_id"]), outcome="failure", level="WARN",
                             error_code="REPORT_PARTICIPANT_REQUIRED")
                raise HTTPException(403, "해당 승인본을 열람할 권한이 없습니다.")
            row["can_download"] = home.can_download_pdf(row, principal)
            row.pop("pdf_participant")
            row["pending_step"] = None
        else:
            available = home._accessible_reports(db, principal, report_no=report_no)
            if not available:
                raise HTTPException(404, "보고서를 찾을 수 없습니다.")
            row = dict(available[0])
            row.pop("my_task")
        revision = row.pop("revision_id")
        content, evidence = versions.read_revision_content(db, revision)
        if row["status"] == "rejected":
            content["rejection_reason"] = versions.read_rejection_reason(db, revision)
        result = {"report": {**row, **content}, "evidence": evidence, "workflow": _workflow(db, row, principal)}
        record_event(db, event_name="report.approved_document_read" if completed else "report.detail_read",
                     category="audit", actor_user_id=principal.user_id, resource_type="report_revision",
                     resource_id=str(revision))
        return result


@router.get("/reports/{report_no}/versions", tags=["watch-reports"])
def version_history(report_no: str, response: Response, db: Database, principal: Login):
    response.headers["Cache-Control"] = "private, no-store"
    with home.log_read_errors():
        access = editing.workflow_access(db, report_no, principal)
        author_id = principal.user_id if access.actor == "author" and not access.approved else None
        result = versions.version_history(db, report_no, visible=access.visible, author_id=author_id)
        return audited(db, principal, report_no, "versions_read", result)


@router.get("/reports/{report_no}/evidence-options", tags=["watch-reports"])
def evidence_options(report_no: str, revision_no: Annotated[int, Query(ge=1, le=999)],
                     response: Response, db: Database, principal: Login):
    response.headers["Cache-Control"] = "private, no-store"
    with home.log_read_errors():
        editing.author_access(db, report_no, principal)
        state = editing.editing_state(db, report_no, principal.user_id)
        if not state["editable"] or state["revision_no"] != revision_no:
            raise HTTPException(409, "수정 가능한 최신 판을 열어 주세요.")
        result = {"events": editing.report_event_rows(db, report_no)}
        return audited(db, principal, report_no, "evidence_options_read", result)


@router.get("/reports/{report_no}/approval", tags=["watch-reports"])
def read_approval(report_no: str, response: Response, db: Database, principal: Login):
    response.headers["Cache-Control"] = "private, no-store"
    with home.log_read_errors():
        return approval.state(db, report_no, principal)


@router.post("/reports/{report_no}/approval", tags=["watch-reports"])
def change_approval(report_no: str, action: approval.Action, response: Response, db: Database, principal: Login):
    response.headers["Cache-Control"] = "private, no-store"
    try:
        result = approval.change(db, report_no, principal, action)
        db.commit()
        return result
    except (RuntimeError, SQLAlchemyError) as exc:
        db.rollback()
        raise HTTPException(503, "보고서 또는 결재 변경을 저장하지 못했습니다.") from exc


@router.get("/reports/{report_no}/analysis", tags=["watch-reports"])
def analysis_history(report_no: str, response: Response, principal: Login, db: Database):
    response.headers["Cache-Control"] = "private, no-store"
    with home.log_read_errors():
        access = editing.author_access(db, report_no, principal)
        attempts = _analysis_attempts(db, access.original_id)
        # Bind both sides of the analysis view to 000 even if the current human revision has new citations.
        sources = db.scalar(text("""
            SELECT i.sources FROM wn_reporting.ai_report_input i
            JOIN wn_reporting.ai_report_attempt a USING (report_no)
            WHERE a.revision_id=:revision AND a.status='succeeded' AND i.report_no=:number
        """), {"revision": access.original_id, "number": report_no}) or []
        logs = []
        for row in sources:
            if not isinstance(row, dict) or not isinstance(row.get("source_id"), str):
                continue
            if row.get("source_type") not in ("event", "security_event"):
                continue
            logs.append({
                "id": row["source_id"],
                "name": safe_text(row.get("event")) if isinstance(row.get("event"), str) else "",
                "summary": safe_text(row.get("summary")) if isinstance(row.get("summary"), str) else "",
                "occurred_at": row.get("time") if isinstance(row.get("time"), str) else None,
            })
        evidence = db.execute(text("""
            SELECT ref_label, source_id, masked_excerpt FROM wn_report_evidence
            WHERE revision_id=:revision ORDER BY length(ref_label),ref_label
        """), {"revision": access.original_id}).mappings()
        result = {
            "attempts": [dict(row) for row in attempts],
            "original": {"logs": logs},
            "evidence": [dict(row) for row in evidence],
        }
        return audited(db, principal, report_no, "analysis_read", result)

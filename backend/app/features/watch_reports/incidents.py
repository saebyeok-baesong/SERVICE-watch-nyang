"""Authenticated, audited incident details from the service DB."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.audit.service import record_event
from app.core.database import engine, get_db
from app.core.principal import Principal, require_login
from app.features.watch_demo import home
from app.features.watch_demo.log_events import CASE_NUMBER, incident_domain, log_dataset
from app.features.watch_demo.log_roles import authorized_log_area
from app.features.watch_demo.report_roles import REPORT_ROLES
from app.features.watch_reports import ai_report
from app.features.watch_reports.report_inputs import (
    InputUnavailable,
    read_incident_logs,
)
from app.features.watch_reports.sanitization import safe_text

router = APIRouter(prefix="/watch/incidents", tags=["watch-incidents"])
Database = Annotated[Session, Depends(get_db)]
Login = Annotated[Principal, Depends(require_login)]
AUTHOR = REPORT_ROLES["author"][0]


def _case(db, principal, number, dataset):
    # Existing INC numbers remain valid. A display number never serves as the internal join key.
    if not number.startswith(("SEC-", "INF-", "INC-")):
        raise HTTPException(404, "사건을 찾을 수 없습니다.")
    domain = incident_domain(number)
    authorized_log_area(principal, domain)
    row = db.execute(text(f"""
        SELECT i.id, i.domain, i.service, i.title, i.severity, i.status,
               i.occurred_at, i.detected_at, i.resolved_at, i.impact_summary, r.report_no
        FROM wn_log.incident i
        LEFT JOIN wn_report r ON r.incident_id={CASE_NUMBER} AND r.kind='incident'
        WHERE i.environment=:dataset AND i.domain=:domain AND {CASE_NUMBER}=:number
    """), {"number": number, "domain": domain, "dataset": dataset}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "사건을 찾을 수 없습니다.")
    return row


def _evidence(db, case, number, dataset):
    rows = read_incident_logs(db, case, number, dataset)
    events = []
    for row in rows:
        role = row["role"]
        if role == "recovery" and not (
            case["status"] in ("resolved", "closed") and row["outcome"] == "success"
            and case["resolved_at"] is not None and case["resolved_at"] == row["occurred_at"]
        ):
            role = "recovery_check"
        name = safe_text(row["event_name"])
        events.append({
            "source_id": row["event_id"], "time": row["occurred_at"], "role": role,
            "event": name, "summary": safe_text(row["summary"]) or name,
        })
    return events


def _report_link(db, principal, report_no):
    if not report_no:
        return None
    if home.can_open_report(db, principal, report_no):
        return {"report_no": report_no}
    return {"report_no": None}


def _blocked_reason(case, principal, recovery):
    if case["report_no"]:
        return "이미 작성된 보고서가 있습니다."
    if case["status"] not in ("resolved", "closed"):
        return "조치가 끝나고 복구가 확인되면 긴급 최종보를 만들 수 있습니다."
    if not recovery:
        return "복구 시각과 일치하는 복구 성공 로그가 필요합니다."
    if AUTHOR not in principal.roles:
        return "긴급 최종보를 만들려면 보고서 작성 권한이 필요합니다."
    return None


def _latest_attempt(db, number, user_id):
    row = db.execute(text("""
        SELECT attempt_no, status, error_code, citation_errors
        FROM wn_reporting.ai_report_attempt
        WHERE report_no=:report AND requested_by=:viewer
        ORDER BY attempt_no DESC LIMIT 1
    """), {"report": f"RPT-I-{number}", "viewer": user_id}).mappings().one_or_none()
    return dict(row) if row else None


@router.get("/{number}")
def incident_detail(number: str, response: Response, db: Database, principal: Login):
    response.headers["Cache-Control"] = "private, no-store"
    dataset = log_dataset()
    with home.log_read_errors():
        case = _case(db, principal, number, dataset)
        events = _evidence(db, case, number, dataset)
        recovery_times = {event["time"] for event in events if event["role"] == "recovery"}
        history = []
        for row in db.execute(text("""
            SELECT occurred_at, entry_type, summary_text FROM wn_log.incident_history
            WHERE incident_id=:id ORDER BY occurred_at, source_history_id
        """), {"id": case["id"]}).mappings():
            role = safe_text(row["entry_type"])
            if role == "recovery" and row["occurred_at"] not in recovery_times:
                role = "recovery_check"
            history.append({"time": row["occurred_at"], "role": role, "summary": safe_text(row["summary_text"])})
        result = {
            "incident_id": number, "domain": case["domain"], "service": safe_text(case["service"]),
            "title": safe_text(case["title"]), "severity": safe_text(case["severity"]), "status": case["status"],
            "occurred_at": case["occurred_at"], "detected_at": case["detected_at"], "resolved_at": case["resolved_at"],
            "impact": safe_text(case["impact_summary"]), "recovery_confirmed": bool(recovery_times),
            "history": history, "events": events,
            "report": _report_link(db, principal, case["report_no"]),
            "blocked_reason": _blocked_reason(case, principal, bool(recovery_times)),
            "analysis": None,
        }
        if not case["report_no"] and AUTHOR in principal.roles:
            result["analysis"] = _latest_attempt(db, number, principal.user_id)
        record_event(db, event_name="incident.detail_read", category="audit", actor_user_id=principal.user_id,
                     resource_type="incident", resource_id=number)
    return result


@router.post("/{number}/final-report")
def generate_final_report(number: str, response: Response, db: Database, principal: Login, retry_only: bool = False):
    response.headers["Cache-Control"] = "private, no-store"
    with home.log_read_errors():
        case = _case(db, principal, number, log_dataset())
        if AUTHOR not in principal.roles:
            raise HTTPException(403, "보고서 작성 권한이 필요합니다.")
        if case["report_no"]:
            status, report_no = "existing", case["report_no"]
        else:
            db.commit()  # Release the request connection before acquiring the generation lock.
            report_no = f"RPT-I-{number}"
            try:
                status, error = ai_report.run_report(
                    engine, number, requested_by=principal.user_id, retry_only=retry_only,
                )
            except InputUnavailable as exc:
                raise HTTPException(409, str(exc)) from exc
            if status == "running":
                response.status_code = 202
                return {"status": status}
            if status == "failed":
                if error == "REPORT_RECOVERY_CHANGED":
                    raise HTTPException(409, "복구 상태가 바뀌어 초안을 저장하지 않았습니다.")
                if error in ("LLM_NOT_CONFIGURED", "AI_PROVIDER_UNAVAILABLE"):
                    raise HTTPException(503, "분석 서비스 설정을 확인해 주세요.")
                raise HTTPException(502, "분석에 실패했습니다. 같은 입력으로 다시 시도할 수 있습니다.")
        if not home.can_open_report(db, principal, report_no):
            raise HTTPException(403, "기존 보고서를 열람할 권한이 없습니다.")
        return {"status": status, "report_no": report_no}

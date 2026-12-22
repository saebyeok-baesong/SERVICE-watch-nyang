"""Authenticated local adapter. The preview adapter is a different app, never mounted here."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.audit.service import record_event
from app.core.database import get_db
from app.core.principal import Principal, require_login
from app.features.watch_demo.access import workflow_access
from app.features.watch_demo.analysis import (
    AnalysisRequest,
    CandidateSave,
    analysis_state,
    run_analysis,
    save_candidate,
)
from app.features.watch_demo.versions import original_revision, version_history
from app.features.watch_demo.workflow import (
    ApprovalAction,
    Decide,
    approval_state,
    process_approval,
    working_evidence_options,
)

router = APIRouter(prefix="/watch-demo/reports/{report_no}", tags=["local-reports"])
Login = Annotated[Principal, Depends(require_login)]
Database = Annotated[Session, Depends(get_db)]


def audited(db, principal, number, event, result):
    record_event(db, event_name=f"report.{event}", category="audit", actor_user_id=principal.user_id,
                 resource_type="report", resource_id=number, commit=False)
    db.commit()
    return result


def private_response(response: Response):
    response.headers["Cache-Control"] = "private, no-store"


def permitted_state(state, access):
    state["actor"] = access.actor
    state["candidates"] = access.candidates
    if access.actor != "author":
        state["working_version_editable"] = state["working_evidence_addable"] = False
        state["correction_request_id"] = None
    if access.actor != "first":
        state["first_stage_review"] = None
    if access.actor != "second":
        state["second_stage_review"] = state["second_stage_rejectable"] = False
    if (access.actor != "author" or access.approved) and state["latest_revision"]:
        state["latest_revision"].pop("body_markdown", None)
        state["latest_revision"].pop("appendix_markdown", None)
    return state


def author_access(db, number, principal, *, lock=False):
    access = workflow_access(db, number, principal, lock=lock)
    if access.actor != "author" or access.approved:
        raise HTTPException(403, "작성 담당자만 결재 완료 전 보고서를 수정할 수 있습니다.")
    return access


@router.get("/approval", dependencies=[Depends(private_response)])
def read_approval(report_no: str, db: Database, principal: Login):
    access = workflow_access(db, report_no, principal)
    return permitted_state(approval_state(db, report_no, ids=access.ids, visible=access.visible,
                                         can_finalize_first=access.can_finalize_first), access)


@router.post("/approval", dependencies=[Depends(private_response)])
def change_approval(report_no: str, action: ApprovalAction, db: Database, principal: Login):
    try:
        access = workflow_access(db, report_no, principal, lock=True, action=action)
        if access.approved and not isinstance(action, Decide):
            raise HTTPException(409, "결재가 완료된 판은 변경할 수 없습니다.")
        state = process_approval(db, report_no, action, ids=access.ids, actor=access.actor, visible=access.visible,
                                 can_finalize_first=access.can_finalize_first)
        event = action.action if isinstance(action, Decide) else action.kind
        return audited(db, principal, report_no, event, permitted_state(state, access))
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(503, "결재 상태를 저장하지 못했습니다.") from exc


@router.get("/versions", dependencies=[Depends(private_response)])
def versions(report_no: str, db: Database, principal: Login):
    access = workflow_access(db, report_no, principal)
    result = version_history(db, report_no, visible=access.visible)
    return audited(db, principal, report_no, "versions_read", result)


@router.get("/evidence-options", dependencies=[Depends(private_response)])
def evidence_options(report_no: str, revision_no: Annotated[int, Query(ge=1, le=999)], db: Database, principal: Login):
    access = author_access(db, report_no, principal)
    result = working_evidence_options(db, report_no, revision_no, ids=access.ids)
    return audited(db, principal, report_no, "evidence_options_read", result)


@router.get("/analysis", dependencies=[Depends(private_response)])
def read_analysis(report_no: str, db: Database, principal: Login):
    author_access(db, report_no, principal)
    result = analysis_state(db, original_revision(db, report_no)["id"])
    return audited(db, principal, report_no, "analysis_read", result)


@router.post("/analysis", dependencies=[Depends(private_response)])
def analyze(report_no: str, action: AnalysisRequest, db: Database, principal: Login):
    author_access(db, report_no, principal, lock=True)
    revision = run_analysis(db, report_no, action)
    return audited(db, principal, report_no, "analysis", analysis_state(db, revision))


@router.post("/versions", dependencies=[Depends(private_response)])
def create_version(report_no: str, candidate: CandidateSave, db: Database, principal: Login):
    author_access(db, report_no, principal, lock=True)
    number = save_candidate(db, report_no, candidate.attempt_id, author_id=principal.user_id)
    return audited(db, principal, report_no, "candidate_saved", {"revision_no": number})

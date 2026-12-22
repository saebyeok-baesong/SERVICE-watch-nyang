"""Login access to the local workflow. Never read the acting role from a client field."""

from dataclasses import dataclass
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text

from app.core.principal import Principal
from app.features.watch_demo.home import approved_documents, local_service_db_url
from app.features.watch_demo.report_roles import REPORT_ROLES
from app.features.watch_demo.versions import (
    eligible_drafts,
    has_analysis_input,
    original_revision,
)
from app.features.watch_demo.workflow import (
    Actor,
    Decide,
    Submit,
    approval_requests,
    editable_versions,
)


@dataclass(frozen=True)
class ReportAccess:
    actor: Actor
    ids: dict[str, int | None]
    visible: set[int] | None
    approved: bool
    candidates: list[dict]
    can_finalize_first: bool
    original_id: UUID


def eligible_approvers(db, actor, excluded):
    return [dict(row) for row in db.execute(text("""
        SELECT u.id, u.name FROM users u JOIN user_roles ur ON ur.user_id=u.id
        JOIN roles r ON r.id=ur.role_id
        WHERE r.code=:code AND u.is_active AND u.deleted_at IS NULL AND u.deactivated_at IS NULL
          AND NOT (u.id=ANY(CAST(:excluded AS integer[])))
        ORDER BY u.name,u.id
    """), {"code": REPORT_ROLES[actor][0], "excluded": list(excluded)}).mappings()]


def select_approver(candidates, chosen):
    if chosen is None and len(candidates) == 1:
        return candidates[0]["id"]
    if chosen is None or not any(item["id"] == chosen for item in candidates):
        raise HTTPException(409, "배정 가능한 결재자를 다시 선택해 주세요.")
    return chosen


def author_drafts(db, principal):
    if REPORT_ROLES["author"][0] not in principal.roles:
        return []
    return eligible_drafts(db)


def workflow_access(db, report_no: str, principal: Principal, *, lock=False, action=None) -> ReportAccess:
    local_service_db_url()
    rights = {actor for actor, (code, _) in REPORT_ROLES.items() if code in principal.roles}
    if not rights:
        raise HTTPException(403, "보고서 처리 권한이 없습니다.")
    original = original_revision(db, report_no, lock=lock)
    user_id = principal.user_id
    completed = approved_documents(db, user_id=user_id, report_no=report_no)
    if completed and not completed[0]["can_read"]:
        raise HTTPException(403, "결재 참여자만 승인본을 열람할 수 있습니다.")
    versions = editable_versions(db, original["report_id"])
    requests = approval_requests(db, original["report_id"])
    owners = {row["created_by"] for row in versions.values() if row["created_by"] is not None}
    owners.update(owner for owner in (original["report_owner"], original["draft_owner"]) if owner is not None)
    owners.update(item["requested_by"] for item in requests)
    ids = {"author": next(iter(owners), None), "first": None, "second": None}
    # The report lock serializes competing claims to the unassigned original.
    visible = None
    if "author" in rights and (owners == {user_id} or (not owners and not versions)):
        actor = "author"
        ids["author"] = user_id
    else:
        visible = set()
        actor = None
        for request in requests:
            if request["requested_by"] == user_id:
                continue
            for step in request["steps"]:
                role = "first" if step["step_no"] == 1 else "second"
                if step["approver_id"] == user_id and role in rights:
                    visible.add(request["revision_no"])
                    actor = actor or role
        if actor is None:
            raise HTTPException(403, "이 보고서에 배정된 담당자가 아닙니다.")
        ids[actor] = user_id

    excluded = {user_id, *owners}
    if requests:
        for step in requests[0]["steps"]:
            role = "first" if step["step_no"] == 1 else "second"
            if role != actor:
                ids[role] = step["approver_id"]

    candidates = []
    if not completed and actor != "second":
        target = "first" if actor == "author" else "second"
        candidates = eligible_approvers(db, target, excluded)
        assigning = (isinstance(action, Submit) and actor == "author") or (
            isinstance(action, Decide) and actor == "first" and action.action == "forward"
        )
        if assigning:
            chosen = action.approver_id if isinstance(action, Submit) else action.next_approver_id
            ids[target] = select_approver(candidates, chosen)
        elif ids[target] is None and candidates:
            ids[target] = candidates[0]["id"]
    can_finalize_first = actor == "first" and "second" in rights
    return ReportAccess(actor, ids, visible, bool(completed), candidates, can_finalize_first, original["id"])


def login_workflow(db, report, principal):
    """Metadata for the already authorized detail, never for unrelated demo documents."""
    number = report["report_no"]
    try:
        access = workflow_access(db, number, principal)
    except HTTPException as exc:
        if exc.status_code in (403, 404):
            return None
        raise
    if access.visible is not None and report["revision_no"] not in access.visible:
        return None
    return {
        "actor": access.actor,
        "initial_review": True,
        "analysis": access.actor == "author" and not access.approved and has_analysis_input(db, access.original_id),
    }

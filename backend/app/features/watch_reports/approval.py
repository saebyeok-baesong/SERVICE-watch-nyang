"""At most two approval steps. Version edits and decisions lock the same original."""

from functools import partial
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints
from sqlalchemy import text

from app.core.principal import Principal
from app.features.watch_demo.log_events import (
    CASE_NUMBER,
    has_recovery,
    incident_domain,
    log_dataset,
)
from app.features.watch_demo.report_roles import REPORT_ROLES, may_finalize_first
from app.features.watch_reports import editing
from app.features.watch_reports.editing import (
    VersionNumber,
    approval_requests,
    editable_versions,
    latest_rejection,
    validate_body_citations,
    workflow_access,
)
from app.features.watch_reports.snapshot import (
    approval_citations,
    approval_digest,
    valid_report_stage,
)
from app.features.watch_reports.versions import audit_revision, original_revision


class ApprovalCommand(BaseModel):
    # A caller cannot supply the actor. It comes from the authenticated session.
    model_config = ConfigDict(extra="forbid")


class Submit(ApprovalCommand):
    kind: Literal["submit"]
    revision_no: VersionNumber
    approver: Literal["first"]
    approver_id: Annotated[int, Field(strict=True, gt=0)] | None = None
    previous_request_id: UUID | None = None


class Decide(ApprovalCommand):
    kind: Literal["decision"]
    request_id: UUID
    step_no: Literal[1, 2]
    action: Literal["forward", "reject", "approve"]
    next_approver: Literal["second"] | None = None
    next_approver_id: Annotated[int, Field(strict=True, gt=0)] | None = None
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ""
    reviewed: StrictBool = False


Action = Annotated[
    Submit | Decide | editing.Confirm | editing.SaveWorkingVersion | editing.DeleteVersion,
    Field(discriminator="kind"),
]


def _locked_principal(db, principal):
    # A role can be revoked while this request waits for the report lock.
    # Keep the grant stable through commit and never expand the session's rights.
    current = db.scalars(text("""
        SELECT r.code FROM users u JOIN user_roles ur ON ur.user_id=u.id JOIN roles r ON r.id=ur.role_id
        WHERE u.id=:id AND u.is_active AND u.deactivated_at IS NULL AND u.deleted_at IS NULL
        FOR SHARE OF u, ur
    """), {"id": principal.user_id}).all()
    return Principal(principal.user_id, principal.roles.intersection(current))


def eligible_approvers(db, actor, excluded, *, lock=False):
    # TODO: 후보 부재 또는 기존 결재자 자격 상실 시 관리자 재배정은 후속 작업으로 보류.
    statement = """
        SELECT u.id, u.name FROM users u JOIN user_roles ur ON ur.user_id=u.id
        JOIN roles r ON r.id=ur.role_id
        WHERE r.code=:code AND u.is_active AND u.deleted_at IS NULL AND u.deactivated_at IS NULL
          AND NOT (u.id=ANY(CAST(:excluded AS integer[])))
        ORDER BY u.name,u.id
    """
    if lock:
        statement += " FOR SHARE OF u, ur"
    return [dict(row) for row in db.execute(text(statement), {
        "code": REPORT_ROLES[actor][0], "excluded": list(excluded),
    }).mappings()]


def select_approver(candidates, chosen):
    if not candidates:
        raise HTTPException(409, "결재자 배정 필요")
    if chosen is None and len(candidates) == 1:
        return candidates[0]["id"]
    if chosen is None or not any(item["id"] == chosen for item in candidates):
        raise HTTPException(409, "배정 가능한 결재자를 다시 선택해 주세요.")
    return chosen


def _ensure_recovered(db, number):
    db.execute(text(f"""
        SELECT i.id FROM wn_log.incident i WHERE {CASE_NUMBER}=:number AND i.domain=:domain
        AND i.environment=:dataset FOR SHARE
    """), {"number": number, "domain": incident_domain(number), "dataset": log_dataset()})
    if not has_recovery(db, number):
        raise HTTPException(409, "해당 사건의 조치 완료와 복구 확인 기록을 확인해 주세요.")


def _pending_step(kind, versions, request, principal, actor):
    """The role, assignment, document and previous step must all agree."""
    number = request["revision_no"]
    version = versions.get(number)
    if (not version or number != max(versions) or version["status"] != "approval_pending"
            or not valid_report_stage(kind, version) or request["status"] != "pending"):
        return None
    steps = request["steps"]
    if len(steps) not in (1, 2):
        return None
    current = steps[-1]
    expected = "first" if len(steps) == 1 else "second"
    if (actor != expected or REPORT_ROLES[expected][0] not in principal.roles
            or current["step_no"] != len(steps) or current["decision"] != "pending"
            or current["approver_id"] != principal.user_id or request["requested_by"] == principal.user_id):
        return None
    if expected == "second":
        first = steps[0]
        if (first["step_no"] != 1 or first["decision"] != "approved" or first["action"] != "next"
                or first["approver_id"] in (None, request["requested_by"], principal.user_id)):
            return None
    return current


def _history_item(request):
    return {
        **{key: request[key] for key in ("id", "revision_no", "previous_request_id", "status", "requested_at")},
        "steps": [
            {"approver": "first" if step["step_no"] == 1 else "second",
             **{key: step[key] for key in ("step_no", "decision", "action", "reason_text", "decided_at")}}
            for step in request["steps"]
        ],
    }


def state(db, report_no, principal):
    access = workflow_access(db, report_no, principal)
    original = original_revision(db, report_no)
    versions = editable_versions(db, original["report_id"])
    requests = approval_requests(db, original["report_id"])
    visible = access.visible
    shown = [v for n, v in versions.items() if visible is None or n in visible]
    latest = max(shown, key=lambda v: v["revision_no"], default=None)
    history = [_history_item(r) for r in requests if visible is None or r["revision_no"] in visible]
    pending = next((r for r in requests if r["status"] == "pending"), None)
    step = _pending_step(original["kind"], versions, pending, principal, access.actor) if pending else None
    first_turn = bool(step and step["step_no"] == 1)
    second_turn = bool(step and step["step_no"] == 2)
    candidates = []
    correction = None
    can_submit = False
    if not access.approved and access.actor == "author" and latest:
        previous = latest_rejection(versions, requests)
        can_submit = (latest["status"] == "completed" and latest["created_by"] == principal.user_id
                      and valid_report_stage(original["kind"], latest) and (not requests or previous is not None))
        if can_submit:
            candidates = eligible_approvers(db, "first", {principal.user_id})
        elif previous and latest["revision_no"] == previous["revision_no"]:
            correction = previous["id"]
    elif first_turn:
        candidates = eligible_approvers(db, "second", {principal.user_id, pending["requested_by"]})
    return {
        "actor": access.actor,
        "report_kind": original["kind"],
        "latest_revision": {k: latest[k] for k in ("revision_no", "status")} if latest else None,
        "requests": history,
        "candidates": candidates,
        "can_submit": can_submit,
        "correction_request_id": correction,
        "first_stage_review": {"can_finalize": may_finalize_first(principal.roles)} if first_turn else None,
        "second_stage_review": second_turn,
    }


def _submit(db, action, versions, requests, author, *, original, audit):
    candidates = eligible_approvers(db, "first", {author}, lock=True)
    first = select_approver(candidates, action.approver_id)
    existing = next((item for item in requests if item["revision_no"] == action.revision_no), None)
    if existing:
        same_first = any(step["step_no"] == 1 and step["approver_id"] == first for step in existing["steps"])
        if (same_first and existing["requested_by"] == author
                and existing["previous_request_id"] == action.previous_request_id):
            return
        raise HTTPException(409, "이 판의 결재 요청이 이미 있습니다.")
    version = versions.get(action.revision_no)
    if not version or version["status"] != "completed" or action.revision_no != max(versions):
        raise HTTPException(409, "가장 최근에 저장한 확인본만 상신할 수 있습니다.")
    if version["created_by"] != author or first == author:
        raise HTTPException(403, "작성자만 상신할 수 있고 본인은 결재자로 선택할 수 없습니다.")
    if not valid_report_stage(original["kind"], version):
        if original["kind"] == "daily":
            raise HTTPException(409, "일일보고서의 판 구분을 확인해 주세요.")
        raise HTTPException(409, "긴급보고서는 최종보만 상신할 수 있습니다.")
    if requests:
        previous = latest_rejection(versions, requests)
        if (not previous or action.previous_request_id != previous["id"]
                or previous["requested_by"] != author or version["created_by"] != author):
            raise HTTPException(409, "가장 최근 반려된 결재 요청과 수정본을 확인해 주세요.")
        if version["body_markdown"].strip() == versions[previous["revision_no"]]["body_markdown"].strip():
            raise HTTPException(422, "반려 사유를 반영하여 본문을 수정해 주세요.")
    elif action.previous_request_id is not None:
        raise HTTPException(409, "첫 상신에는 이전 결재 요청이 없습니다.")
    if original["kind"] == "incident":
        _ensure_recovered(db, original["incident_id"])
    citations = approval_citations(db, version["id"])
    if not citations:
        raise HTTPException(409, "보고서에 인용 근거가 필요합니다.")
    validate_body_citations(db, version["id"], version["body_markdown"], f"{action.revision_no:03d}판")
    digest = approval_digest(version, citations)
    request = db.scalar(text("""
        INSERT INTO wn_approval_request (id, revision_id, requested_by, status, content_digest, hash_scope)
        VALUES (gen_random_uuid(), :revision, :author, 'pending', :digest, 'content_only') RETURNING id
    """), {"revision": version["id"], "author": author, "digest": digest})
    db.execute(text("""
        INSERT INTO wn_approval_step (id, request_id, step_no, approver_id)
        VALUES (gen_random_uuid(), :request, 1, :first)
    """), {"request": request, "first": first})
    if action.previous_request_id:
        db.execute(text("""
            INSERT INTO wn_reporting.approval_resubmission (request_id, previous_request_id)
            VALUES (:request, :previous)
        """), {"request": request, "previous": action.previous_request_id})
    db.execute(text("UPDATE wn_report_revision SET status='approval_pending' WHERE id=:id"), {"id": version["id"]})
    audit("submit", version["id"], action.revision_no, author, approval_id=str(request),
          resubmission=bool(action.previous_request_id))


def _decide(db, action, versions, requests, principal, actor, *, kind, audit):
    request = next((item for item in requests if item["id"] == action.request_id), None)
    if not request:
        raise HTTPException(404, "이 보고서의 결재 요청을 찾을 수 없습니다.")
    step = next((item for item in request["steps"] if item["step_no"] == action.step_no), None)
    expected = "first" if action.step_no == 1 else "second"
    user_id = principal.user_id
    if (not step or step["approver_id"] != user_id or request["requested_by"] == user_id
            or actor != expected or REPORT_ROLES[expected][0] not in principal.roles):
        raise HTTPException(403, "해당 차수에 배정된 결재자만 처리할 수 있습니다.")
    if action.step_no == 1 and action.action == "approve" and not may_finalize_first(principal.roles):
        raise HTTPException(403, "이 보고서에 대한 1차 전결권이 없습니다.")
    if not action.reviewed:
        raise HTTPException(422, f"{request['revision_no']:03d}판의 본문과 인용 근거를 확인해 주세요.")
    if action.action == "reject" and not action.reason:
        raise HTTPException(422, "반려 사유를 입력해 주세요.")
    if action.action == "forward" and (action.step_no != 1 or action.next_approver != "second"):
        raise HTTPException(422, "1차 결재자가 적격 2차 결재자를 선택해야 합니다.")
    decision = "rejected" if action.action == "reject" else "approved"
    step_action = {"forward": "next", "reject": "reject", "approve": "final"}[action.action]
    reason = action.reason or None
    if action.action != "forward" and (action.next_approver_id is not None or action.next_approver is not None):
        raise HTTPException(422, "2차로 올릴 때만 다음 결재자를 선택할 수 있습니다.")
    if step["decision"] != "pending" or request["status"] != "pending":
        # Repeated identical decisions never add a second step or a second audit row.
        if action.action == "forward" and not any(
            item["step_no"] == 2 and action.next_approver_id in (None, item["approver_id"]) for item in request["steps"]
        ):
            raise HTTPException(409, "이미 처리된 결재 단계입니다.")
        if (step["decision"], step["action"], step["reason_text"]) == (decision, step_action, reason):
            return
        raise HTTPException(409, "이미 처리된 결재 단계입니다.")
    if _pending_step(kind, versions, request, principal, actor) is not step:
        raise HTTPException(409, "최신 판의 결재 대기 상태와 이전 차수의 처리 이력을 확인해 주세요.")
    version = versions[request["revision_no"]]
    if approval_digest(version, approval_citations(db, version["id"])) != request["content_digest"]:
        raise HTTPException(409, "상신한 본문 또는 인용 근거가 변경되어 결재할 수 없습니다.")
    if action.action == "forward":
        candidates = eligible_approvers(db, "second", {user_id, request["requested_by"]}, lock=True)
        second = select_approver(candidates, action.next_approver_id)
    db.execute(text("""
        UPDATE wn_approval_step
        SET decision=:decision, action=:action, reason_text=:reason, decided_at=clock_timestamp()
        WHERE request_id=:request AND step_no=:step AND decision='pending'
    """), {"decision": decision, "action": step_action, "reason": reason,
           "request": action.request_id, "step": action.step_no})
    if action.action == "forward":
        db.execute(text("""
            INSERT INTO wn_approval_step (id, request_id, step_no, approver_id)
            VALUES (gen_random_uuid(), :request, 2, :second)
        """), {"request": action.request_id, "second": second})
    else:
        db.execute(text("UPDATE wn_approval_request SET status=:status WHERE id=:id"),
                   {"id": action.request_id, "status": decision})
        db.execute(text("UPDATE wn_report_revision SET status=:status WHERE id=:id"),
                   {"id": versions[request["revision_no"]]["id"], "status": decision})
    audit(action.action, versions[request["revision_no"]]["id"], request["revision_no"], step["approver_id"],
          approval_id=str(request["id"]), step_no=step["step_no"])


def change(db, report_no, principal, action):
    if not isinstance(action, (Submit, Decide)):
        return editing.change_version(db, report_no, principal, action)
    original = original_revision(db, report_no, lock=True)
    principal = _locked_principal(db, principal)
    access = workflow_access(db, report_no, principal)
    versions = editable_versions(db, original["report_id"])
    requests = approval_requests(db, original["report_id"])
    audit = partial(audit_revision, db, report_no)
    if isinstance(action, Submit):
        if access.actor != "author":
            raise HTTPException(403, "작성 담당자만 상신할 수 있습니다.")
        if access.approved:
            raise HTTPException(409, "이미 결재가 끝난 보고서입니다.")
        _submit(db, action, versions, requests, principal.user_id, original=original, audit=audit)
    else:
        _decide(db, action, versions, requests, principal, access.actor, kind=original["kind"], audit=audit)
    return state(db, report_no, principal)

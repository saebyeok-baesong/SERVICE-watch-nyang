"""Database-backed approval of the local synthetic infrastructure report."""

import json
import re
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.features.watch_demo.home import local_service_db_url, source_engine
from app.users import service as user_service
from local_demo.report_analysis import copy_local_evidence, original_revision
from local_demo.seed_infra_urgent_preview import build_document

Actor = Literal["author", "first", "second"]
ACTORS = {
    "author": ("wn_flow_demo_author", "작성 담당자"),
    "first": ("wn_flow_demo_first", "1차 결재자"),
    "second": ("wn_flow_demo_second", "2차 결재자"),
}


class Submit(BaseModel):
    kind: Literal["submit"]
    actor: Actor
    revision_no: Literal[1, 2]
    approver: Literal["first"]
    previous_request_id: UUID | None = None


class Decide(BaseModel):
    kind: Literal["decision"]
    actor: Actor
    request_id: UUID
    step_no: Literal[1, 2]
    action: Literal["forward", "reject", "approve"]
    next_approver: Literal["second"] | None = None
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ""


class Edit(BaseModel):
    kind: Literal["edit"]
    actor: Actor
    previous_request_id: UUID
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20000)]


class Confirm(BaseModel):
    kind: Literal["confirm"]
    actor: Actor
    confirmed: Literal[True]


ApprovalAction = Annotated[Submit | Decide | Edit | Confirm, Field(discriminator="kind")]


def actor_ids(db):
    fixture_names = {login: f"{display} (로컬 결재)" for login, display in ACTORS.values()}
    rows = {
        row.id_key: row.id
        for row in db.execute(text("""
            SELECT login_id AS id_key, id, name FROM users
            WHERE login_id=ANY(CAST(:ids AS text[])) AND is_active=has_password
              AND deleted_at IS NULL AND deactivated_at IS NULL
        """), {"ids": list(fixture_names)}).all()
        if row.name == fixture_names[row.id_key]
    }
    if len(rows) != len(ACTORS):
        raise HTTPException(503, "로컬 결재 시연용 사용자를 확인할 수 없습니다.")
    return {actor: rows[login] for actor, (login, _) in ACTORS.items()}


def editable_versions(db, report_id):
    rows = db.execute(text("""
        SELECT v.id, v.revision_no, v.title, v.status, v.report_stage, v.body_markdown, v.appendix_markdown
        FROM wn_report_revision v
        WHERE v.report_id=:report AND (
            EXISTS (SELECT 1 FROM wn_report_demo.saved_candidate s WHERE s.revision_id=v.id)
            OR EXISTS (SELECT 1 FROM wn_report_demo.revision_edit e WHERE e.revision_id=v.id)
        )
        ORDER BY v.revision_no DESC
    """), {"report": report_id}).mappings().all()
    return {row["revision_no"]: row for row in rows}


def approval_requests(db, report_id):
    rows = db.execute(text("""
        SELECT a.id, v.revision_no, a.requested_by, a.status, a.requested_at, r.previous_request_id
        FROM wn_approval_request a JOIN wn_report_revision v ON v.id=a.revision_id
        LEFT JOIN wn_report_demo.approval_resubmission r ON r.request_id=a.id
        WHERE v.report_id=:report AND v.revision_no IN (1,2)
        ORDER BY v.revision_no DESC, a.requested_at DESC, a.id
    """), {"report": report_id}).mappings().all()
    if not rows:
        return []
    steps = db.execute(text("""
        SELECT request_id, step_no, approver_id, decision, action, reason_text, decided_at
        FROM wn_approval_step WHERE request_id=ANY(CAST(:ids AS uuid[]))
        ORDER BY step_no
    """), {"ids": [row["id"] for row in rows]}).mappings().all()
    return [{**row, "steps": [dict(step) for step in steps if step["request_id"] == row["id"]]} for row in rows]


def approval_state(db, report_no):
    original = original_revision(db, report_no, include_daily=True)
    versions = editable_versions(db, original["report_id"])
    ids = actor_ids(db)
    roles_by_id = {value: key for key, value in ids.items()}
    requests = approval_requests(db, original["report_id"])
    for request in requests:
        request["requested_by"] = roles_by_id.get(request["requested_by"])
        for step in request["steps"]:
            step["approver"] = roles_by_id.get(step.pop("approver_id"))
    latest = next(iter(versions.values()), None)
    return {
        "requests": requests,
        "latest_revision": dict(latest) if latest else None,
        "actors": {actor: display for actor, (_, display) in ACTORS.items()},
        "report_kind": original["kind"],
    }


def previous_rejection(requests, reference):
    previous = next((item for item in requests if item["revision_no"] == 1), None)
    if not previous or previous["id"] != reference or previous["status"] != "rejected":
        raise HTTPException(409, "001판의 반려 요청을 확인해 주세요.")
    return previous


def submit(db, action, versions, requests, ids, *, daily):
    existing = next((item for item in requests if item["revision_no"] == action.revision_no), None)
    if existing:
        if existing["requested_by"] == ids["author"] and existing["previous_request_id"] == action.previous_request_id:
            return
        raise HTTPException(409, "이 판의 결재 요청이 이미 있습니다.")
    version = versions.get(action.revision_no)
    if not version or version["status"] != "completed" or action.revision_no != max(versions):
        raise HTTPException(409, "가장 최근에 저장한 확인본만 상신할 수 있습니다.")
    if daily and (action.revision_no != 1 or version["report_stage"] is not None):
        raise HTTPException(409, "일일보고서는 확인을 마친 001판을 상신해 주세요.")
    if not daily and version["report_stage"] != "final":
        raise HTTPException(409, "긴급보고서는 최종보만 상신할 수 있습니다.")
    if action.revision_no == 2:
        previous_rejection(requests, action.previous_request_id)
    elif action.previous_request_id is not None:
        raise HTTPException(409, "001판의 첫 상신에는 이전 결재 요청이 없습니다.")
    if not daily:
        with source_engine().connect() as source:
            if build_document(source) is None:
                raise HTTPException(409, "장애 복구 근거를 확인한 뒤 상신해 주세요.")
    citations = db.execute(text("""
        SELECT ref_label, source_system, source_type, source_id, source_revision, masked_excerpt
        FROM wn_report_evidence WHERE revision_id=:id ORDER BY ref_label
    """), {"id": version["id"]}).mappings().all()
    if not citations:
        raise HTTPException(409, "보고서에 인용 근거가 필요합니다.")
    package = [version["title"], version["body_markdown"], version["appendix_markdown"], [dict(row) for row in citations]]
    digest = sha256(json.dumps(package, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    request = db.scalar(text("""
        INSERT INTO wn_approval_request (id, revision_id, requested_by, status, content_digest, hash_scope)
        VALUES (gen_random_uuid(), :revision, :author, 'pending', :digest, 'content_only') RETURNING id
    """), {"revision": version["id"], "author": ids["author"], "digest": digest})
    db.execute(text("""
        INSERT INTO wn_approval_step (id, request_id, step_no, approver_id)
        VALUES (gen_random_uuid(), :request, 1, :first)
    """), {"request": request, "first": ids[action.approver]})
    if action.previous_request_id:
        db.execute(text("""
            INSERT INTO wn_report_demo.approval_resubmission (request_id, previous_request_id)
            VALUES (:request, :previous)
        """), {"request": request, "previous": action.previous_request_id})
    db.execute(text("UPDATE wn_report_revision SET status='approval_pending' WHERE id=:id"), {"id": version["id"]})


def decide(db, action, versions, requests, ids, *, daily):
    request = next((item for item in requests if item["id"] == action.request_id), None)
    if not request:
        raise HTTPException(404, "이 보고서의 결재 요청을 찾을 수 없습니다.")
    step = next((item for item in request["steps"] if item["step_no"] == action.step_no), None)
    if not step or step["approver_id"] != ids[action.actor] or request["requested_by"] == ids[action.actor]:
        raise HTTPException(403, "해당 차수에 배정된 결재자만 처리할 수 있습니다.")
    if daily and action.action != "approve":
        raise HTTPException(422, "이 로컬 일일보고서는 1차 전결로 처리합니다.")
    if action.action == "reject" and not action.reason:
        raise HTTPException(422, "반려 사유를 입력해 주세요.")
    if action.action == "forward" and (action.step_no != 1 or action.next_approver != "second"):
        raise HTTPException(422, "1차 결재자가 적격 2차 결재자를 선택해야 합니다.")
    if action.action == "approve" and action.step_no != (1 if daily else 2):
        raise HTTPException(403, "이 차수에는 해당 보고서를 최종 승인할 권한이 없습니다.")
    decision = "rejected" if action.action == "reject" else "approved"
    step_action = {"forward": "next", "reject": "reject", "approve": "final"}[action.action]
    reason = action.reason or None
    if step["decision"] != "pending" or request["status"] != "pending":
        if (step["decision"], step["action"], step["reason_text"]) == (decision, step_action, reason):
            return
        raise HTTPException(409, "이미 처리된 결재 단계입니다.")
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
        """), {"request": action.request_id, "second": ids[action.next_approver]})
    else:
        db.execute(text("UPDATE wn_approval_request SET status=:status WHERE id=:id"),
                   {"id": action.request_id, "status": decision})
        db.execute(text("UPDATE wn_report_revision SET status=:status WHERE id=:id"),
                   {"id": versions[request["revision_no"]]["id"], "status": decision})


def save_rejected_edit(db, action, versions, requests, author_id):
    previous_rejection(requests, action.previous_request_id)
    base = versions.get(1)
    if not base or base["status"] != "rejected":
        raise HTTPException(409, "반려된 001판만 보완할 수 있습니다.")
    existing = versions.get(2)
    if existing:
        if existing["body_markdown"] == action.body:
            return
        raise HTTPException(409, "다른 수정 내용으로 002판이 이미 저장됐습니다.")
    if action.body == base["body_markdown"].strip():
        raise HTTPException(422, "반려 사유를 반영하여 본문을 수정해 주세요.")
    labels = set(db.scalars(text("""
        SELECT ref_label FROM wn_report_evidence WHERE revision_id=:id AND source_system='local_demo'
    """), {"id": base["id"]}))
    body_refs = set(re.findall(r"\[(근거-\d+)\]", action.body))
    if not body_refs or not body_refs <= labels:
        raise HTTPException(422, "001판의 근거 번호를 확인해 주세요.")
    revision = db.scalar(text("""
        INSERT INTO wn_report_revision
            (id, report_id, revision_no, title, report_stage, body_markdown, appendix_markdown,
             content_format_version, status, source_type, created_by)
        SELECT gen_random_uuid(), report_id, 2, title, report_stage, :body, appendix_markdown,
               content_format_version, 'completed', 'human', :author
        FROM wn_report_revision WHERE id=:base
        ON CONFLICT (report_id, revision_no) DO NOTHING RETURNING id
    """), {"base": base["id"], "body": action.body, "author": author_id})
    if not revision:
        raise HTTPException(409, "이 보고서에는 이미 002판이 있습니다.")
    copy_local_evidence(db, base["id"], revision)
    db.execute(text("""
        INSERT INTO wn_report_demo.revision_edit (revision_id, base_revision_id) VALUES (:revision, :base)
    """), {"revision": revision, "base": base["id"]})


def confirm_daily(db, original, versions, author_id):
    if original["kind"] != "daily" or original["status"] != "draft":
        raise HTTPException(409, "이 화면에서는 일일보고서 000 초안만 확인할 수 있습니다.")
    if 1 in versions:
        return
    revision = db.scalar(text("""
        INSERT INTO wn_report_revision
            (id, report_id, revision_no, title, report_stage, body_markdown, appendix_markdown,
             content_format_version, status, source_type, created_by)
        SELECT gen_random_uuid(), report_id, 1, title, report_stage, body_markdown, appendix_markdown,
               content_format_version, 'completed', 'human', :author
        FROM wn_report_revision WHERE id=:base
        ON CONFLICT (report_id, revision_no) DO NOTHING RETURNING id
    """), {"base": original["id"], "author": author_id})
    if revision is None:
        raise HTTPException(409, "이 보고서에는 다른 001판이 이미 있습니다.")
    if not copy_local_evidence(db, original["id"], revision):
        raise HTTPException(409, "000판에 인용 근거가 있어야 확인본을 저장할 수 있습니다.")
    db.execute(text("""
        INSERT INTO wn_report_demo.revision_edit (revision_id, base_revision_id) VALUES (:revision, :base)
    """), {"revision": revision, "base": original["id"]})


def process_approval(db, report_no, action):
    original = original_revision(db, report_no, lock=True, include_daily=True)
    daily = original["kind"] == "daily"
    ids = actor_ids(db)
    versions = editable_versions(db, original["report_id"])
    requests = approval_requests(db, original["report_id"])
    if isinstance(action, Decide):
        decide(db, action, versions, requests, ids, daily=daily)
    elif action.actor != "author":
        raise HTTPException(403, "작성 담당자만 저장하거나 상신할 수 있습니다.")
    elif isinstance(action, Submit):
        submit(db, action, versions, requests, ids, daily=daily)
    elif isinstance(action, Confirm):
        confirm_daily(db, original, versions, ids["author"])
    elif daily:
        raise HTTPException(409, "일일보고서 확인본은 이 경로로 수정할 수 없습니다.")
    else:
        save_rejected_edit(db, action, versions, requests, ids["author"])
    return approval_state(db, report_no)


def main():
    engine = create_engine(local_service_db_url(), connect_args={"connect_timeout": 3})
    try:
        with Session(engine) as db, db.begin():
            db.execute(text("SELECT pg_advisory_xact_lock(202612210903)"))
            existing = set(db.scalars(text("""
                SELECT login_id FROM users WHERE login_id=ANY(CAST(:ids AS text[]))
            """), {"ids": [login for login, _ in ACTORS.values()]}))
            for login, display in ACTORS.values():
                if login in existing:
                    continue
                user = user_service.create_user(
                    db, login_id=login, email=f"{login}@watchnyang.invalid", name=f"{display} (로컬 결재)",
                    password=None, commit=False,
                )
                user.is_active = False
            db.flush()
            actor_ids(db)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()

"""Shared transactions for local report review, versioning, approval and resubmission."""

import json
import re
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import text

from app.features.watch_demo.home import source_engine
from app.features.watch_demo.report_roles import REPORT_ROLES
from app.features.watch_demo.versions import copy_evidence, original_revision
from local_demo.report_inputs import (
    daily_window,
    read_incident_logs,
    read_logs,
    safe_text,
)

Actor = Literal["author", "first", "second"]
ACTORS = {
    "author": ("wn_flow_demo_author", "작성 담당자"),
    "first": ("wn_flow_demo_first", "1차 결재자"),
    "second": ("wn_flow_demo_second", "2차 결재자"),
}

VersionNumber = Annotated[int, Field(strict=True, ge=1, le=999)]


class Command(BaseModel):
    # Only a preview request needs to choose a role. Login requests derive it from the session.
    actor: Actor | None = None


class Submit(Command):
    kind: Literal["submit"]
    revision_no: VersionNumber
    approver: Literal["first"]
    approver_id: Annotated[int, Field(strict=True, gt=0)] | None = None
    previous_request_id: UUID | None = None


class Decide(Command):
    kind: Literal["decision"]
    request_id: UUID
    step_no: Literal[1, 2]
    action: Literal["forward", "reject", "approve"]
    next_approver: Literal["second"] | None = None
    next_approver_id: Annotated[int, Field(strict=True, gt=0)] | None = None
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ""
    reviewed: bool = False


class Confirm(Command):
    kind: Literal["confirm"]
    confirmed: Literal[True]
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20000)] | None = None


class EvidenceAddition(BaseModel):
    event_id: UUID
    ref_label: Annotated[str, StringConstraints(pattern=r"^근거-[1-9][0-9]{0,8}$")]


class SaveWorkingVersion(Command):
    kind: Literal["save_working_version"]
    mode: Literal["current", "new"]
    revision_no: VersionNumber
    previous_request_id: UUID | None = None
    expected_body: Annotated[str, StringConstraints(max_length=20000)]
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20000)]
    evidence_additions: list[EvidenceAddition] = Field(default_factory=list, max_length=50)


ApprovalAction = Annotated[Submit | Decide | Confirm | SaveWorkingVersion, Field(discriminator="kind")]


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


def preview_can_finalize_first(db, first_id):
    roles = set(db.scalars(text("""
        SELECT r.code FROM roles r JOIN user_roles ur ON ur.role_id=r.id WHERE ur.user_id=:user
    """), {"user": first_id}))
    return {REPORT_ROLES["first"][0], REPORT_ROLES["second"][0]} <= roles


def editable_versions(db, report_id):
    rows = db.execute(text("""
        SELECT v.id, v.revision_no, v.title, v.status, v.report_stage, v.body_markdown, v.appendix_markdown,
               v.created_by, e.base_revision_id
        FROM wn_report_revision v LEFT JOIN wn_report_demo.revision_edit e ON e.revision_id=v.id
        WHERE v.report_id=:report AND v.revision_no>0
        ORDER BY v.revision_no DESC
    """), {"report": report_id}).mappings().all()
    return {row["revision_no"]: row for row in rows}


def approval_requests(db, report_id):
    rows = db.execute(text("""
        SELECT a.id, v.revision_no, a.requested_by, a.status, a.requested_at, r.previous_request_id
        FROM wn_approval_request a JOIN wn_report_revision v ON v.id=a.revision_id
        LEFT JOIN wn_report_demo.approval_resubmission r ON r.request_id=a.id
        WHERE v.report_id=:report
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


def second_approver_candidates(request, ids):
    already_assigned = {request["requested_by"], *(step["approver_id"] for step in request["steps"])}
    return ["second"] if ids["second"] is not None and ids["second"] not in already_assigned else []


def allows_second_stage_finalization(request):
    return any(
        step["step_no"] == 1 and step["decision"] == "approved" and step["action"] == "next"
        for step in request["steps"]
    )


def latest_rejection(versions, requests):
    """A correction must descend from the last returned document of this report."""
    if not requests:
        return None
    previous = requests[0]
    number = previous["revision_no"]
    rejected = versions.get(number)
    if (not rejected or rejected["status"] != "rejected" or previous["status"] != "rejected"
            or any(item["status"] != "rejected" for item in requests)
            or not any(step["step_no"] in (1, 2) and step["decision"] == "rejected" and step["reason_text"]
                       for step in previous["steps"])):
        return None
    parent = rejected
    for index in range(number + 1, max(versions) + 1):
        child = versions.get(index)
        if not child or child["base_revision_id"] != parent["id"] or child["status"] != "completed":
            return None
        parent = child
    return previous


def approval_state(db, report_no, *, ids=None, visible=None, can_finalize_first=False):
    original = original_revision(db, report_no)
    versions = editable_versions(db, original["report_id"])
    if ids is None:
        ids = actor_ids(db)
        can_finalize_first = preview_can_finalize_first(db, ids["first"])
    requests = approval_requests(db, original["report_id"])
    if visible is not None:
        versions = {n: row for n, row in versions.items() if n in visible}
        requests = [row for row in requests if row["revision_no"] in visible]
    first_stage_review = None
    second_stage_review = False
    current = next((request for request in requests if request["status"] == "pending"), None)
    if current:
        pending = next((step for step in current["steps"] if step["decision"] == "pending"), None)
        if pending and pending["step_no"] == 1 and pending["approver_id"] == ids["first"]:
            first_stage_review = {
                "can_finalize": can_finalize_first,
                "second_approvers": second_approver_candidates(current, ids),
            }
        if pending and pending["step_no"] == 2 and pending["approver_id"] == ids["second"]:
            second_stage_review = allows_second_stage_finalization(current)
    latest = next(iter(versions.values()), None)
    previous = latest_rejection(versions, requests)
    can_edit = bool(latest and (not requests or previous)
                    and latest["status"] == "completed" and latest["created_by"] == ids["author"])
    can_correct = bool(previous and latest["revision_no"] == previous["revision_no"]
                       and latest["created_by"] == ids["author"])
    for request in requests:
        request["requested_by"] = "author"
        for step in request["steps"]:
            step.pop("approver_id")
            step["approver"] = "first" if step["step_no"] == 1 else "second"
    return {
        "requests": requests,
        "latest_revision": {key: value for key, value in latest.items() if key not in ("created_by", "base_revision_id")}
        if latest else None,
        "actors": {actor: display for actor, (_, display) in ACTORS.items()},
        "report_kind": original["kind"],
        "first_stage_review": first_stage_review,
        "second_stage_review": second_stage_review,
        "second_stage_rejectable": second_stage_review,
        "correction_request_id": previous["id"] if can_correct else None,
        "working_version_editable": can_edit,
        "working_evidence_addable": can_edit or can_correct,
    }


def report_event_rows(db, report_no):
    """Rebuild the same allowlist for the picker and save. Never trust client log details."""
    original = original_revision(db, report_no)
    snapshot = None
    if db.scalar(text("SELECT to_regclass('wn_report_demo.ai_report_input')")):
        snapshot = db.execute(text("""
            SELECT captured_at, sources FROM wn_report_demo.ai_report_input
            WHERE report_no=:report AND kind=:kind AND incident_id IS NOT DISTINCT FROM CAST(:incident AS text)
        """), {"report": report_no, "kind": original["kind"], "incident": original["incident_id"]}).mappings().one_or_none()
    initial = {(item["source_type"], item["source_id"]): item for item in snapshot["sources"]} if snapshot else {}
    captured_at = snapshot["captured_at"] if snapshot else original["generated_at"] or original["created_at"]
    daily = original["kind"] == "daily"
    with source_engine().connect() as source:
        if daily:
            if not original["report_date"]:
                raise HTTPException(409, "일일보고서의 기준일을 확인해 주세요.")
            rows = read_logs(source, *daily_window(original["report_date"]))
        else:
            incident = source.execute(text("""
                SELECT domain, service FROM wn_log_demo.incident
                WHERE incident_id=:incident AND environment='demo'
            """), {"incident": original["incident_id"]}).mappings().one_or_none()
            rows = read_incident_logs(source, original["incident_id"], incident) if incident else []
    events = []
    for row in rows:
        item = initial.get((row["source_type"], str(row["event_id"])))
        # A daily remains tied to its morning input. An incident can receive follow-up logs.
        if daily and snapshot and not item:
            continue
        name = safe_text(row["event_name"])
        summary = item.get("summary") if daily and item else safe_text(row["summary"])
        events.append({
            "event_id": row["event_id"], "source_type": row["source_type"], "event_name": name,
            "occurred_at": row["occurred_at"], "received_at": row["received_at"], "summary": summary or name,
            "arrived_after_analysis": not item and row["received_at"] > captured_at,
        })
    return events


def working_evidence_options(db, report_no, revision_no, *, ids=None):
    state = approval_state(db, report_no, ids=ids)
    if not state["working_evidence_addable"] or state["latest_revision"]["revision_no"] != revision_no:
        raise HTTPException(409, "수정 가능한 최신 판을 열어 주세요.")
    return {"events": report_event_rows(db, report_no)}


def require_recovery(incident_id):
    with source_engine().connect() as source:
        recovered = source.scalar(text("""
            SELECT EXISTS (
                SELECT 1 FROM wn_log_demo.incident i
                JOIN wn_log_demo.incident_event link USING (incident_id)
                JOIN wn_log_demo.event e ON e.event_id=link.event_id
                WHERE i.incident_id=:incident AND i.environment='demo' AND e.environment=i.environment
                  AND i.status IN ('resolved','closed') AND i.resolved_at IS NOT NULL
                  AND link.link_type='recovery' AND e.service=i.service AND e.outcome='success'
                  AND e.timestamp=i.resolved_at
            )
        """), {"incident": incident_id})
    if not recovered:
        raise HTTPException(409, "해당 사건의 조치 완료와 복구 확인 기록을 확인해 주세요.")


def submit(db, action, versions, requests, ids, *, original):
    existing = next((item for item in requests if item["revision_no"] == action.revision_no), None)
    if existing:
        same_first = any(step["step_no"] == 1 and step["approver_id"] == ids["first"] for step in existing["steps"])
        if (same_first and existing["requested_by"] == ids["author"]
                and existing["previous_request_id"] == action.previous_request_id):
            return
        raise HTTPException(409, "이 판의 결재 요청이 이미 있습니다.")
    version = versions.get(action.revision_no)
    if not version or version["status"] != "completed" or action.revision_no != max(versions):
        raise HTTPException(409, "가장 최근에 저장한 확인본만 상신할 수 있습니다.")
    if ids["first"] is None:
        raise HTTPException(409, "결재자 배정 필요")
    if version["created_by"] != ids["author"] or ids["first"] == ids["author"]:
        raise HTTPException(403, "작성자만 상신할 수 있고 본인은 결재자로 선택할 수 없습니다.")
    if original["kind"] == "daily" and version["report_stage"] is not None:
        raise HTTPException(409, "일일보고서의 판 구분을 확인해 주세요.")
    if original["kind"] == "incident" and version["report_stage"] != "final":
        raise HTTPException(409, "긴급보고서는 최종보만 상신할 수 있습니다.")
    if requests:
        previous = latest_rejection(versions, requests)
        if (not previous or action.previous_request_id != previous["id"]
                or previous["requested_by"] != ids["author"] or version["created_by"] != ids["author"]):
            raise HTTPException(409, "가장 최근 반려된 결재 요청과 수정본을 확인해 주세요.")
        if version["body_markdown"].strip() == versions[previous["revision_no"]]["body_markdown"].strip():
            raise HTTPException(422, "반려 사유를 반영하여 본문을 수정해 주세요.")
    elif action.previous_request_id is not None:
        raise HTTPException(409, "첫 상신에는 이전 결재 요청이 없습니다.")
    if original["kind"] == "incident":
        require_recovery(original["incident_id"])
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


def decide(db, action, versions, requests, ids, *, can_finalize_first):
    request = next((item for item in requests if item["id"] == action.request_id), None)
    if not request:
        raise HTTPException(404, "이 보고서의 결재 요청을 찾을 수 없습니다.")
    step = next((item for item in request["steps"] if item["step_no"] == action.step_no), None)
    if not step or step["approver_id"] != ids[action.actor] or request["requested_by"] == ids[action.actor]:
        raise HTTPException(403, "해당 차수에 배정된 결재자만 처리할 수 있습니다.")
    if action.actor != ("first" if action.step_no == 1 else "second"):
        raise HTTPException(403, "해당 차수의 결재 권한이 필요합니다.")
    if action.step_no == 2 and not allows_second_stage_finalization(request):
        raise HTTPException(409, "1차 결재자의 이관 기록을 확인해 주세요.")
    if action.step_no == 1 and action.action == "approve" and not can_finalize_first:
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
    if step["decision"] != "pending" or request["status"] != "pending":
        if action.action == "forward" and not any(
            item["step_no"] == 2 and item["approver_id"] == ids["second"] for item in request["steps"]
        ):
            raise HTTPException(409, "이미 다른 2차 결재자에게 배정된 요청입니다.")
        if (step["decision"], step["action"], step["reason_text"]) == (decision, step_action, reason):
            return
        raise HTTPException(409, "이미 처리된 결재 단계입니다.")
    version = versions.get(request["revision_no"])
    if not version or version["status"] != "approval_pending" or request["revision_no"] != max(versions):
        raise HTTPException(409, "현재 결재 대기 중인 최신 판을 확인해 주세요.")
    if action.action == "forward" and action.next_approver not in second_approver_candidates(request, ids):
        raise HTTPException(409, "상신자와 이미 배정된 결재자를 제외한 최종 승인 권한자를 선택해 주세요.")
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


def validate_body_citations(db, revision_id, body, version_label, new_labels=()):
    labels = set(db.scalars(text("""
        SELECT ref_label FROM wn_report_evidence WHERE revision_id=:id
    """), {"id": revision_id}))
    labels.update(new_labels)
    body_refs = set(re.findall(r"\[(근거-\d+)\]", body))
    if not body_refs or not body_refs <= labels:
        raise HTTPException(422, f"{version_label}의 근거 번호를 확인해 주세요.")


def create_confirmed_revision(db, base_id, revision_no, author_id, body):
    revision = db.scalar(text("""
        INSERT INTO wn_report_revision
            (id, report_id, revision_no, title, report_stage, body_markdown, appendix_markdown,
             content_format_version, status, source_type, created_by)
        SELECT gen_random_uuid(), report_id, :revision_no, title, report_stage, :body, appendix_markdown,
               content_format_version, 'completed', 'human', :author
        FROM wn_report_revision WHERE id=:base
        ON CONFLICT (report_id, revision_no) DO NOTHING RETURNING id
    """), {"base": base_id, "revision_no": revision_no, "author": author_id, "body": body})
    if not revision:
        raise HTTPException(409, f"이 보고서에는 이미 {revision_no:03d}판이 있습니다.")
    if not copy_evidence(db, base_id, revision):
        raise HTTPException(409, "기준 판에 인용 근거가 있어야 새 판을 저장할 수 있습니다.")
    db.execute(text("""
        INSERT INTO wn_report_demo.revision_edit (revision_id, base_revision_id) VALUES (:revision, :base)
    """), {"revision": revision, "base": base_id})
    return revision


def working_citations(db, revision_id):
    return dict(db.execute(text("""
        SELECT ref_label, source_id FROM wn_report_evidence
        WHERE revision_id=:id
    """), {"id": revision_id}).all())


def prepare_evidence_additions(db, action, citations, report_no):
    if not action.evidence_additions:
        return []
    labels = {item.ref_label for item in action.evidence_additions}
    ids = {str(item.event_id) for item in action.evidence_additions}
    used_labels = set(re.findall(r"\[(근거-\d+)\]", action.body))
    if (len(labels) != len(action.evidence_additions) or len(ids) != len(action.evidence_additions)
            or labels & citations.keys() or ids.intersection(citations.values()) or not labels <= used_labels):
        raise HTTPException(422, "본문에 인용한 새 근거의 번호와 로그를 확인해 주세요.")
    events = {item["event_id"]: item for item in report_event_rows(db, report_no)}
    if any(item.event_id not in events for item in action.evidence_additions):
        raise HTTPException(422, "이 보고서의 조회 대상에 포함된 로그만 근거로 추가할 수 있습니다.")
    return [{**events[item.event_id], "ref_label": item.ref_label} for item in action.evidence_additions]


def save_working_version(db, action, versions, requests, author_id, *, report_no):
    base = versions.get(action.revision_no)
    previous = latest_rejection(versions, requests)
    if not base or base["created_by"] != author_id or (requests and not previous):
        raise HTTPException(409, "상신한 판은 변경할 수 없습니다.")
    if previous and previous["revision_no"] == action.revision_no:
        if (action.mode != "new" or action.previous_request_id != previous["id"]
                or previous["requested_by"] != author_id):
            raise HTTPException(409, "반려된 판은 해당 결재 요청에서 새 버전으로만 저장할 수 있습니다.")
        if action.body == base["body_markdown"].strip():
            raise HTTPException(422, "반려 사유를 반영하여 본문을 수정해 주세요.")
    elif base["status"] != "completed" or action.previous_request_id is not None:
        raise HTTPException(409, "아직 상신하지 않은 작성 완료본만 수정할 수 있습니다.")
    latest = max(versions)
    next_number = action.revision_no + 1
    requested = {item.ref_label: str(item.event_id) for item in action.evidence_additions}
    if action.revision_no != latest:
        next_version = versions.get(next_number)
        if (action.mode == "new" and next_number == latest and next_version["base_revision_id"] == base["id"]
                and next_version["body_markdown"] == action.body and base["body_markdown"] == action.expected_body
                and (not requested or requested.items() <= working_citations(db, next_version["id"]).items())):
            return
        raise HTTPException(409, "가장 최근에 저장한 판을 다시 열어 주세요.")
    citations = working_citations(db, base["id"]) if requested else {}
    if action.mode == "current" and action.body == base["body_markdown"]:
        if requested.items() <= citations.items():
            return
        raise HTTPException(409, "저장된 근거와 선택한 로그가 다릅니다. 최신 본문을 확인해 주세요.")
    if base["body_markdown"] != action.expected_body:
        raise HTTPException(409, "다른 곳에서 본문이 수정됐습니다. 최신 본문을 확인해 주세요.")
    additions = prepare_evidence_additions(db, action, citations, report_no)
    validate_body_citations(db, base["id"], action.body, f"{action.revision_no:03d}판", requested)
    if action.mode == "current":
        target = base["id"]
        db.execute(text("UPDATE wn_report_revision SET body_markdown=:body WHERE id=:id"), {"id": target, "body": action.body})
    elif next_number <= 999:
        target = create_confirmed_revision(db, base["id"], next_number, author_id, action.body)
    else:
        raise HTTPException(409, "999판이 마지막 버전입니다. 현재 판에 저장할 수 있습니다.")
    if additions:
        db.execute(text("""
            INSERT INTO wn_report_evidence
                (id, revision_id, ref_label, source_system, source_type, source_id, masked_excerpt, observed_at)
            VALUES (gen_random_uuid(), :revision, :ref_label, 'local_demo', :source_type, :event_id, :summary, :occurred_at)
        """), [{"revision": target, "ref_label": row["ref_label"], "event_id": str(row["event_id"]),
                 "source_type": row["source_type"], "summary": row["summary"],
                 "occurred_at": row["occurred_at"]} for row in additions])


def confirm_original(db, original, versions, author_id, body):
    if original["status"] != "draft":
        raise HTTPException(409, "검토할 수 있는 000판 초안을 선택해 주세요.")
    confirmed_body = original["body_markdown"] if body is None else body
    if existing := versions.get(1):
        if existing["created_by"] == author_id and existing["body_markdown"] == confirmed_body:
            return
        raise HTTPException(409, "다른 내용의 001판이 이미 저장됐습니다. 버전 이력에서 확인해 주세요.")
    validate_body_citations(db, original["id"], confirmed_body, "000판")
    create_confirmed_revision(db, original["id"], 1, author_id, confirmed_body)


def process_approval(db, report_no, action, *, ids=None, actor=None, visible=None, can_finalize_first=False):
    if ids is None:
        ids = actor_ids(db)
        can_finalize_first = preview_can_finalize_first(db, ids["first"])
        if action.actor is None:
            raise HTTPException(422, "미리보기 역할을 선택해 주세요.")
    else:
        if actor is None or action.actor not in (None, actor):
            raise HTTPException(403, "로그인한 담당자와 처리 역할이 다릅니다.")
        action = action.model_copy(update={"actor": actor})
    original = original_revision(db, report_no, lock=True)
    versions = editable_versions(db, original["report_id"])
    requests = approval_requests(db, original["report_id"])
    if isinstance(action, Decide):
        decide(db, action, versions, requests, ids, can_finalize_first=can_finalize_first)
    elif action.actor != "author":
        raise HTTPException(403, "작성 담당자만 저장하거나 상신할 수 있습니다.")
    elif isinstance(action, Submit):
        submit(db, action, versions, requests, ids, original=original)
    elif isinstance(action, Confirm):
        if requests or any(n > 1 for n in versions):
            raise HTTPException(409, "이미 처리된 보고서입니다. 최신 판을 확인해 주세요.")
        confirm_original(db, original, versions, ids["author"], action.body)
    elif isinstance(action, SaveWorkingVersion):
        save_working_version(db, action, versions, requests, ids["author"], report_no=report_no)
    return approval_state(db, report_no, ids=ids, visible=visible, can_finalize_first=can_finalize_first)

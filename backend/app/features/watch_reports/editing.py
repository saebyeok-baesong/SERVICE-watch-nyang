"""Authenticated authoring operations. The original row serializes all version changes."""

import re
from dataclasses import dataclass
from functools import partial
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import text

from app.core.principal import Principal
from app.features.watch_demo.home import approved_documents
from app.features.watch_demo.report_roles import REPORT_ROLES
from app.features.watch_reports.report_evidence import evidence_options
from app.features.watch_reports.versions import (
    audit_revision,
    copy_evidence,
    delete_version,
    next_revision_no,
    original_revision,
)

VersionNumber = Annotated[int, Field(strict=True, ge=1, le=999)]


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")
    actor: Literal["author"] | None = None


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


class DeleteVersion(Command):
    kind: Literal["delete_version"]
    revision_no: VersionNumber


VersionAction = Annotated[Confirm | SaveWorkingVersion | DeleteVersion, Field(discriminator="kind")]


def editable_versions(db, report_id):
    rows = db.execute(text("""
        SELECT v.id, v.revision_no, v.title, v.status, v.report_stage, v.body_markdown, v.appendix_markdown,
               v.created_by, e.base_revision_id, v.deleted_yn
        FROM wn_report_revision v LEFT JOIN wn_reporting.revision_edit e ON e.revision_id=v.id
        WHERE v.report_id=:report AND v.revision_no>0
        ORDER BY v.revision_no DESC
    """), {"report": report_id}).mappings().all()
    # Preserve stored lineage. Skip withdrawn intermediates when validating a resubmission.
    parents = {}
    active = {}
    for row in reversed(rows):
        parent = parents.get(row["base_revision_id"], row["base_revision_id"])
        if row["deleted_yn"] == "Y":
            parents[row["id"]] = parent
        else:
            active[row["revision_no"]] = {**row, "base_revision_id": parent}
    return active


def approval_requests(db, report_id):
    rows = db.execute(text("""
        SELECT a.id, v.revision_no, a.requested_by, a.status, a.requested_at, r.previous_request_id
        FROM wn_approval_request a JOIN wn_report_revision v ON v.id=a.revision_id
        LEFT JOIN wn_reporting.approval_resubmission r ON r.request_id=a.id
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
    for index in sorted(n for n in versions if n > number):
        child = versions[index]
        if not child or child["base_revision_id"] != parent["id"] or child["status"] != "completed":
            return None
        parent = child
    return previous


@dataclass(frozen=True)
class ReportAccess:
    actor: str
    visible: set[int] | None
    approved: bool
    original_id: UUID


def workflow_access(db, report_no: str, principal: Principal, *, lock=False) -> ReportAccess:
    rights = {actor for actor, (code, _) in REPORT_ROLES.items() if code in principal.roles}
    if not rights:
        raise HTTPException(403, "보고서 처리 권한이 없습니다.")
    original = original_revision(db, report_no, lock=lock)
    user_id = principal.user_id
    completed = approved_documents(db, user_id=user_id, report_no=report_no)
    if completed and not completed[0]["can_read"]:
        raise HTTPException(403, "결재 참여자만 승인본을 열람할 수 있습니다.")
    # A withdrawn last working version must not release the original to another author.
    authors = db.scalars(text("""
        SELECT DISTINCT created_by FROM wn_report_revision WHERE report_id=:report AND revision_no>0
    """), {"report": original["report_id"]}).all()
    requests = approval_requests(db, original["report_id"])
    owners = {author for author in authors if author is not None}
    owners.update(owner for owner in (original["report_owner"], original["draft_owner"]) if owner is not None)
    owners.update(item["requested_by"] for item in requests)
    # The report lock serializes competing claims to the unassigned original.
    visible = None
    if "author" in rights and (owners == {user_id} or (not owners and not authors)):
        actor = "author"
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

    return ReportAccess(actor, visible, bool(completed), original["id"])


def author_access(db, number, principal, *, lock=False):
    access = workflow_access(db, number, principal, lock=lock)
    if access.actor != "author" or access.approved:
        raise HTTPException(403, "작성 담당자만 결재 완료 전 보고서를 수정할 수 있습니다.")
    return access


def editing_state(db, report_no, author_id):
    original = original_revision(db, report_no)
    versions = editable_versions(db, original["report_id"])
    requests = approval_requests(db, original["report_id"])
    latest = versions[max(versions)] if versions else None
    previous = latest_rejection(versions, requests)
    can_edit = bool(latest and (not requests or previous)
                    and latest["status"] == "completed" and latest["created_by"] == author_id)
    can_correct = bool(previous and latest["revision_no"] == previous["revision_no"]
                       and latest["created_by"] == author_id and previous["requested_by"] == author_id)
    correction = None
    if can_correct:
        correction = {
            "id": previous["id"],
            "reason": next(step["reason_text"] for step in previous["steps"] if step["decision"] == "rejected"),
        }
    return {
        "report_kind": original["kind"],
        "revision_no": latest["revision_no"] if latest else 0,
        "next_revision_no": next_revision_no(db, original["report_id"]),
        "editable": can_edit or can_correct,
        "correction": correction,
    }


def report_event_rows(db, report_no):
    """Rebuild the same allowlist for the picker and save. Never trust client log details."""
    original = original_revision(db, report_no)
    snapshot = db.execute(text("""
            SELECT captured_at, sources FROM wn_reporting.ai_report_input
            WHERE report_no=:report AND kind=:kind AND incident_id IS NOT DISTINCT FROM CAST(:incident AS text)
        """), {"report": report_no, "kind": original["kind"], "incident": original["incident_id"]}).mappings().one_or_none()
    initial = {(item["source_type"], item["source_id"]): item for item in snapshot["sources"]} if snapshot else {}
    captured_at = snapshot["captured_at"] if snapshot else original["generated_at"] or original["created_at"]
    daily = original["kind"] == "daily"
    if daily and not original["report_date"]:
        raise HTTPException(409, "일일보고서의 기준일을 확인해 주세요.")
    rows = evidence_options(db=db,
        report_date=original["report_date"], incident_id=original["incident_id"],
    )
    events = []
    for row in rows:
        item = initial.get((row["source_type"], str(row["event_id"])))
        # A daily remains tied to its morning input. An incident can receive follow-up logs.
        if daily and snapshot and not item:
            continue
        name = row["event_name"]
        summary = item.get("summary") if daily and item else row["summary"]
        events.append({
            "event_id": row["event_id"], "source_type": row["source_type"], "event_name": name,
            "source_system": row["source_system"],
            "occurred_at": row["occurred_at"], "received_at": row["received_at"], "summary": summary or name,
            "arrived_after_analysis": not item and row["received_at"] > captured_at,
        })
    return events


def validate_body_citations(db, revision_id, body, version_label, new_labels=()):
    labels = set(db.scalars(text("""
        SELECT ref_label FROM wn_report_evidence WHERE revision_id=:id
    """), {"id": revision_id}))
    labels.update(new_labels)
    body_refs = set(re.findall(r"\[(근거-\d+)\]", body))
    if not body_refs or not body_refs <= labels or re.search(r"근거\s*-\s*\d+", re.sub(r"\[근거-\d+\]", "", body)):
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
        INSERT INTO wn_reporting.revision_edit (revision_id, base_revision_id) VALUES (:revision, :base)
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


def save_working_version(db, action, versions, requests, author_id, *, report_no, report_id, audit):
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
    elif (base["status"] != "completed" or action.previous_request_id is not None
          or any(item["revision_no"] == action.revision_no for item in requests)):
        raise HTTPException(409, "아직 상신하지 않은 작성 완료본만 수정할 수 있습니다.")
    latest = max(versions)
    next_number = next_revision_no(db, report_id)
    requested = {item.ref_label: str(item.event_id) for item in action.evidence_additions}
    if action.revision_no != latest:
        next_version = versions[latest]
        if (action.mode == "new" and next_version["base_revision_id"] == base["id"]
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
            VALUES (gen_random_uuid(), :revision, :ref_label, :source_system, :source_type, :event_id, :summary, :occurred_at)
        """), [{"revision": target, "ref_label": row["ref_label"], "event_id": str(row["event_id"]),
                 "source_system": row["source_system"], "source_type": row["source_type"], "summary": row["summary"],
                 "occurred_at": row["occurred_at"]} for row in additions])
    if action.mode == "new":
        audit("revision.created", target, next_number, author_id, base_revision_no=action.revision_no,
              content_changed=action.body != base["body_markdown"] or bool(additions))
    else:
        audit("save_working_version", target, action.revision_no, author_id)


def confirm_original(db, original, versions, author_id, body, *, audit):
    if original["status"] != "draft":
        raise HTTPException(409, "검토할 수 있는 000판 초안을 선택해 주세요.")
    confirmed_body = original["body_markdown"] if body is None else body
    if versions:
        existing = versions[max(versions)]
        if (len(versions) == 1 and existing["base_revision_id"] == original["id"]
                and existing["created_by"] == author_id and existing["body_markdown"] == confirmed_body):
            return
        raise HTTPException(409, "이미 저장한 판이 있습니다. 버전 이력에서 확인해 주세요.")
    number = next_revision_no(db, original["report_id"])
    if number > 999:
        raise HTTPException(409, "999판이 마지막 버전입니다.")
    validate_body_citations(db, original["id"], confirmed_body, "000판")
    revision = create_confirmed_revision(db, original["id"], number, author_id, confirmed_body)
    audit("revision.created", revision, number, author_id, base_revision_no=0,
          content_changed=confirmed_body != original["body_markdown"])


def change_version(db, report_no, principal, action):
    author_access(db, report_no, principal, lock=True)
    author_id = principal.user_id
    audit = partial(audit_revision, db, report_no)
    original = original_revision(db, report_no)
    versions = editable_versions(db, original["report_id"])
    requests = approval_requests(db, original["report_id"])
    if isinstance(action, DeleteVersion):
        delete_version(db, report_no, original["report_id"], action.revision_no, author_id)
    elif isinstance(action, Confirm):
        if requests:
            raise HTTPException(409, "이미 처리된 보고서입니다. 최신 판을 확인해 주세요.")
        confirm_original(db, original, versions, author_id, action.body, audit=audit)
    else:
        save_working_version(db, action, versions, requests, author_id, report_no=report_no,
                             report_id=original["report_id"], audit=audit)
    return editing_state(db, report_no, author_id)

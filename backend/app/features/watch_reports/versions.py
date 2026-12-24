"""Immutable originals, saved document versions and their citation history."""

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.audit.service import record_event
from app.features.watch_reports.report_evidence import enrich as enrich_evidence

# Report numbers identify documents. Eligibility comes from the persisted original.
_ORIGINAL = """
    FROM wn_report r JOIN wn_report_revision v ON v.report_id=r.id
    WHERE v.revision_no=0 AND v.status='draft' AND v.source_type IN ('ai','system')
      AND ((r.kind='daily' AND v.report_stage IS NULL)
           OR (r.kind='incident' AND r.incident_id IS NOT NULL AND v.report_stage='final'))
"""


def next_revision_no(db, report_id):
    # Deleted numbers remain reserved, even after the last human version is withdrawn.
    return db.scalar(text("""
        SELECT max(revision_no)+1 FROM wn_report_revision WHERE report_id=:id
    """), {"id": report_id})


def original_revision(db, report_no, *, lock=False):
    query = """
        SELECT v.id, v.report_id, v.body_markdown, v.status, r.kind, r.incident_id, r.report_date,
               r.created_by AS report_owner, v.created_by AS draft_owner, v.created_at, v.generated_at
    """ + _ORIGINAL + " AND r.report_no=:report_no"
    if lock:
        query += " FOR NO KEY UPDATE OF v"
    original = db.execute(text(query), {"report_no": report_no}).mappings().one_or_none()
    if original is None:
        raise HTTPException(404, "검토 가능한 일일보고서 또는 긴급 최종보 000판을 찾을 수 없습니다.")
    return original


def copy_evidence(db, source_revision, target_revision):
    return db.execute(text("""
        INSERT INTO wn_report_evidence
            (id, revision_id, ref_label, source_system, source_type, source_id, source_revision,
             masked_excerpt, observed_at, retrieved_at)
        SELECT gen_random_uuid(), :target, ref_label, source_system, source_type, source_id, source_revision,
               masked_excerpt, observed_at, retrieved_at
        FROM wn_report_evidence WHERE revision_id=:source
    """), {"source": source_revision, "target": target_revision}).rowcount


_DELETABLE = """
    v.revision_no>0 AND v.status='completed' AND v.source_type='human'
    AND v.deleted_yn='N' AND v.created_by=:author
    AND NOT EXISTS (SELECT 1 FROM wn_approval_request a WHERE a.revision_id=v.id)
"""


def audit_revision(db, report_no, event, revision_id, revision_no, actor_id, **details):
    """Record only the change, never the draft, evidence or decision text."""
    record_event(db, event_name=f"report.{event}", category="audit", actor_user_id=actor_id,
                 resource_type="report_revision", resource_id=str(revision_id),
                 detail_meta={"report_no": report_no, "revision_no": revision_no, **details}, commit=False)


def delete_version(db, report_no, report_id, revision_no, author_id):
    """Caller holds the same 000 lock as submit, confirm and save."""
    revision_id = db.scalar(text("""
        UPDATE wn_report_revision v
        SET deleted_yn='Y', deleted_at=clock_timestamp(), deleted_by=:author
        WHERE v.report_id=:report AND v.revision_no=:number AND """ + _DELETABLE + """
        RETURNING v.id
    """), {"report": report_id, "number": revision_no, "author": author_id})
    if revision_id is None:
        raise HTTPException(409, "본인이 저장하고 한 번도 상신하지 않은 작성 완료본만 삭제할 수 있습니다.")
    audit_revision(db, report_no, "revision.deleted", revision_id, revision_no, author_id,
                   previous_deleted_yn="N", deleted_yn="Y")


def version_history(db, report_no, *, visible=None, author_id=None):
    original = original_revision(db, report_no)
    versions = db.execute(text("""
        SELECT v.id, v.revision_no, v.title, v.status, v.created_at, v.deleted_at,
               v.deleted_yn='Y' AS deleted, COALESCE((""" + _DELETABLE + """), false) AS can_delete
        FROM wn_report_revision v WHERE v.report_id=:report_id
        ORDER BY revision_no DESC
    """), {"report_id": original["report_id"], "author": author_id}).mappings().all()
    documents = []
    for metadata in versions:
        if visible is not None and metadata["revision_no"] not in visible:
            continue
        version = dict(metadata)
        if version["deleted"]:
            documents.append({key: version[key] for key in (
                "revision_no", "created_at", "deleted_at", "deleted", "can_delete",
            )})
            continue
        if version["status"] == "rejected":
            version["rejection_reason"] = read_rejection_reason(db, version["id"])
        content, evidence = read_revision_content(db, version.pop("id"))
        documents.append({**version, **content, "evidence": evidence})
    return {"versions": documents}


def read_rejection_reason(db: Session, revision_id: UUID) -> str | None:
    try:
        return db.scalar(
            text("""
                SELECT COALESCE(NULLIF(btrim(s.reason_text), ''), NULLIF(btrim(s.reason_code), ''))
                FROM wn_approval_request a
                JOIN wn_approval_step s ON s.request_id = a.id
                WHERE a.revision_id = :revision_id AND a.status = 'rejected' AND s.decision = 'rejected'
                ORDER BY s.decided_at DESC NULLS LAST, a.requested_at DESC, s.id DESC
                LIMIT 1
            """),
            {"revision_id": revision_id},
        )
    except SQLAlchemyError as exc:
        raise HTTPException(503, "반려 사유를 불러올 수 없습니다.") from exc


def read_revision_content(db: Session, revision_id: UUID):
    """Read document content after the caller has checked access to this exact version."""
    try:
        content = dict(
            db.execute(
                text("""SELECT v.body_markdown,v.appendix_markdown,v.source_type,v.report_stage,r.incident_id,r.report_date
                    FROM wn_report_revision v JOIN wn_report r ON r.id=v.report_id WHERE v.id=:id"""),
                {"id": revision_id},
            )
            .mappings()
            .one()
        )
        evidence = [
            dict(item)
            for item in db.execute(
                text("""SELECT ref_label,source_system,source_type,source_id,source_revision,
                           masked_excerpt,observed_at,retrieved_at
                    FROM wn_report_evidence WHERE revision_id=:id
                    ORDER BY CASE WHEN ref_label ~ '^근거-[0-9]{1,9}$'
                        THEN substring(ref_label FROM '[0-9]+$')::integer END NULLS LAST, ref_label"""),
                {"id": revision_id},
            )
            .mappings()
            .all()
        ]
        if content["source_type"] == "human":
            # Compare only human edits to their parent. A saved analysis candidate
            # can also contain new events, which were not added by the reviewer.
            added_events = set(db.execute(text("""
                SELECT e.source_system,e.source_type,e.source_id FROM wn_report_revision target
                JOIN wn_report_revision v ON v.report_id=target.report_id AND v.revision_no<=target.revision_no
                JOIN wn_reporting.revision_edit edit ON edit.revision_id=v.id
                JOIN wn_report_evidence e ON e.revision_id=v.id
                WHERE target.id=:id AND e.source_type IN ('event','security_event')
                  AND NOT EXISTS (
                      SELECT 1 FROM wn_report_evidence base WHERE base.revision_id=edit.base_revision_id
                          AND base.source_system=e.source_system AND base.source_type=e.source_type
                          AND base.source_id=e.source_id
                  )
            """), {"id": revision_id}))
            for item in evidence:
                if (item["source_system"], item["source_type"], item["source_id"]) in added_events:
                    item["added_by_author"] = True
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503, detail="보고서를 불러올 수 없습니다."
        ) from exc
    incident_id = content.pop("incident_id")
    final = content.pop("report_stage") == "final"
    incident = enrich_evidence(
        evidence, incident_id=incident_id, report_date=content.pop("report_date"), final=final, db=db,
    )
    if final and incident_id:
        content["incident_info"] = incident
    return content, evidence

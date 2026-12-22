"""Originals, revision lineage and evidence shared by both local servers."""

from fastapi import HTTPException
from sqlalchemy import text

from app.features.watch_demo.home import read_rejection_reason, read_revision_content

# Report numbers identify documents. Eligibility comes from the persisted original.
_ORIGINAL = """
    FROM wn_report r JOIN wn_report_revision v ON v.report_id=r.id
    WHERE v.revision_no=0 AND v.status='draft' AND v.source_type IN ('ai','system')
      AND ((r.kind='daily' AND v.report_stage IS NULL)
           OR (r.kind='incident' AND r.incident_id IS NOT NULL AND v.report_stage='final'))
"""


def eligible_drafts(db):
    return list(db.scalars(text("SELECT r.id " + _ORIGINAL + """
        AND r.created_by IS NULL AND v.created_by IS NULL
        AND NOT EXISTS (SELECT 1 FROM wn_report_revision n WHERE n.report_id=r.id AND n.revision_no>0)
    """)))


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


def has_analysis_input(db, revision_id):
    return bool(db.scalar(text("SELECT to_regclass('wn_report_demo.analysis_input')")) and db.scalar(text("""
        SELECT 1 FROM wn_report_demo.analysis_input WHERE revision_id=:revision AND input_no=1
    """), {"revision": revision_id}))


def copy_evidence(db, source_revision, target_revision):
    return db.execute(text("""
        INSERT INTO wn_report_evidence
            (id, revision_id, ref_label, source_system, source_type, source_id, source_revision,
             masked_excerpt, observed_at, retrieved_at)
        SELECT gen_random_uuid(), :target, ref_label, source_system, source_type, source_id, source_revision,
               masked_excerpt, observed_at, retrieved_at
        FROM wn_report_evidence WHERE revision_id=:source
    """), {"source": source_revision, "target": target_revision}).rowcount


def version_history(db, report_no, *, visible=None, include_all_sources=True):
    original = original_revision(db, report_no)
    versions = db.execute(text("""
        SELECT id, revision_no, title, status, created_at
        FROM wn_report_revision WHERE report_id=:report_id
        ORDER BY revision_no DESC
    """), {"report_id": original["report_id"]}).mappings().all()
    documents = []
    for metadata in versions:
        if visible is not None and metadata["revision_no"] not in visible:
            continue
        version = dict(metadata)
        if version["status"] == "rejected":
            version["rejection_reason"] = read_rejection_reason(db, version["id"])
        content, evidence = read_revision_content(db, version.pop("id"), include_all_sources=include_all_sources)
        documents.append({**version, **content, "evidence": evidence})
    return {"versions": documents}

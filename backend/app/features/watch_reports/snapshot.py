"""Fields frozen at submission and reused when exporting a finalized report."""

import json
from hashlib import sha256

from sqlalchemy import text


def valid_report_stage(kind, version):
    return ((kind == "daily" and version["report_stage"] is None)
            or (kind == "incident" and version["report_stage"] == "final"))


def approval_citations(db, revision_id):
    # Order and fields must stay identical to the original approval digest.
    return db.execute(text("""
        SELECT ref_label, source_system, source_type, source_id, source_revision, masked_excerpt
        FROM wn_report_evidence WHERE revision_id=:id ORDER BY ref_label
    """), {"id": revision_id}).mappings().all()


def approval_digest(version, citations):
    package = [version["title"], version["body_markdown"], version["appendix_markdown"], [dict(row) for row in citations]]
    return sha256(json.dumps(package, ensure_ascii=False, sort_keys=True).encode()).hexdigest()

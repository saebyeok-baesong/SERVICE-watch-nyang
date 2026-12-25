"""Offline transfer of the local WatchNyang fixtures. No accounts, tokens or live connections at startup."""

import argparse
import gzip
import json
import os
import re
from hashlib import sha256
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.features.watch_demo.home import verified_replay_ids
from app.features.watch_demo.log_events import log_dataset
from app.features.watch_reports.report_evidence import enrich
from app.features.watch_reports.snapshot import approval_citations, approval_digest
from local_demo.trial_target import (
    IMPORTED,
    TransferError,
    identity,
    record_trial,
    target_engine,
    trial_state,
    verify_target,
)

# 0008 widens the report number check. 0009 adds an independent OPS inbox.
# 0010 adds HTTP snapshots. Both OPS tables stay outside the trial archive and reset.
VERSION = "trial-v2"
COMPATIBLE_SCHEMA = ("0007_citation_errors", "0008_inf_reports", "0009_wn_alert_receipt", "0010_ops_daily_http")
# Fixed projections by table, in FK order. Data files never supply SQL identifiers.
TABLES = (
    "wn_log.sec_event_log", "wn_log.inf_service_event", "wn_log.inf_telemetry",
    "wn_log.incident", "wn_log.incident_history", "wn_log.incident_evidence",
    "wn_log.daily_lookup_run", "wn_log.daily_collection", "wn_log.daily_metric",
    "public.wn_report", "public.wn_report_revision", "public.wn_report_evidence",
    "public.wn_report_included_revision", "public.wn_approval_request", "public.wn_approval_step",
    "wn_reporting.analysis_input", "wn_reporting.analysis_attempt", "wn_reporting.saved_candidate",
    "wn_reporting.revision_edit", "wn_reporting.approval_resubmission",
    "wn_reporting.ai_report_input", "wn_reporting.ai_report_attempt",
)
ACTOR_FIELDS = {
    "public.wn_report": ("created_by",),
    "public.wn_report_revision": ("created_by", "deleted_by"),
    "public.wn_approval_request": ("requested_by",),
    "public.wn_approval_step": ("approver_id",),
    "wn_reporting.ai_report_attempt": ("requested_by",),
}
LOGINS = ("wn_security_test", "wn_infra_test", "wn_flow_demo_author", "wn_flow_demo_first", "wn_flow_demo_second")


def check_schema(conn):
    versions = conn.scalars(text("SELECT version_num FROM public.alembic_version")).all()
    if len(versions) != 1 or versions[0] not in COMPATIBLE_SCHEMA:
        raise TransferError(f"Expected migration in {COMPATIBLE_SCHEMA}")
    conn.execute(text("SET LOCAL TIME ZONE 'UTC'"))


def check_samples(conn):
    for table, condition in {
        "wn_log.incident": "environment <> 'demo'",
        "wn_log.inf_service_event": "payload->>'environment' IS DISTINCT FROM 'demo'",
        "wn_log.inf_telemetry": "data->>'environment' IS DISTINCT FROM 'demo'",
        "wn_log.daily_collection": "provider <> 'synthetic'",
        "public.wn_report_evidence": "source_system <> 'local_demo'",
        "public.wn_delivery_batch": "TRUE",
        "wn_log.daily_lookup_run": "status='running'",
        "wn_reporting.ai_report_attempt": "status='running'",
    }.items():
        if conn.scalar(text(f"SELECT EXISTS(SELECT FROM {table} WHERE {condition})")):
            raise TransferError(f"Unexpected non-demo or unfinished data in {table}")
    # Preserve a fingerprint of untagged snapshots from the pre-dataset era.
    # After import no newly unclassified AI input may be silently discarded.
    legacy = sha256()
    for raw, row_hash in conn.execute(text("""
        SELECT request_text, sha256(convert_to(to_jsonb(i)::text, 'UTF8'))
        FROM wn_reporting.ai_report_input i ORDER BY report_no
    """)):
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError) as exc:
            raise TransferError("Unrecognized AI input") from exc
        # Early local fixtures predate dataset tagging.
        if not isinstance(payload, dict) or payload.get("dataset", "demo") != "demo":
            raise TransferError("Unexpected non-demo AI input")
        if "dataset" not in payload:
            legacy.update(row_hash)
    legacy_count = conn.scalar(text("""
        SELECT count(*) FROM wn_log.sec_event_log WHERE payload->>'environment' IS DISTINCT FROM 'demo'
    """))
    try:
        if legacy_count == len(verified_replay_ids(conn)):
            return legacy.hexdigest()
    except RuntimeError as exc:
        raise TransferError("Unknown security data. Only the original replay fixture is allowed.") from exc
    raise TransferError("Unknown security data. Only the original replay fixture is allowed.")


def actor_ids(conn, *, lock=False):
    return dict(conn.execute(text("""
        SELECT login_id,id FROM public.users WHERE login_id=ANY(CAST(:names AS text[]))
            AND is_active AND deleted_at IS NULL AND deactivated_at IS NULL
    """ + (" FOR SHARE" if lock else "")), {"names": list(LOGINS)}).all())


def capture(conn):
    _, source_id = identity(conn)
    check_schema(conn)
    check_samples(conn)
    actors = {uid: name for name, uid in actor_ids(conn).items()}
    tables = {}
    used = {}
    for table in TABLES:
        # Keep PostgreSQL JSON as text. Neither numerics nor subsecond timestamps are rounded.
        rows = conn.scalars(text(f"SELECT to_jsonb(t)::text FROM {table} t ORDER BY 1")).all()
        tables[table] = rows
        if table in ACTOR_FIELDS:
            for row in rows:
                obj = json.loads(row)
                for key in ACTOR_FIELDS[table]:
                    uid = obj[key]
                    if uid is not None:
                        if uid not in actors:
                            raise TransferError(f"Account outside the demo allowlist in {table}")
                        used[str(uid)] = actors[uid]
    return {"version": VERSION, "source_cluster": source_id.split(":")[0], "actors": used, "tables": tables}


def write_archive(data, path):
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True).encode()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
        file.write(gzip.compress(raw, mtime=0))


def read_archive(path):
    with gzip.open(path, "rt", encoding="utf-8") as file:
        data = json.load(file)
    validate_layout(data)
    return data


def validate_layout(data):
    if (not isinstance(data, dict) or set(data) != {"version", "source_cluster", "tables", "actors"}
            or not isinstance(data["source_cluster"], str) or not re.fullmatch("[1-9][0-9]{0,19}", data["source_cluster"])
            or data["version"] != VERSION or not isinstance(data["actors"], dict)
            or not isinstance(data["tables"], dict) or set(data["tables"]) != set(TABLES)
            or not all(isinstance(rows, list) for rows in data["tables"].values())):
        raise TransferError("Unexpected archive layout")


def _mapped_rows(conn, table, rows, mapping):
    # PostgreSQL would silently ignore unknown fields or default missing fields to NULL.
    fields = set(conn.execute(text(f"SELECT * FROM {table} LIMIT 0")).keys())
    mapped = []
    for line in rows:
        obj = json.loads(line)
        if not isinstance(obj, dict) or set(obj) != fields:
            raise TransferError(f"Unexpected archive columns in {table}")
        if table in ACTOR_FIELDS:
            for key in ACTOR_FIELDS[table]:
                if obj[key] is not None:
                    if str(obj[key]) not in mapping:
                        raise TransferError(f"Missing account mapping in {table}")
                    obj[key] = mapping[str(obj[key])]
            line = json.dumps(obj, ensure_ascii=False)
        mapped.append(line)
    return "[" + ",".join(mapped) + "]"


def restore(conn, data, *, target, target_id):
    """Single transaction owned by caller. Only insert missing rows, compare every column."""
    validate_layout(data)
    binding = verify_target(conn, target, target_id, source_cluster=data["source_cluster"])
    check_schema(conn)
    conn.execute(text("LOCK TABLE " + ", ".join(TABLES) + " IN SHARE ROW EXCLUSIVE MODE"))
    state = trial_state(conn, binding)
    digest = sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    if state is None:
        if not any(data["tables"].values()):
            raise TransferError("Empty trial archive")
        for table in TABLES:
            if conn.scalar(text(f"SELECT EXISTS (SELECT FROM {table})")):
                raise TransferError(f"First trial import requires empty target table {table}")
    elif state["archive"] != digest:
        raise TransferError("Archive conflict with the active trial")
    legacy_inputs = check_samples(conn)
    if state and state.get("legacy_inputs") != legacy_inputs:
        raise TransferError("Unclassified AI input changed after trial import")
    accounts = actor_ids(conn, lock=True)
    names = data["actors"]
    if not set(names.values()) <= set(accounts) or len(set(names.values())) != len(names):
        raise TransferError("Create the required demo accounts first. No roles or passwords are imported.")
    mapping = {key: accounts[name] for key, name in names.items()}
    inserted = {}
    for table in TABLES:
        rows = data["tables"][table]
        if not rows:
            inserted[table] = 0
            continue
        params = {"rows": _mapped_rows(conn, table, rows, mapping)}
        source = f"SELECT * FROM jsonb_populate_recordset(NULL::{table}, CAST(:rows AS jsonb))"
        result = conn.execute(text(f"INSERT INTO {table} {source} ON CONFLICT DO NOTHING"), params)
        inserted[table] = result.rowcount
        if conn.scalar(text(f"SELECT EXISTS({source} EXCEPT ALL SELECT * FROM {table})"), params):
            raise TransferError(f"Data conflict in {table}. No rows replaced.")
    legacy_inputs = check_samples(conn)
    # PostgreSQL explicit serial values do not advance the sequence. RESTART is transactional.
    for table, column in (("sec_event_log", "id"), ("inf_telemetry", "telemetry_id")):
        if not inserted[f"wn_log.{table}"]:
            continue
        seq = f"wn_log.{table}_{column}_seq"
        ceiling = conn.scalar(text(f"SELECT max({column}) FROM wn_log.{table}"))
        if conn.scalar(text(f"SELECT last_value FROM {seq}")) <= ceiling:
            conn.execute(text(f"ALTER SEQUENCE {seq} RESTART WITH {int(ceiling) + 1}"))
    verified = verify_links(conn)
    if state is None:
        record_trial(conn, IMPORTED, {
            "target": binding, "archive": digest, "rows": sum(inserted.values()), "legacy_inputs": legacy_inputs,
        })
    return inserted, verified


def _verify_request(conn, version, request, citations):
    steps = conn.execute(text("""
        SELECT step_no, approver_id, decision, action FROM wn_approval_step
        WHERE request_id=:id ORDER BY step_no
    """), {"id": request["id"]}).mappings().all()
    status = request["status"]
    expected = {"pending": "approval_pending", "rejected": "rejected", "approved": "approved"}
    if (len(steps) not in (1, 2) or [s["step_no"] for s in steps] != list(range(1, len(steps) + 1))
            or any(s["approver_id"] == request["requested_by"] for s in steps)
            or (len(steps) == 2 and steps[0]["action"] != "next")
            or steps[-1]["decision"] != status or steps[-1]["action"] == "next"
            or version["status"] != expected.get(status) or version["deleted_yn"] != "N"):
        raise TransferError("Approval step or revision status mismatch")
    # The original system-generated task previews signed only the body. They never
    # represent approved documents. Keep their original bytes and report them separately.
    legacy = (version["revision_no"] == 0 and version["source_type"] == "system"
              and status in ("pending", "rejected") and not citations
              and version["report_stage"] in (None, "initial") and len(steps) == 1)
    digest = (sha256(version["body_markdown"].encode()).hexdigest()
              if legacy else approval_digest(version, citations))
    if request["hash_scope"] != "content_only" or digest != request["content_digest"]:
        raise TransferError("Approval content mismatch")
    return len(steps), legacy


def verify_links(conn):
    """Check the logical links that PostgreSQL foreign keys cannot check."""
    if log_dataset() != "demo":
        raise TransferError("Only the demo dataset can be verified")
    counts = {"reports": 0, "revisions": 0, "evidence": 0, "requests": 0, "steps": 0, "legacy_tasks": 0}
    reports = conn.execute(text("""
        SELECT id, report_date, incident_id FROM public.wn_report
    """)).mappings().all()
    for report in reports:
        counts["reports"] += 1
        versions = conn.execute(text("""
            SELECT id, revision_no, title, body_markdown, appendix_markdown, report_stage,
                   status, source_type, deleted_yn
            FROM public.wn_report_revision WHERE report_id=:id ORDER BY revision_no
        """), {"id": report["id"]}).mappings().all()
        if not versions or versions[0]["revision_no"] != 0:
            raise TransferError("Missing original revision")
        for version in versions:
            counts["revisions"] += 1
            citations = approval_citations(conn, version["id"])
            requests = conn.execute(text("""
                SELECT id, requested_by, status, content_digest, hash_scope
                FROM public.wn_approval_request WHERE revision_id=:id
            """), {"id": version["id"]}).mappings().all()
            if len(requests) != int(version["status"] in ("approval_pending", "approved", "rejected")):
                raise TransferError("Missing or unexpected approval request")
            if requests:
                steps, legacy = _verify_request(conn, version, requests[0], citations)
                counts["requests"] += 1
                counts["steps"] += steps
                if legacy:
                    counts["legacy_tasks"] += 1
                    continue
            # Use the same per-day and per-incident access scope as the report detail.
            refs = [dict(row) for row in citations]
            final = version["report_stage"] == "final"
            info = enrich(refs, incident_id=report["incident_id"], report_date=report["report_date"],
                          final=final, db=conn)
            if not refs or any(item["source_status"] != "available" for item in refs) or (final and not info):
                raise TransferError("Missing or out-of-scope report evidence")
            counts["evidence"] += len(refs)
    if conn.scalar(text("""
        SELECT EXISTS (
            SELECT FROM wn_reporting.approval_resubmission link
            JOIN wn_approval_request a ON a.id=link.request_id
            JOIN wn_approval_request prev ON prev.id=link.previous_request_id
            JOIN wn_report_revision v ON v.id=a.revision_id
            JOIN wn_report_revision old ON old.id=prev.revision_id
            WHERE v.report_id<>old.report_id OR v.revision_no<=old.revision_no
               OR prev.status<>'rejected' OR a.requested_by<>prev.requested_by
        )
    """)):
        raise TransferError("Invalid resubmission chain")
    if conn.scalar(text("""
        SELECT EXISTS (
            SELECT FROM wn_reporting.ai_report_attempt a
            JOIN wn_report_revision v ON v.id=a.revision_id
            JOIN wn_report r ON r.id=v.report_id
            WHERE a.status='succeeded' AND (r.report_no<>a.report_no OR v.revision_no<>0)
        )
    """)):
        raise TransferError("Analysis attempt does not match the original report")
    return counts


def local_source():
    url = make_url(settings.database_url)
    if (settings.app_env != "local" or url.host not in ("localhost", "127.0.0.1", "::1")
            or url.port != 55432 or url.database != "watchnyang_service" or url.query):
        raise TransferError("Only the local service database can be exported")
    return create_engine(url, hide_parameters=True, poolclass=NullPool, connect_args={
        "options": "-c default_transaction_read_only=on", "connect_timeout": 5,
    })


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("mode", choices=("export", "rehearse", "apply"))
    parser.add_argument("file", type=Path)
    parser.add_argument("--target", help="Approved service database name")
    parser.add_argument("--target-id", help="Approved PostgreSQL system_identifier:database_oid")
    args = parser.parse_args(argv)
    if args.mode == "export":
        db = local_source()
        with db.connect() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            if identity(conn)[0] != "watchnyang_service":
                raise TransferError("Unexpected source database")
            data = capture(conn)
            verified = verify_links(conn)
        write_archive(data, args.file)
        print("Exported", {k: len(v) for k, v in data["tables"].items()})
        print("Verified", verified)
        return
    db = target_engine(args.target, args.target_id)
    data = read_archive(args.file)
    with Session(db) as conn, conn.begin():
        counts, verified = restore(conn, data, target=args.target, target_id=args.target_id)
        if args.mode == "rehearse":
            second, verified_again = restore(conn, data, target=args.target, target_id=args.target_id)
            if any(second.values()) or verified_again != verified:
                raise TransferError("Second pass was not idempotent")
            conn.rollback()
    print(args.mode, counts)
    print("Verified", verified)


if __name__ == "__main__":
    try:
        main()
    except TransferError as exc:
        raise SystemExit(str(exc)) from None
    except (SQLAlchemyError, ValueError, TypeError, KeyError, OSError) as exc:
        raise SystemExit(f"Transfer stopped ({type(exc).__name__}). No source rows were changed.") from None

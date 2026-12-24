"""Bind offline maintenance to the actual PostgreSQL cluster and database."""

from hashlib import sha256

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

from app.audit.service import record_event
from app.core.config import settings

IMPORTED = "trial.imported"
RESET = "trial.reset"


class TransferError(ValueError):
    pass


def identity(conn):
    # Hostnames, port forwards and Docker addresses can alias the same server.
    try:
        return conn.execute(text("""
            SELECT current_database(), system_identifier::text || ':' || d.oid::text
            FROM pg_catalog.pg_control_system(), pg_catalog.pg_database d
            WHERE d.datname = current_database()
        """)).one()
    except SQLAlchemyError as exc:
        raise TransferError("Cannot verify PostgreSQL identity. Check pg_control_system() access.") from exc


def target_engine(target, target_id):
    url = make_url(settings.database_url)
    if (settings.watch_log_dataset != "demo" or not target or not target_id
            or url.database != target or url.get_backend_name() != "postgresql" or not url.host
            or (url.port == 55432 and url.host in ("localhost", "127.0.0.1", "::1"))):
        raise TransferError("Check demo dataset, target database and target ID. Local development is protected.")
    return create_engine(url, hide_parameters=True, poolclass=NullPool, connect_args={"connect_timeout": 5})


def verify_target(conn, target, target_id, *, source_cluster=None):
    if settings.watch_log_dataset != "demo":
        raise TransferError("Explicit WATCH_LOG_DATASET=demo required")
    actual_name, actual_id = identity(conn)
    if not target or not target_id or (actual_name, actual_id) != (target, target_id):
        raise TransferError("Connected PostgreSQL target differs from the approved target")
    if actual_id.split(":")[0] == source_cluster:
        raise TransferError("Refusing to write to the source PostgreSQL cluster")
    conn.execute(text("SET LOCAL search_path TO pg_catalog, public, pg_temp"))
    conn.execute(text("SET LOCAL lock_timeout = '5s'"))
    return sha256(f"{actual_id}/{actual_name}".encode()).hexdigest()


def trial_state(db, binding):
    # An audit record restored on another server is not valid there.
    row = db.execute(text("""
        SELECT event_name, payload->'meta' FROM audit.sec_audit_log
        WHERE category='audit' AND outcome='success' AND event_name IN (:start, :stop)
        ORDER BY seq DESC LIMIT 1
    """), {"start": IMPORTED, "stop": RESET}).first()
    if row is None:
        return None
    event, meta = row
    if event == RESET:
        raise TransferError("Trial already closed")
    if not isinstance(meta, dict) or meta.get("target") != binding or not meta.get("archive"):
        raise TransferError("Unrecognized trial target")
    return meta


def record_trial(db, event, meta):
    # Participate in the same transaction as the transfer/reset.
    record_event(db, event_name=event, category="audit", detail_meta=meta, commit=False)

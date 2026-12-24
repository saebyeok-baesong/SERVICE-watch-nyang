"""Inspect a trial by default. Reset only the exact reviewed snapshot after confirmation."""

import argparse
from hashlib import sha256

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from local_demo.transfer_demo import TABLES, check_samples, check_schema, verify_links
from local_demo.trial_target import (
    RESET,
    TransferError,
    record_trial,
    target_engine,
    trial_state,
    verify_target,
)


def _inventory(db, binding, archive):
    # Only fixed-width row digests leave PostgreSQL. A same-count edit invalidates approval.
    digest = sha256(f"trial-reset-v1/{binding}/{archive}".encode())
    counts = {}
    for table in TABLES:
        digest.update(table.encode())
        rows = db.scalars(text(f"""
            SELECT sha256(convert_to(to_jsonb(t)::text, 'UTF8')) FROM {table} AS t ORDER BY 1
        """))
        count = 0
        for row_hash in rows:
            digest.update(row_hash)
            count += 1
        counts[table] = count
    return counts, digest.hexdigest()


def reset_trial(db, *, target, target_id, apply=False, confirm=None):
    """Use one caller-owned transaction for checks, deletion, sequence reset and the audit entry."""
    if apply != bool(confirm):
        raise TransferError("Reset requires both --apply and the reviewed --confirm value")
    binding = verify_target(db, target, target_id)
    check_schema(db)
    if apply:
        db.execute(text("LOCK TABLE " + ", ".join(TABLES) + " IN ACCESS EXCLUSIVE MODE"))
    trial = trial_state(db, binding)
    if not trial:
        raise TransferError("No verified trial import on this target")
    if check_samples(db) != trial.get("legacy_inputs"):
        raise TransferError("Unclassified AI input changed after trial import")
    verify_links(db)
    counts, token = _inventory(db, binding, trial["archive"])
    if not apply:
        return counts, token
    if token != confirm:
        raise TransferError("Confirmation does not match. Review the current trial data again.")
    # Do not cascade into delivery, identity, audit, OPS or future dependent tables.
    if db.scalar(text("""
        WITH allowed AS (SELECT unnest(CAST(:tables AS regclass[])) AS oid)
        SELECT EXISTS (
            SELECT FROM pg_catalog.pg_constraint
            WHERE contype='f' AND confrelid IN (SELECT oid FROM allowed)
              AND conrelid NOT IN (SELECT oid FROM allowed) AND confdeltype IN ('c','n','d')
        )
    """), {"tables": list(TABLES)}):
        raise TransferError("Unexpected external cascading dependency")
    for table in reversed(TABLES):
        result = db.execute(text(f"DELETE FROM {table}"))
        if result.rowcount != counts[table]:
            raise TransferError(f"Unexpected number of deleted rows in {table}")
    for table in TABLES:
        if db.scalar(text(f"SELECT EXISTS (SELECT FROM {table})")):
            raise TransferError(f"Trial rows remain in {table}")
    db.execute(text("ALTER SEQUENCE wn_log.sec_event_log_id_seq RESTART"))
    db.execute(text("ALTER SEQUENCE wn_log.inf_telemetry_telemetry_id_seq RESTART"))
    record_trial(db, RESET, {"target": binding, "rows": sum(counts.values()), "review": token})
    return counts, token


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--target", required=True)
    parser.add_argument("--target-id", required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--confirm")
    args = parser.parse_args(argv)
    engine = target_engine(args.target, args.target_id)
    with Session(engine) as db, db.begin():
        if not args.apply:
            db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        counts, token = reset_trial(db, **vars(args))
    print("Reset completed" if args.apply else "Read-only preview", args.target)
    for table, count in counts.items():
        print(table, count)
    print("Total", sum(counts.values()))
    if not args.apply:
        print("Confirmation", token)


if __name__ == "__main__":
    try:
        main()
    except TransferError as exc:
        raise SystemExit(str(exc)) from None
    except (SQLAlchemyError, ValueError, TypeError, OSError) as exc:
        raise SystemExit(f"Trial reset stopped ({type(exc).__name__}). Verify the database state.") from None

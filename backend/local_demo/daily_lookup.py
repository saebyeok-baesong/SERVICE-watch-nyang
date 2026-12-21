"""Record one lookup of the local reporting snapshots for the preceding KST day."""

from datetime import date, datetime, timedelta

from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

from app.features.watch_demo.home import (
    DAILY_LOOKUP_TIME,
    HOME_COLLECTIONS,
    KST,
    local_service_db_url,
)


def run_lookup(engine, report_day: date) -> str:
    params = {"day": report_day, "lock_day": report_day.toordinal()}
    with engine.connect() as conn:
        # Keep the lock on this dedicated connection while committing each state.
        with conn.begin():
            if not conn.scalar(text("SELECT pg_try_advisory_lock(57104, :lock_day)"), params):
                return "running"
            inserted = conn.scalar(text("""
                INSERT INTO wn_log_demo.daily_lookup_run (report_date, status, started_at)
                VALUES (:day, 'running', clock_timestamp())
                ON CONFLICT (report_date) DO UPDATE SET
                    status = 'running', started_at = excluded.started_at, finished_at = NULL
                WHERE wn_log_demo.daily_lookup_run.status <> 'complete'
                RETURNING report_date
            """), params)
            if inserted is None:
                return "complete"
        try:
            with conn.begin():
                rows = conn.execute(HOME_COLLECTIONS, params).mappings().all()
                status = "complete" if all(row["status"] == "complete" for row in rows) else "check"
        except SQLAlchemyError:
            status = "failed"
        with conn.begin():
            conn.execute(text("""
                UPDATE wn_log_demo.daily_lookup_run
                SET status = :status, finished_at = clock_timestamp()
                WHERE report_date = :day
            """), {"day": report_day, "status": status})
        return status


def main():
    now = datetime.now(KST)
    if now.time() < DAILY_LOOKUP_TIME:
        raise SystemExit("전일 데이터는 오전 8:30(KST) 이후 조회합니다.")
    report_day = now.date() - timedelta(days=1)
    engine = create_engine(
        local_service_db_url().set(database="watchnyang_source_local"),
        poolclass=NullPool, connect_args={"connect_timeout": 3},
    )
    try:
        status = run_lookup(engine, report_day)
        print(f"{report_day} 로컬 조회 상태 = {status}")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()

"""Collect the preceding KST day from a dedicated worker, never at API startup."""

import argparse
from datetime import datetime, time, timedelta
from time import sleep

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.core.database import engine
from app.core.exceptions import AppError
from app.features.ops.client import get_client, invalid_response
from app.features.ops.models import Metrics
from app.features.watch_demo.home import KST
from app.features.watch_demo.log_events import log_dataset
from app.features.watch_reports.report_inputs import daily_window

DUE = time(0, 10)


def stored_metrics(db, day):
    data = db.scalar(text("SELECT summary FROM wn_log.daily_http_summary WHERE report_date=:day"), {"day": day})
    return Metrics.model_validate(data) if data is not None else None


def daily_metrics(day, client, *, saved: Metrics | None = None) -> Metrics:
    """Validate the exact same KST window for the worker and the read-only dashboard."""
    start, end, _ = daily_window(day)
    metrics = saved if saved is not None else client.metrics(start, end, 3600)
    if metrics.expired or (metrics.start, metrics.end, metrics.step_sec) != (start, end, 3600):
        raise invalid_response()
    return metrics


def collect(db, now, client):
    now = now.astimezone(KST)
    if now.time() < DUE:
        return "scheduled"
    day = now.date() - timedelta(days=1)
    if not db.scalar(text("SELECT pg_try_advisory_xact_lock(57107, :day)"), {"day": day.toordinal()}):
        return "running"
    if stored_metrics(db, day) is not None:
        return "existing"
    metrics = daily_metrics(day, client)
    db.execute(text("""
        INSERT INTO wn_log.daily_http_summary (report_date, summary)
        VALUES (:day, CAST(:data AS jsonb)) ON CONFLICT (report_date) DO NOTHING
    """), {"day": day, "data": metrics.model_dump_json()})
    return "saved"


def main(argv=None):
    parser = argparse.ArgumentParser(description="통합 API 전날 HTTP 지표 저장 (00:10 KST)")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--once", action="store_true")
    mode.add_argument("--watch", action="store_true")
    args = parser.parse_args(argv)
    if log_dataset() != "production":
        parser.error("시범 데이터 환경에서는 운영 지표를 수집하지 않습니다.")
    if not settings.ops_api_fullstack_token.get_secret_value().strip():
        parser.error("OPS_API_FULLSTACK_TOKEN 설정이 필요합니다.")
    while True:
        now = datetime.now(KST)
        try:
            with engine.begin() as db:
                status = collect(db, now, get_client())
        except (AppError, SQLAlchemyError, ValueError) as error:
            print(f"{now.isoformat()} · {getattr(error, 'code', 'OPS_STORAGE_ERROR')}", flush=True)
            if args.once:
                return 1
            sleep(60)
            continue
        print(f"{now.isoformat()} · {status}", flush=True)
        if args.once:
            return 0
        due = datetime.combine(now.date(), DUE, KST)
        if now >= due:
            due += timedelta(days=1)
        sleep(max(0, (due - datetime.now(KST)).total_seconds()))


if __name__ == "__main__":
    raise SystemExit(main())

"""Collect yesterday's local logs and schedule one AI draft from the verified sample."""

import argparse
from collections import Counter
from datetime import datetime, time, timedelta
from time import sleep

from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

from app.features.watch_demo.home import DAILY_LOOKUP_TIME, KST, local_service_db_url
from local_demo.ai_report import SampleUnavailable, install, run_report
from local_demo.daily_lookup import run_lookup
from local_demo.manage import demo_id

SERVICE = "maemusae-api"
CATEGORIES = ("infrastructure", "security", "application", "audit")
COLLECTION_NOTE = "로컬 일일보고서 로그 조회"
ATTEMPT_LIMIT = 3
RETRY_DELAY = timedelta(minutes=1)


def report_window(now):
    now = now.astimezone(KST)
    cutoff = datetime.combine(now.date(), DAILY_LOOKUP_TIME, KST)
    if now < cutoff:
        return None
    end = datetime.combine(now.date(), time.min, KST)
    return end - timedelta(days=1), end, cutoff


def read_logs(db, start, end, cutoff):
    params = {"start": start, "end": end, "cutoff": cutoff, "service": SERVICE}
    rows = [dict(row) for row in db.execute(text("""
        SELECT event_id, timestamp AS occurred_at, observed_at AS received_at,
               category, event_name, level, summary, 'event' AS source_type,
               COALESCE(attributes->'http'->>'status_code', attributes->>'http_status_code') AS http_status
        FROM wn_log_demo.event
        WHERE environment='demo' AND service=:service
          AND timestamp>=:start AND timestamp<:end AND observed_at<=:cutoff
    """), params).mappings()]
    if db.scalar(text("SELECT to_regclass('public.sec_event_log')")) is not None:
        known = {row["event_id"] for row in rows}
        rows.extend(
            dict(row) for row in db.execute(text("""
                SELECT event_id, occurred_at, received_at, 'security' AS category, event_name,
                       level, NULL AS summary, 'security_event' AS source_type, NULL AS http_status
                FROM public.sec_event_log
                WHERE service_id=:service AND occurred_at>=:start AND occurred_at<:end
                  AND received_at<=:cutoff
            """), params).mappings() if row["event_id"] not in known
        )
    return sorted(rows, key=lambda row: (row["occurred_at"], row["event_id"]))


def record_collections(db, start, end, now, logs):
    counts = Counter(row["category"] for row in logs)
    # Count completed requests with an actual HTTP status, not alert or exception rows.
    statuses = [
        row["http_status"] for row in logs
        if row["category"] == "application" and row["event_name"] == "http.request_completed"
        and row["http_status"] and len(row["http_status"]) == 3 and row["http_status"].isdigit()
    ]
    errors = sum(500 <= int(status) <= 599 for status in statuses)
    login_failures = sum(
        row["category"] == "application" and row["event_name"] == "auth.login_failed" for row in logs
    )
    for category in CATEGORIES:
        cid = db.scalar(text("""
            INSERT INTO wn_log_demo.daily_collection
                (id, report_date, category, service, period_start, period_end, status,
                 last_received_at, collected_at, provider, note)
            VALUES (:id, :day, :category, :service, :start, :end, :status, :last, :now, 'synthetic', :note)
            ON CONFLICT (report_date, category, service) DO UPDATE
            SET status=excluded.status, last_received_at=excluded.last_received_at, collected_at=excluded.collected_at
            WHERE wn_log_demo.daily_collection.note=excluded.note
            RETURNING id
        """), {
            "id": demo_id(f"daily-lookup:{start.date()}:{category}"), "day": start.date(),
            "category": category, "service": SERVICE, "start": start, "end": end,
            "status": "complete" if counts[category] else "unknown", "now": now, "note": COLLECTION_NOTE,
            "last": max((row["received_at"] for row in logs if row["category"] == category), default=None),
        })
        if cid is None:
            continue
        metrics = [("event_count", counts[category], "건", None, None, "조회된 영역별 로그 행 수")]
        if category == "application":
            metrics.extend([
                ("request_count", len(statuses), "건", None, None, "HTTP 상태가 기록된 완료 요청"),
                ("http_5xx_rate", 100 * errors / len(statuses) if statuses else None, "%",
                 errors if statuses else None, len(statuses) or None, "5xx 응답 ÷ HTTP 완료 요청"),
                ("login_failure_count", login_failures, "건", None, None, "서비스 로그인 실패 이벤트"),
            ])
        for name, value, unit, numerator, denominator, method in metrics:
            db.execute(text("""
                INSERT INTO wn_log_demo.daily_metric
                    (id, collection_id, metric_name, value, unit, status, numerator, denominator, method, generated_at)
                VALUES (:id, :collection, :name, :value, :unit, :status, :numerator, :denominator, :method, :now)
                ON CONFLICT (collection_id, metric_name) DO UPDATE SET value=excluded.value, status=excluded.status,
                    numerator=excluded.numerator, denominator=excluded.denominator, generated_at=excluded.generated_at
            """), {
                "id": demo_id(f"{cid}:{name}"), "collection": cid, "name": name, "value": value,
                "unit": unit, "status": "available" if value is not None else "unavailable",
                "numerator": numerator, "denominator": denominator, "method": method, "now": now,
            })
    return counts


def run_daily(reports, source, now):
    bounds = report_window(now)
    if not bounds:
        return "scheduled", None
    start, end, cutoff = bounds
    day = start.date()
    number = f"RPT-D-{day:%Y%m%d}"
    with reports.connect() as db:
        existing, captured = db.execute(text("""
            SELECT EXISTS (SELECT 1 FROM wn_report WHERE report_date=:day),
                   EXISTS (SELECT 1 FROM wn_report_demo.ai_report_input WHERE report_no=:number)
        """), {"day": day, "number": number}).one()
    if existing:
        return "existing", number
    if not captured:
        with source.begin() as db:
            logs = read_logs(db, start, end, cutoff)
            counts = record_collections(db, start, end, now, logs)
        status = run_lookup(source, day)
        if status != "complete":
            return status, number
        if not all(counts[category] for category in ("infrastructure", "security")):
            return "check", number
    try:
        status, _ = run_report(
            reports, source, number, now=now,
            retry_limit=ATTEMPT_LIMIT, retry_delay=RETRY_DELAY,
        )
    except SampleUnavailable:
        return "check", number
    return status, number


def next_run_at(now, status, *, finished_at=None):
    cutoff = datetime.combine(now.date(), DAILY_LOOKUP_TIME, KST)
    if now >= cutoff:
        cutoff += timedelta(days=1)
    if status in ("failed", "running", "retry_wait"):
        return min(cutoff, (finished_at or now) + RETRY_DELAY)
    return cutoff


def main():
    parser = argparse.ArgumentParser(description="Generate a local daily report after 08:30 KST")
    parser.add_argument("--watch", action="store_true", help="Run at the daily KST cutoff while this process is running")
    args = parser.parse_args()
    url = local_service_db_url()
    reports = create_engine(url, poolclass=NullPool, connect_args={"connect_timeout": 3})
    source = create_engine(
        url.set(database="watchnyang_source_local"), poolclass=NullPool, connect_args={"connect_timeout": 3}
    )
    try:
        installed = False
        while True:
            now = datetime.now(KST)
            try:
                if not installed:
                    install(reports)
                    installed = True
                status, number = run_daily(reports, source, now)
                print(f"{now:%Y-%m-%d %H:%M:%S} KST · {number or '전일 조회'} · {status}", flush=True)
            except SQLAlchemyError:
                if not args.watch:
                    raise
                print("로컬 일일보고서 DB 작업에 실패했습니다. 60초 뒤 다시 시도합니다.", flush=True)
                sleep(60)
                continue
            if not args.watch:
                break
            next_run = next_run_at(now, status, finished_at=datetime.now(KST))
            print(f"다음 실행 {next_run:%Y-%m-%d %H:%M:%S} KST", flush=True)
            while (remaining := (next_run - datetime.now(KST)).total_seconds()) > 0:
                sleep(min(remaining, 60))
    finally:
        source.dispose()
        reports.dispose()


if __name__ == "__main__":
    main()

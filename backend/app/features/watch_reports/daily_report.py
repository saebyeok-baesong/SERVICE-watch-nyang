"""Collect the previous KST day from wn_log and create one draft using a frozen input."""

from collections import Counter
from datetime import datetime, timedelta
from time import sleep
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.features.ops.collection import collect_events
from app.features.ops.daily import stored_metrics
from app.features.watch_demo.home import DAILY_LOOKUP_TIME, HOME_COLLECTIONS, KST
from app.features.watch_demo.log_events import log_dataset
from app.features.watch_reports import ai_report, daily_ai
from app.features.watch_reports.report_inputs import SERVICE, daily_window, read_logs

CATEGORIES = ("infrastructure", "security", "application", "audit")
COLLECTION_NOTE = "로컬 일일보고서 로그 조회"
ATTEMPT_LIMIT = 3
RETRY_DELAY = timedelta(minutes=1)


def report_window(now):
    now = now.astimezone(KST)
    cutoff = datetime.combine(now.date(), DAILY_LOOKUP_TIME, KST)
    if now < cutoff:
        return None
    return daily_window(now.date() - timedelta(days=1))


def record_collections(db, start, end, now, logs, counts, *, ops_complete, http):
    demo = log_dataset() == "demo"
    # Count completed requests with an actual HTTP status, not alert or exception rows.
    statuses = [
        row["http_status"] for row in logs
        if row["category"] == "application" and row["event_name"] == "http.request_completed"
        and row["http_status"] and len(row["http_status"]) == 3
        and row["http_status"][0] in "12345" and row["http_status"].isdecimal()
    ]
    errors = sum(500 <= int(status) <= 599 for status in statuses)
    login_failures = sum(
        row["category"] == "application" and row["event_name"] == "auth.login_failed" for row in logs
    )
    for category in CATEGORIES:
        cid = db.scalar(text("""
            INSERT INTO wn_log.daily_collection
                (id, report_date, category, service, period_start, period_end, status,
                 record_count, last_received_at, collected_at, provider, note)
            VALUES (:id, :day, :category, :service, :start, :end, :status, :count, :last, :now, :provider, :note)
            ON CONFLICT (report_date, category, service) DO UPDATE
            SET status=excluded.status, record_count=excluded.record_count,
                last_received_at=excluded.last_received_at, collected_at=excluded.collected_at
            WHERE wn_log.daily_collection.note=excluded.note AND wn_log.daily_collection.provider=excluded.provider
            RETURNING id
        """), {
            "id": uuid4(), "day": start.date(),
            "category": category, "service": SERVICE, "start": start, "end": end,
            "status": "complete" if ops_complete or counts[category] else "unknown",
            "count": counts[category],
            "now": now, "provider": "synthetic" if demo else "service",
            "note": COLLECTION_NOTE if demo else "서비스 일일보고서 로그 조회",
            "last": max((row["received_at"] for row in logs if row["category"] == category), default=None),
        })
        if cid is None:
            continue
        metrics = [("event_count", counts[category], "건", None, None, "조회된 영역별 로그 행 수")]
        if category == "application" and http is not None:
            total = http.total
            metrics.extend([
                ("request_count", total.requests, "건", None, None, "OPS HTTP 요청 수"),
                ("http_5xx_count", total.server_errors, "건", None, None, "OPS HTTP 5xx 응답 수"),
                ("http_5xx_rate", None if total.error_rate is None else total.error_rate * 100,
                 "%", total.server_errors, total.requests or None, "OPS HTTP 5xx 응답 ÷ 전체 요청"),
                ("login_failure_count", http.login_failures, "건", None, None, "POST /api/auth/login 401"),
            ])
        elif category == "application":
            metrics.extend([
                ("request_count", len(statuses), "건", None, None, "HTTP 상태가 기록된 완료 요청"),
                ("http_5xx_rate", 100 * errors / len(statuses) if statuses else None, "%",
                 errors if statuses else None, len(statuses) or None, "5xx 응답 ÷ HTTP 완료 요청"),
                ("login_failure_count", login_failures, "건", None, None, "서비스 로그인 실패 이벤트"),
            ])
        for name, value, unit, numerator, denominator, method in metrics:
            db.execute(text("""
                INSERT INTO wn_log.daily_metric
                    (id, collection_id, metric_name, value, unit, status, numerator, denominator, method, generated_at)
                VALUES (:id, :collection, :name, :value, :unit, :status, :numerator, :denominator, :method, :now)
                ON CONFLICT (collection_id, metric_name) DO UPDATE SET value=excluded.value, status=excluded.status,
                    numerator=excluded.numerator, denominator=excluded.denominator, generated_at=excluded.generated_at,
                    method=excluded.method
            """), {
                "id": uuid4(), "collection": cid, "name": name, "value": value,
                "unit": unit, "status": "available" if value is not None else "unavailable",
                "numerator": numerator, "denominator": denominator, "method": method, "now": now,
            })


def _claim_lookup(db, params):
    # Never take over a lookup owned by the other dataset. Previously completed
    # collections (including imports) must not be rewritten on restart.
    if db.scalar(text("""
        SELECT EXISTS (
            SELECT 1 FROM wn_log.daily_collection
            WHERE report_date=:day AND service=:service
              AND ((provider='synthetic') <> (:dataset='demo'))
        )
    """), params):
        return "check"
    claimed = db.scalar(text("""
        INSERT INTO wn_log.daily_lookup_run (report_date, status, started_at)
        VALUES (:day, 'running', clock_timestamp())
        ON CONFLICT (report_date) DO UPDATE
        SET status='running', started_at=excluded.started_at, finished_at=NULL
        WHERE wn_log.daily_lookup_run.status <> 'complete'
        RETURNING report_date
    """), params)
    return "claimed" if claimed else "complete"


def _finish_lookup(db, day, status):
    db.execute(text("""
        UPDATE wn_log.daily_lookup_run SET status=:status, finished_at=clock_timestamp()
        WHERE report_date=:day AND status='running'
    """), {"day": day, "status": status})


def _report_metrics(db, params, use_ops):
    # Empty categories have no log UUID to cite. Preserve the actual aggregate UUID instead.
    return db.execute(text("""
        SELECT c.category, m.id, m.metric_name, m.value, m.unit, m.numerator, m.denominator
        FROM wn_log.daily_metric m JOIN wn_log.daily_collection c ON c.id=m.collection_id
        WHERE c.report_date=:day AND c.service=:service AND m.status='available'
          AND ((c.provider='synthetic') = (:dataset='demo'))
          AND (
            (:use_ops AND c.provider='service' AND c.category='application'
              AND m.metric_name IN ('request_count','http_5xx_count','http_5xx_rate','login_failure_count'))
            OR (c.category IN ('security','infrastructure') AND c.status='complete'
              AND m.metric_name='event_count' AND m.value=0 AND c.record_count=0)
          )
        ORDER BY m.metric_name, c.category
    """), {**params, "use_ops": use_ops}).mappings().all()


def _collect_input(db, number, bounds, now):
    start, end, cutoff = bounds
    day = start.date()
    params = {"day": day, "service": SERVICE, "dataset": log_dataset()}
    with db.begin():
        claim = _claim_lookup(db, params)
    if claim == "check":
        return None
    try:
        with db.begin():
            use_ops = params["dataset"] == "production" and bool(settings.ops_api_fullstack_token.get_secret_value())
            http = None
            collected = None
            if use_ops and claim == "claimed":
                http = stored_metrics(db, day)
                if http is None:
                    raise RuntimeError("OPS_DAILY_METRICS_MISSING")
                collected = collect_events(db, start, end, cutoff)
            logs = read_logs(db, start, end, cutoff)
            # A conflicting stored ID must not silently turn an incoming event into a zero.
            if collected is not None and not collected.issubset((r["category"], r["event_id"]) for r in logs):
                raise RuntimeError("OPS_EVENT_NOT_STORED")
            counts = Counter(row["category"] for row in logs)
            if claim == "claimed":
                record_collections(db, start, end, now, logs, counts, ops_complete=collected is not None, http=http)
            targets = {row["target"]: row for row in db.execute(HOME_COLLECTIONS, params).mappings()}
            ready = all(
                targets[area]["status"] == "complete" and targets[area]["count"] == counts[area]
                for area in ("security", "infrastructure")
            )
            if claim == "claimed":
                _finish_lookup(db, day, "complete" if ready else "check")
            if not ready:
                return None
            # Commit aggregates and the exact analysis input together, before calling the model.
            metrics = _report_metrics(db, params, use_ops)
            return ai_report.save_input(db, daily_ai.capture(number, day, logs, metrics))
    except (SQLAlchemyError, ValueError, RuntimeError):
        if claim == "claimed" and not db.invalidated:
            with db.begin():
                _finish_lookup(db, day, "failed")
        raise


def _prepare(db, number, bounds, now):
    day = bounds[0].date()
    with db.begin():
        if db.scalar(text("SELECT 1 FROM wn_report WHERE report_date=:day OR report_no=:number"),
                     {"day": day, "number": number}):
            return "existing", None, None
        snapshot = ai_report.stored_input(db, number)
    if snapshot is None:
        # Also coordinate with any independent lookup of this day.
        lock = {"day": day.toordinal()}
        with db.begin():
            if not db.scalar(text("SELECT pg_try_advisory_lock(57104, :day)"), lock):
                return "running", None, None
        try:
            snapshot = _collect_input(db, number, bounds, now)
        finally:
            if not db.invalidated:
                with db.begin():
                    db.execute(text("SELECT pg_advisory_unlock(57104, :day)"), lock)
    if snapshot is None or not daily_ai.matches(snapshot, day):
        return "check", None, None
    with db.begin():
        return ai_report.start_attempt(db, snapshot, None, retry_limit=ATTEMPT_LIMIT, retry_delay=RETRY_DELAY)


def run_daily(reports, now):
    bounds = report_window(now)
    if not bounds:
        return "scheduled", None
    number = f"RPT-D-{bounds[0]:%Y%m%d}"
    status, _ = ai_report.generate(reports, number, lambda db: _prepare(db, number, bounds, now))
    return status, number


def next_run_at(now, status, *, finished_at=None):
    now = now.astimezone(KST)
    cutoff = datetime.combine(now.date(), DAILY_LOOKUP_TIME, KST)
    if now >= cutoff:
        cutoff += timedelta(days=1)
    if status in ("failed", "running", "retry_wait"):
        return min(cutoff, (finished_at or now) + RETRY_DELAY)
    return cutoff


def run_scheduler(reports, *, watch, clock=lambda: datetime.now(KST), wait=sleep):
    """Run in a separate process. A restart after cutoff checks the due day once."""
    failures = 0
    while True:
        now = clock().astimezone(KST)
        try:
            status, number = run_daily(reports, now)
        except (SQLAlchemyError, ValueError, RuntimeError):
            # Do not print SQL, connection details or input rows to worker logs.
            status, number = "failed", None
        print(f"{now:%Y-%m-%d %H:%M:%S} KST · {number or '전일 조회'} · {status}", flush=True)
        if not watch:
            if status not in ("failed", "retry_wait"):
                return 0 if status in ("scheduled", "created", "existing", "running") else 1
            failures += 1
            if failures >= ATTEMPT_LIMIT:
                return 1
        finished = clock().astimezone(KST)
        next_run = next_run_at(now, status, finished_at=finished)
        if not watch and next_run.date() != now.date():
            return 1
        print(f"다음 실행 {next_run:%Y-%m-%d %H:%M:%S} KST", flush=True)
        while (remaining := (next_run - clock().astimezone(KST)).total_seconds()) > 0:
            wait(min(remaining, 60))

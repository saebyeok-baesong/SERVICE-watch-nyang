from datetime import date

from app.features.watch import seed_login_failures
from app.features.watch.log_source import AuditTableSource, kst_day_range
from app.features.watch.login_failures import login_failure_summary


def test_kst_day_is_previous_15z_to_15z():
    start, end = kst_day_range(date(2026, 12, 11))
    assert start.isoformat() == "2026-12-10T15:00:00+00:00"
    assert end.isoformat() == "2026-12-11T15:00:00+00:00"


def test_seed_is_idempotent(db):
    assert seed_login_failures.run(db) > 0
    assert seed_login_failures.run(db) == 0  # 두 번째는 건너뜀


def test_brute_force_is_counted_per_account_with_policy_threshold(db):
    seed_login_failures.run(db)
    s = login_failure_summary(AuditTableSource(db), date(2026, 12, 11))
    assert s["total"] == len(s["evidence"]["all"]) > 24  # 숫자마다 근거 event_id가 있다
    assert s["locked"] == 3 and len(s["evidence"]["locked"]) == 3

    # 계정별 5회/5분: 한 계정(member3)만 걸린다. 나머지 8개 계정은 2~3회라 임계 미만
    assert len(s["brute_force"]) == 1
    b = s["brute_force"][0]
    assert b["count"] >= 5 and b["locked"] is True
    assert b["repeat_candidate"] is False  # 1시간 10회에는 못 미침
    assert set(b["evidence"]) <= set(s["evidence"]["all"])
    assert s["policy"]["password_brute_force"]["parsed"]["threshold"]["window_seconds"] == 300


def test_stuffing_needs_ten_accounts_and_reports_near_miss(db):
    seed_login_failures.run(db)
    # 12/11: 한 IP가 9개 계정 → 임계(10) 직전이라 '근접'으로만 나오고 스터핑은 아님
    s11 = login_failure_summary(AuditTableSource(db), date(2026, 12, 11))
    assert s11["stuffing"] == []
    assert len(s11["stuffing_near"]) == 1 and s11["stuffing_near"][0]["distinct_accounts"] == 9

    # 12/12: 한 IP가 12개 계정을 8분 안에 → 스터핑
    s12 = login_failure_summary(AuditTableSource(db), date(2026, 12, 12))
    assert len(s12["stuffing"]) == 1
    hit = s12["stuffing"][0]
    assert hit["distinct_accounts"] == 12 and set(hit["evidence"]) <= set(s12["evidence"]["all"])
    assert s12["brute_force"] == []  # 계정마다 1회라 무차별 대입 아님


class FakeSource:
    """로그를 읽는 곳이 바뀌어도 집계가 그대로 도는지 보는 가짜 입구 (DB 없이)"""

    def __init__(self, by_day):
        self._by_day = by_day

    def login_failures(self, day):
        return self._by_day.get(day, [])


def test_summary_works_with_any_source_without_db():
    from datetime import UTC, datetime, timedelta

    from app.features.watch.log_source import LoginFailure

    t0 = datetime(2026, 12, 11, 2, 0, tzinfo=UTC)
    rows = [LoginFailure(f"e{i}", t0 + timedelta(seconds=30 * i), "login_v1_a", "ip_v1_x", "INVALID_CREDENTIALS") for i in range(5)]
    s = login_failure_summary(FakeSource({date(2026, 12, 11): rows}), date(2026, 12, 11))
    assert s["total"] == 5 and s["prev_total"] == 0
    assert len(s["brute_force"]) == 1 and s["brute_force"][0]["count"] == 5
    assert s["brute_force"][0]["evidence"] == ["e0", "e1", "e2", "e3", "e4"]

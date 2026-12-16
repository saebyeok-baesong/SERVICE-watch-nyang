"""로그인 실패 집계 (일일 보고서 '보안 이벤트' 항목의 재료).

보안 팀의 audit.sec_audit_log를 읽기만 합니다. 한국 날짜(KST) 00:00~24:00 기준으로 자르고,
숫자마다 근거 event_id를 함께 돌려줍니다(근거 없는 숫자는 만들지 않음).

두 가지로 나눠 셉니다. 기준값은 정책 파일(policy/attack_policy.json)에서 읽고 코드에는 숫자를 넣지 않습니다.
- 비밀번호 무차별 대입: 계정별(아이디 지문별) 실패 횟수 / 윈도우
- 크리덴셜 스터핑: IP별 서로 다른 계정 수 / 윈도우
"""

from collections import Counter, defaultdict
from datetime import date, timedelta

from app.features.watch.log_source import KST, LoginFailure, LoginFailureSource
from app.features.watch.policy import get_rule

# 비밀번호를 맞춰 본 것이 아닌 실패(탈퇴·비활성 계정)는 무차별 대입으로 세지 않는다
NOT_GUESSING = {"WITHDRAWN_USER", "INACTIVE_USER"}


def _windows(items: list[LoginFailure], window: timedelta):
    """시각순 목록에서 window 안에 든 연속 구간을 하나씩 낸다 (오른쪽 끝 기준)"""
    lo = 0
    for hi in range(len(items)):
        while items[hi].occurred_at - items[lo].occurred_at > window:
            lo += 1
        yield items[lo : hi + 1]


def brute_force_by_account(rows: list[LoginFailure]) -> list[dict]:
    """계정별 실패가 윈도우 안에 임계 횟수 이상이면 '무차별 대입'. 같은 계정은 가장 심한 구간 하나만 낸다"""
    rule = get_rule("password_brute_force")["parsed"]
    need = rule["threshold"]["count"]
    window = timedelta(seconds=rule["threshold"]["window_seconds"])
    repeat = rule["on_repeat"]
    by_login: dict[str, list[LoginFailure]] = defaultdict(list)
    for r in rows:
        ref = r.login_ref
        if ref and r.error_code not in NOT_GUESSING:
            by_login[ref].append(r)
    found = []
    for ref, items in by_login.items():
        best = max(_windows(items, window), key=len, default=[])
        if len(best) < need:
            continue
        repeat_best = max(_windows(items, timedelta(seconds=repeat["window_seconds"])), key=len)
        found.append(
            {
                "login_ref": ref,
                "count": len(best),
                "first_at": best[0].occurred_at,
                "last_at": best[-1].occurred_at,
                "ips": len({b.ip_ref for b in best if b.ip_ref}),
                "locked": any(b.error_code == "ACCOUNT_LOCKED" for b in items),
                # 정책상 '반복 시' 조치(24시간 정지) 대상인지. 코드에는 이 조치가 없어 실제로 적용되지 않았다
                "repeat_candidate": len(repeat_best) >= repeat["count"],
                "evidence": [b.event_id for b in best],
            }
        )
    return sorted(found, key=lambda f: -f["count"])


def stuffing_by_ip(rows: list[LoginFailure]) -> tuple[list[dict], list[dict]]:
    """IP별 서로 다른 계정 수가 윈도우 안에 임계 이상이면 '스터핑'. 임계 직전(근접)인 IP도 따로 돌려준다"""
    rule = get_rule("credential_stuffing")["parsed"]
    need = rule["threshold"]["distinct_accounts"]
    window = timedelta(seconds=rule["threshold"]["window_seconds"])
    by_ip: dict[str, list[LoginFailure]] = defaultdict(list)
    for r in rows:
        if r.ip_ref and r.login_ref and r.error_code not in NOT_GUESSING:
            by_ip[r.ip_ref].append(r)
    hits, near = [], []
    for ip, items in by_ip.items():
        best = max(_windows(items, window), key=lambda w: len({x.login_ref for x in w}), default=[])
        accounts = len({x.login_ref for x in best})
        entry = {
            "ip_ref": ip,
            "distinct_accounts": accounts,
            "attempts": len(best),
            "first_at": best[0].occurred_at if best else None,
            "last_at": best[-1].occurred_at if best else None,
            "evidence": [b.event_id for b in best],
        }
        if accounts >= need:
            hits.append(entry)
        elif accounts >= need - 2 and accounts >= 3:
            near.append(entry)  # 정책 임계 직전. 보고서에는 '임계 미만'으로만 쓴다
    return (
        sorted(hits, key=lambda e: -e["distinct_accounts"]),
        sorted(near, key=lambda e: -e["distinct_accounts"]),
    )


def _policy_view(rule: dict) -> dict:
    return {
        "threshold_text": rule["threshold"],
        "first_action_text": rule["first_action"],
        "on_repeat_text": rule["on_repeat"],
        "parsed": rule["parsed"],
        "source_status": rule["source_status"],
        "source_note": rule["source_note"],
    }


def login_failure_summary(source: LoginFailureSource, day: date) -> dict:
    """한국 날짜 하루의 로그인 실패 요약. 모든 값에 근거 event_id가 붙는다."""
    rows = source.login_failures(day)
    prev = source.login_failures(day - timedelta(days=1))
    hourly = Counter((r.occurred_at + KST).hour for r in rows)
    locked = [r for r in rows if r.error_code == "ACCOUNT_LOCKED"]
    ip_counts = Counter(r.ip_ref for r in rows if r.ip_ref)
    stuffing, stuffing_near = stuffing_by_ip(rows)
    return {
        "date": day.isoformat(),
        "total": len(rows),
        "prev_total": len(prev),
        "locked": len(locked),
        "distinct_ips": len(ip_counts),
        "distinct_logins": len({r.login_ref for r in rows}),
        "hourly_kst": [hourly.get(h, 0) for h in range(24)],
        "top_ips": [{"ip_ref": ip, "count": n} for ip, n in ip_counts.most_common(3)],
        "brute_force": brute_force_by_account(rows),
        "stuffing": stuffing,
        "stuffing_near": stuffing_near,
        # 보고서가 문장에 쓸 기준(정책 파일의 값). 소스 구현 상태도 함께 둔다
        "policy": {key: _policy_view(get_rule(key)) for key in ("password_brute_force", "credential_stuffing")},
        "evidence": {
            "all": [r.event_id for r in rows],
            "locked": [r.event_id for r in locked],
        },
    }

"""로그인 실패 가상 데이터 (로컬 연습용). 실제 로그·사용자·IP가 아니며 값은 모두 지어낸 것입니다.

    uv run python -m app.features.watch.seed_login_failures

audit.sec_audit_log는 해시 체인이라 지울 수 없습니다. 다시 처음부터 하려면 로컬 DB를 새로 만드세요.
같은 날짜를 두 번 넣지 않도록, 가상 데이터 표시(meta.synthetic)가 이미 있는 날은 건너뜁니다(새 날짜만 이어서 넣음).
"""

import random
import uuid
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.audit.models import AuditChainHead, AuditLog
from app.audit.service import _chain_hash, hmac_ref
from app.core.config import settings
from app.core.database import SessionLocal
from app.features.watch.log_source import KST, kst_day_range

DAYS = [date(2026, 12, d) for d in range(5, 13)]  # 12/5 ~ 12/12 (KST)
BURST_DAY = date(2026, 12, 11)  # 한 IP가 9개 계정을 돌림(스터핑 임계 10계정 직전) + 한 계정 무차별 대입
STUFFING_DAY = date(2026, 12, 12)  # 한 IP가 12개 계정을 8분 안에 돌림(스터핑 임계 초과)


def _payload(ts: datetime, *, ip: str, login: str, code: str, rule_id: str | None, request_no: int) -> dict:
    payload = {
        "schema_version": "1.0",
        "event_id": "",
        "timestamp": ts.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "tenant_id": settings.audit_tenant_id,
        "service": "watchnyang-api",
        "environment": "local",
        "source": "application",
        "category": "security",
        "event_name": "auth.login_failed",
        "level": "WARN",
        "outcome": "failure",
        "request_id": f"synthetic-{request_no:06d}",
        "actor": None,
        "subject": {"login_ref": hmac_ref("login", login)},
        "ip": {"ref": hmac_ref("ip", ip)},
        "error": {"code": code},
        "privacy": {"policy_version": "2.0", "key_version": "v1", "status": "sanitized", "methods": ["field_policy", "hmac"]},
        "meta": {"synthetic": True},
    }
    if rule_id:
        payload["rule_id"] = rule_id
    return payload


def _scenario(rng: random.Random) -> list[tuple[datetime, str, str, str, str | None]]:
    """(UTC 시각, 가짜 IP, 가짜 로그인 ID, 오류 코드, 규칙) 목록"""
    events = []
    for day in DAYS:
        start, _ = kst_day_range(day)
        # 평소: 하루 6~12건, 서로 다른 IP·계정에서 한두 번씩 실수
        for i in range(rng.randint(6, 12)):
            ts = start + timedelta(seconds=rng.randint(0, 86399))
            events.append((ts, f"198.51.100.{rng.randint(1, 120)}", f"user{rng.randint(1, 40)}@example.test", "INVALID_CREDENTIALS", None))
    # 12/11 새벽 02:10~02:14 KST: 한 IP가 여러 계정을 돌려 대입 (사전 공격 모양)
    start, _ = kst_day_range(BURST_DAY)
    t0 = start + timedelta(hours=2, minutes=10)
    for i in range(24):
        events.append((t0 + timedelta(seconds=i * 11), "203.0.113.77", f"member{i % 9}@example.test", "INVALID_CREDENTIALS", None))
    # 그중 한 계정은 연속 실패로 잠김(A-01)
    for i in range(3):
        events.append((t0 + timedelta(minutes=4, seconds=20 + i * 7), "203.0.113.77", "member3@example.test", "ACCOUNT_LOCKED", "A-01"))
    # 12/12 03:20 KST: 한 IP가 서로 다른 12개 계정을 40초 간격으로 시도 (크리덴셜 스터핑 모양)
    start, _ = kst_day_range(STUFFING_DAY)
    t1 = start + timedelta(hours=3, minutes=20)
    for i in range(12):
        events.append((t1 + timedelta(seconds=i * 40), "203.0.113.99", f"stuff{i}@example.test", "INVALID_CREDENTIALS", None))
    return sorted(events, key=lambda e: e[0])


def run(db: Session) -> int:
    done_days = {
        row[0]
        for row in db.execute(
            text("select distinct (occurred_at at time zone 'Asia/Seoul')::date from audit.sec_audit_log where payload->'meta'->>'synthetic' = 'true'")
        )
    }
    head = db.execute(select(AuditChainHead).where(AuditChainHead.id == 1).with_for_update()).scalar_one()
    seq, prev = head.last_seq, head.last_hash
    rng = random.Random(20261211)  # 항상 같은 데이터가 나오도록
    count = 0
    todo = [e for e in _scenario(rng) if (e[0] + KST).date() not in done_days]
    if not todo:
        print("이미 가상 데이터가 있어 건너뜁니다.")
        return 0
    for n, (ts, ip, login, code, rule) in enumerate(todo, start=1):
        eid = uuid.UUID(int=rng.getrandbits(128), version=4)
        payload = _payload(ts, ip=ip, login=login, code=code, rule_id=rule, request_no=n)
        payload["event_id"] = str(eid)
        seq += 1
        cur = _chain_hash(prev, payload)
        db.add(
            AuditLog(
                occurred_at=ts, seq=seq, event_id=eid, event_name="auth.login_failed", category="security", level="WARN",
                outcome="failure", rule_id=rule, actor_ref=None, ip_ref=payload["ip"]["ref"], payload=payload, prev_hash=prev, hash=cur,
            )
        )
        prev = cur
        count += 1
    head.last_seq, head.last_hash, head.updated_at = seq, prev, datetime.now(UTC)
    db.commit()
    return count


if __name__ == "__main__":
    with SessionLocal() as session:
        print(f"가상 로그인 실패 {run(session)}건을 넣었습니다.")

import itertools
import json

from sqlalchemy import select

from app.audit.models import AuditChainHead, AuditLog
from app.audit.service import _chain_hash
from app.core.config import settings


def test_a01_bruteforce_records_audit_hash_chain(client, db, make_user):
    make_user("victim01")

    for _ in range(settings.login_lock_max_attempts - 1):
        res = client.post("/api/auth/login", json={"user_id": "victim01", "password": "bad-pass"})
        assert res.status_code == 401
    locked = client.post("/api/auth/login", json={"user_id": "victim01", "password": "bad-pass"})
    assert locked.status_code == 429

    logs = db.execute(select(AuditLog).order_by(AuditLog.seq)).scalars().all()
    assert len(logs) == settings.login_lock_max_attempts

    dumped = json.dumps([r.payload for r in logs], ensure_ascii=False)
    assert "victim01" not in dumped
    assert "bad-pass" not in dumped

    assert logs[0].prev_hash == "0" * 64
    assert logs[0].hash == _chain_hash(logs[0].prev_hash, logs[0].payload)
    for prev, cur in itertools.pairwise(logs):
        assert cur.prev_hash == prev.hash
        assert cur.hash == _chain_hash(cur.prev_hash, cur.payload)

    head = db.get(AuditChainHead, 1)
    assert head is not None
    assert head.last_seq == logs[-1].seq
    assert head.last_hash == logs[-1].hash

    # 잠금이 걸린 마지막 시도는 A-01 규칙 표시가 붙은 로그인 실패 기록으로 남는다 (사건 테이블은 이 저장소에 없음)
    assert logs[-1].event_name == "auth.login_failed"
    assert logs[-1].rule_id == "A-01"

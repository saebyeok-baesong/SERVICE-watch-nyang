"""로그 가져오는 입구 (보고서 집계가 로그를 읽는 유일한 통로).

집계 코드(login_failures.py)는 DB 테이블이나 API를 모릅니다. 여기 정의한 `LoginFailureSource`만 압니다.
그래서 로그를 읽는 곳이 바뀌어도 이 파일에 구현 하나를 더하면 되고, 집계 로직은 고치지 않습니다.

- 지금: AuditTableSource — service DB의 audit.sec_audit_log를 읽음 (로컬 연습용)
- 나중: 통합 API 또는 RDS ops의 security 스키마를 읽는 구현을 추가해서 갈아 끼움 (아직 없음)
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.models import AuditLog

KST = timedelta(hours=9)
LOGIN_FAILED = "auth.login_failed"


@dataclass(frozen=True)
class LoginFailure:
    """집계에 필요한 값만 담은 로그인 실패 한 건. 마스킹된 토큰만 있고 원문은 없다."""

    event_id: str
    occurred_at: datetime
    login_ref: str | None  # 입력한 아이디의 HMAC 지문
    ip_ref: str | None  # IP 토큰
    error_code: str | None


class LoginFailureSource(Protocol):
    def login_failures(self, day: date) -> list[LoginFailure]:
        """한국 날짜(KST) 하루의 로그인 실패를 시각순으로 돌려준다"""
        ...


def kst_day_range(day: date) -> tuple[datetime, datetime]:
    """한국 날짜 하루를 UTC 구간으로: 전날 15:00Z ~ 당일 15:00Z"""
    start = datetime(day.year, day.month, day.day, tzinfo=UTC) - KST
    return start, start + timedelta(days=1)


class AuditTableSource:
    """service DB의 audit.sec_audit_log에서 읽는다. 읽기만 하고 쓰지 않는다."""

    def __init__(self, db: Session):
        self._db = db

    def login_failures(self, day: date) -> list[LoginFailure]:
        start, end = kst_day_range(day)
        stmt = (
            select(AuditLog)
            .where(AuditLog.event_name == LOGIN_FAILED, AuditLog.occurred_at >= start, AuditLog.occurred_at < end)
            .order_by(AuditLog.occurred_at, AuditLog.seq)
        )
        return [
            LoginFailure(
                event_id=str(row.event_id),
                occurred_at=row.occurred_at,
                login_ref=(row.payload.get("subject") or {}).get("login_ref"),
                ip_ref=row.ip_ref,
                error_code=(row.payload.get("error") or {}).get("code"),
            )
            for row in self._db.execute(stmt).scalars()
        ]

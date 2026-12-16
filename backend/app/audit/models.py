"""Watch냥 감사 로그 ORM 모델 (audit.sec_audit_log 해시 체인 + 체인 머리).

사건(sec_incident_*)·조치 요청·토큰 금고 테이블은 이 저장소에서 뺐습니다. 와치냥 로그 테이블(sec_event, inf_service_event)은
RDS ops 쪽 테이블이며 통합 API로 읽습니다 (추후 업데이트).
"""

import uuid
from datetime import datetime
from typing import ClassVar

from sqlalchemy import (
    CHAR,
    BigInteger,
    DateTime,
    Integer,
    SmallInteger,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import ENUM, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

log_category_enum = ENUM(
    "security",
    "audit",
    "application",
    "infrastructure",
    name="log_category_t",
    create_type=False,
)
log_level_enum = ENUM("DEBUG", "INFO", "WARN", "ERROR", "FATAL", name="log_level_t", create_type=False)
log_outcome_enum = ENUM("success", "failure", "unknown", name="log_outcome_t", create_type=False)


class AuditLog(Base):
    __tablename__ = "sec_audit_log"
    __table_args__: ClassVar[dict[str, str]] = {"schema": "audit"}

    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    event_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    event_name: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(log_category_enum, nullable=False)
    level: Mapped[str] = mapped_column(log_level_enum, nullable=False)
    outcome: Mapped[str] = mapped_column(log_outcome_enum, nullable=False)
    rule_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    incident_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    ip_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    session_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    resource_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    resource_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    asn: Mapped[int | None] = mapped_column(Integer, nullable=True)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    prev_hash: Mapped[str | None] = mapped_column(CHAR(64), nullable=True)
    hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)


class AuditChainHead(Base):
    __tablename__ = "sec_audit_chain_head"
    __table_args__: ClassVar[dict[str, str]] = {"schema": "audit"}

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, server_default="1")
    last_seq: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    last_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

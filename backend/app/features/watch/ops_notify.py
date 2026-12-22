"""통합 API(OPS api)가 보내는 장애 알림을 받는다.

흐름: 서명 확인 → event_id 중복 확인 → 받은 기록 저장 → 곧바로 200.
알림에는 장애 ID와 요약만 있다. 근거(트레이스·5xx 통계·보고 본문)는 통합 API 읽기 주소로 따로 읽어 간다(추후 업데이트).
서명 방식은 OPS app/web_notify.py 와 같다: HMAC-SHA256( secret, "{timestamp}." + 원본 몸체 ).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
from datetime import datetime

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import AppError, BadRequestError, UnauthorizedError

logger = logging.getLogger(__name__)

EVENTS = frozenset({"incident.created", "incident.analyzed", "incident.resolved", "incident.metrics_final"})
# OPS 는 다시 보낼 때마다 새 시각으로 서명한다(최대 약 3시간 40분 동안 재시도). 시계 오차만 허용하면 된다.
TIMESTAMP_TOLERANCE_SECONDS = 300


class OpsNotification(BaseModel):
    """알림 몸체. 모르는 칸이 늘어도 받을 수 있게 extra 는 무시하고, 원본은 그대로 저장한다."""

    model_config = ConfigDict(extra="ignore")

    event_id: str
    event: str
    incident_id: str
    display_id: str | None = None
    detected_at: datetime | None = None
    alertname: str | None = None
    app: str | None = None
    namespace: str | None = None
    severity: str | None = None
    status: str | None = None
    alert_started_at: datetime | None = None
    alert_resolved_at: datetime | None = None


class OpsNotifyDisabled(AppError):
    status_code = 503


def signature(secret: str, timestamp: int | str, content: bytes) -> str:
    mac = hmac.new(secret.encode(), f"{timestamp}.".encode() + content, hashlib.sha256)
    return "sha256=" + mac.hexdigest()


def verify_signature(*, content: bytes, timestamp: str | None, received: str | None, now: float | None = None) -> None:
    """서명·시각이 틀리면 401. 어느 쪽이 틀렸는지는 응답에 알려 주지 않는다(로그에만 남긴다)."""
    secret = settings.web_notify_secret
    if not secret:
        # 비밀값이 없으면 받지 않는다. OPS 는 2xx 가 아니면 늦춰서 다시 보내므로 값이 들어온 뒤 놓친 알림이 이어서 도착한다.
        raise OpsNotifyDisabled("OPS_NOTIFY_DISABLED", "알림 수신이 꺼져 있습니다.")
    if not timestamp or not received:
        logger.warning("ops notify rejected: missing signature headers")
        raise UnauthorizedError("OPS_SIGNATURE_INVALID", "서명을 확인할 수 없습니다.")
    try:
        sent_at = int(timestamp)
    except ValueError:
        logger.warning("ops notify rejected: bad timestamp")
        raise UnauthorizedError("OPS_SIGNATURE_INVALID", "서명을 확인할 수 없습니다.") from None
    if not hmac.compare_digest(received, signature(secret, timestamp, content)):
        logger.warning("ops notify rejected: signature mismatch")
        raise UnauthorizedError("OPS_SIGNATURE_INVALID", "서명을 확인할 수 없습니다.")
    if abs((now if now is not None else time.time()) - sent_at) > TIMESTAMP_TOLERANCE_SECONDS:
        logger.warning("ops notify rejected: timestamp outside tolerance")
        raise UnauthorizedError("OPS_SIGNATURE_INVALID", "서명을 확인할 수 없습니다.")


def parse(content: bytes, header_event_id: str | None) -> tuple[OpsNotification, dict]:
    try:
        raw = json.loads(content)
        notification = OpsNotification.model_validate(raw)
    except (ValueError, ValidationError):
        raise BadRequestError("OPS_PAYLOAD_INVALID", "알림 형식이 올바르지 않습니다.") from None
    if notification.event not in EVENTS:
        raise BadRequestError("OPS_EVENT_UNKNOWN", "알 수 없는 알림 종류입니다.")
    if header_event_id and header_event_id != notification.event_id:
        raise BadRequestError("OPS_PAYLOAD_INVALID", "알림 형식이 올바르지 않습니다.")
    return notification, raw


def record(db: Session, notification: OpsNotification, raw: dict) -> bool:
    """받은 기록을 저장한다. 처음 받은 알림이면 True, 이미 받은 event_id 면 False."""
    inserted = db.execute(
        text(
            """
            INSERT INTO ops_alert_receipt (event_id, event, incident_id, display_id, payload)
            VALUES (:event_id, :event, :incident_id, :display_id, CAST(:payload AS jsonb))
            ON CONFLICT (event_id) DO NOTHING
            RETURNING event_id
            """
        ),
        {
            "event_id": notification.event_id,
            "event": notification.event,
            "incident_id": notification.incident_id,
            "display_id": notification.display_id,
            "payload": json.dumps(raw, ensure_ascii=False),
        },
    ).first()
    db.commit()
    return inserted is not None

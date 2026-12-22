"""통합 API(OPS api) → 웹 장애 알림 수신 주소. POST /api/ops/notifications"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.features.watch import ops_notify

router = APIRouter(prefix="/ops", tags=["ops-notify"])


@router.post(
    "/notifications",
    summary="통합 API 장애 알림 수신 (HMAC 서명 확인, event_id 중복 거르기, 즉시 200)",
)
async def receive_notification(request: Request, db: Session = Depends(get_db)) -> dict:
    # 서명은 받은 몸체 그대로로 계산하므로 JSON 으로 풀기 전에 원본 바이트를 쓴다.
    content = await request.body()
    ops_notify.verify_signature(
        content=content,
        timestamp=request.headers.get("X-Watchnyang-Timestamp"),
        received=request.headers.get("X-Watchnyang-Signature"),
    )
    notification, raw = ops_notify.parse(content, request.headers.get("X-Watchnyang-Event-Id"))
    first = ops_notify.record(db, notification, raw)
    return {"received": True, "duplicate": not first}

"""WatchNyang 기본 룰셋 단건 로그 평가 · 서비스 Webhook 알림 API 라우터."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status

from app.core.config import settings
from app.core.exceptions import ForbiddenError, NotFoundError
from app.core.principal import ADMIN_ROLE, require_admin, require_role
from app.features.watch.ruleset import load_default_ruleset
from app.features.watch.schemas import (
    BatchIngestRequest,
    BatchIngestResponse,
    RuleEvaluationResult,
    SecurityEventIn,
    SecurityIncidentView,
    WebhookTargetUpsert,
    WebhookTargetView,
)
from app.features.watch.service import WatchAlertService, get_watch_service
from app.features.watch_demo.log_roles import SECURITY_LOG_ROLE

router = APIRouter(prefix="/watch", tags=["watch"])


security_reader = require_role(ADMIN_ROLE, SECURITY_LOG_ROLE)


@router.get("/ruleset", dependencies=[Depends(security_reader)], summary="WatchNyang v3 기본 룰셋(14종) 조회")
def get_ruleset() -> dict:
    return load_default_ruleset()


@router.post(
    "/events",
    response_model=RuleEvaluationResult,
    status_code=status.HTTP_200_OK,
    summary="단건 보안 로그 유입 → 룰셋 임계값 평가 → 서비스 Webhook 알림 발송",
)
def ingest_security_event(
    event: SecurityEventIn,
    svc: WatchAlertService = Depends(get_watch_service),
) -> RuleEvaluationResult:
    return svc.ingest_event(event)


@router.post(
    "/events/batch",
    response_model=BatchIngestResponse,
    status_code=status.HTTP_200_OK,
    summary="다건 보안 로그 순차(1건씩) 평가 및 알림 발송",
)
def ingest_security_events_batch(
    req: BatchIngestRequest,
    svc: WatchAlertService = Depends(get_watch_service),
) -> BatchIngestResponse:
    return svc.ingest_batch(req.events)


@router.get(
    "/incidents",
    dependencies=[Depends(security_reader)],
    response_model=list[SecurityIncidentView],
    summary="실시간 룰 엔진이 탐지한 보안 사건 목록 조회",
)
def list_incidents(
    service_id: str | None = Query(default=None, description="특정 service_id로 필터링"),
    svc: WatchAlertService = Depends(get_watch_service),
) -> list[SecurityIncidentView]:
    return svc.list_incidents(service_id=service_id)


@router.get(
    "/webhooks",
    dependencies=[Depends(require_admin)],
    response_model=list[WebhookTargetView],
    summary="등록된 감시 대상 서비스 Webhook 목록 조회",
)
def list_webhooks(
    svc: WatchAlertService = Depends(get_watch_service),
) -> list[WebhookTargetView]:
    return svc.list_webhooks()


@router.put(
    "/webhooks/{service_id}",
    dependencies=[Depends(require_admin)],
    response_model=WebhookTargetView,
    summary="감시 대상 서비스의 알림 수신 Webhook URL 등록/수정",
)
def upsert_webhook(
    service_id: str,
    req: WebhookTargetUpsert,
    svc: WatchAlertService = Depends(get_watch_service),
) -> WebhookTargetView:
    return svc.upsert_webhook(service_id, req)


@router.delete(
    "/webhooks/{service_id}",
    dependencies=[Depends(require_admin)],
    status_code=status.HTTP_204_NO_CONTENT,
    summary="감시 대상 서비스 Webhook 등록 해제",
)
def delete_webhook(
    service_id: str,
    svc: WatchAlertService = Depends(get_watch_service),
) -> None:
    if not svc.remove_webhook(service_id):
        raise NotFoundError("WEBHOOK_NOT_FOUND", f"등록된 Webhook이 없습니다: {service_id}")


@router.post(
    "/state/reset",
    dependencies=[Depends(require_admin)],
    status_code=status.HTTP_204_NO_CONTENT,
    summary="슬라이딩 윈도우 및 사건 상태 초기화 (로컬·테스트 환경 전용)",
)
def reset_engine_state(
    svc: WatchAlertService = Depends(get_watch_service),
) -> None:
    if settings.app_env == "production":
        raise ForbiddenError("FORBIDDEN_IN_PRODUCTION", "운영 환경에서는 룰 엔진 상태를 초기화할 수 없습니다.")
    svc.reset_state()

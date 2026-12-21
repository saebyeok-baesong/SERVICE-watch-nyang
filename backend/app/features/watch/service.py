"""단건 로그 유입 → 14종 기본 룰셋 평가 → 대상 서비스 Webhook 알림 발송 통합 서비스."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from app.core.config import settings
from app.features.watch.engine import DefaultRuleEngine
from app.features.watch.schemas import (
    BatchIngestResponse,
    RuleEvaluationResult,
    SecurityEventIn,
    SecurityIncidentView,
    ServiceAlertWebhookPayload,
    WebhookDeliveryResult,
    WebhookTargetUpsert,
    WebhookTargetView,
)
from app.features.watch.state import InMemoryRuleStateStore, RuleStateStore
from app.features.watch.webhook import (
    HttpWebhookNotifier,
    WebhookNotifier,
    WebhookRegistry,
)


class WatchAlertService:
    """로그 1건씩 평가해 임계값 초과 시 대상 서비스 Webhook으로 알림을 발송합니다."""

    def __init__(
        self,
        *,
        engine: DefaultRuleEngine | None = None,
        registry: WebhookRegistry | None = None,
        notifier: WebhookNotifier | None = None,
    ) -> None:
        self.engine = engine or DefaultRuleEngine(state=InMemoryRuleStateStore())
        self.registry = registry or WebhookRegistry.from_env(
            default_url=settings.watch_default_webhook_url,
            default_secret=settings.watch_webhook_secret,
            service_webhooks_json=settings.watch_service_webhooks,
            discord_bot_token=settings.discord_bot_token,
            discord_security_channel_id=settings.discord_security_channel_id,
        )
        self.notifier: WebhookNotifier = notifier or HttpWebhookNotifier(
            timeout_seconds=settings.watch_webhook_timeout_seconds,
            max_retries=settings.watch_webhook_max_retries,
            discord_username=settings.watch_discord_username,
        )

    @property
    def state(self) -> RuleStateStore:
        return self.engine.state

    def ingest_event(self, event: SecurityEventIn) -> RuleEvaluationResult:
        """로그 1건을 평가하고, 알림 조건 충족 시 대상 서비스 Webhook을 호출합니다."""
        target = self.registry.resolve(event.service_id)
        target_sevs = target.notify_severities if target is not None else None

        result = self.engine.evaluate(event, notify_severities=target_sevs)
        if result.incident_id:
            result.detail_url = self._build_detail_url(result.incident_id, event.service_id)
        if not result.should_notify:
            return result

        if target is None:
            result.webhook = WebhookDeliveryResult(
                attempted=False,
                delivered=False,
                skipped_reason="NO_WEBHOOK_CONFIGURED",
            )
            return result

        payload = self._build_webhook_payload(event, result)
        result.webhook = self.notifier.send(target, payload)
        return result

    def ingest_batch(self, events: list[SecurityEventIn]) -> BatchIngestResponse:
        """여러 건의 로그를 순서대로 1건씩 평가합니다."""
        results = [self.ingest_event(ev) for ev in events]
        return BatchIngestResponse(
            total=len(results),
            matched_count=sum(1 for r in results if r.matched),
            incidents_opened=sum(1 for r in results if r.incident_created),
            alerts_dispatched=sum(1 for r in results if r.webhook.delivered),
            results=results,
        )

    def list_incidents(self, service_id: str | None = None) -> list[SecurityIncidentView]:
        return self.state.list_incidents(service_id=service_id)

    def upsert_webhook(self, service_id: str, req: WebhookTargetUpsert) -> WebhookTargetView:
        return self.registry.upsert(service_id, req).to_view()

    def remove_webhook(self, service_id: str) -> bool:
        return self.registry.remove(service_id)

    def list_webhooks(self) -> list[WebhookTargetView]:
        return self.registry.list_targets()

    def reset_state(self) -> None:
        self.state.reset()

    def _build_webhook_payload(
        self,
        event: SecurityEventIn,
        result: RuleEvaluationResult,
    ) -> ServiceAlertWebhookPayload:
        subject_ref = (
            (event.subject.login_ref if event.subject else None)
            or (event.actor.ref if event.actor else None)
        )
        ip_ref = event.ip.ref if event.ip else None
        resource_ref = event.resource.ref if event.resource else None
        metrics: dict[str, object] = dict(result.window_counts)
        if event.llm_metrics is not None:
            metrics["llm_metrics"] = event.llm_metrics.model_dump(exclude_none=True)

        incident_id = result.incident_id or ""
        detail_url = self._build_detail_url(incident_id, event.service_id)

        return ServiceAlertWebhookPayload(
            alert_type=result.alert_type or "incident.opened",
            occurred_at=event.timestamp,
            service_id=event.service_id,
            incident_id=incident_id,
            rule_id=result.rule_id or "",
            rule_name=result.rule_name or "",
            domain=result.domain or "",
            severity=result.severity or "P2",
            severity_before=result.severity_before,
            reason_code=result.reason_code or "THRESHOLD_EXCEEDED",
            summary=result.summary or f"[{event.service_id}] 보안 룰 {result.rule_id} 탐지",
            subject_ref=subject_ref,
            ip_ref=ip_ref,
            resource_ref=resource_ref,
            metrics=metrics,
            evidence_event_ids=list(result.evidence_event_ids),
            recommended_actions=list(result.recommended_actions),
            detail_url=detail_url,
        )

    def _build_detail_url(self, incident_id: str, service_id: str) -> str | None:
        if not incident_id:
            return None
        template = settings.watch_incident_detail_url_template.strip()
        if template:
            return template.format(
                incident_id=incident_id,
                service_id=service_id,
                frontend_base_url=settings.frontend_base_url.rstrip("/"),
            )
        base = settings.frontend_base_url.rstrip("/")
        if not base:
            return None
        return f"{base}/watch/incidents/{incident_id}"


_default_service: WatchAlertService | None = None


def get_watch_service() -> WatchAlertService:
    global _default_service
    if _default_service is None:
        _default_service = WatchAlertService()
    return _default_service


@contextmanager
def override_watch_service(service: WatchAlertService) -> Iterator[WatchAlertService]:
    """테스트에서 격리된 WatchAlertService 인스턴스를 주입합니다."""
    global _default_service
    previous = _default_service
    _default_service = service
    try:
        yield service
    finally:
        _default_service = previous

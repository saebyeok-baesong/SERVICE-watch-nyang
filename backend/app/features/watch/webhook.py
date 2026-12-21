"""대상 서비스로 보안 경보를 전송하는 HMAC-SHA256 서명 Webhook 발송기 및 레지스트리."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
from dataclasses import dataclass, field
from threading import Lock
from typing import Protocol
from urllib.parse import urlparse

import httpx

from app.features.watch.ruleset import default_notify_severities
from app.features.watch.schemas import (
    ServiceAlertWebhookPayload,
    Severity,
    WebhookDeliveryResult,
    WebhookTargetUpsert,
    WebhookTargetView,
)

logger = logging.getLogger(__name__)

_DISCORD_SEVERITY_STYLE: dict[str, dict[str, object]] = {
    "P1": {"color": 0xEF4444, "emoji": "🚨", "label": "P1 긴급 (CRITICAL)", "sla": "즉시 / 30분"},
    "P2": {"color": 0xF97316, "emoji": "⚠️", "label": "P2 중요 (HIGH)", "sla": "즉시 / 4시간"},
    "P3": {"color": 0xEAB308, "emoji": "⚡", "label": "P3 주의 (MEDIUM)", "sla": "일일 집계"},
    "P4": {"color": 0x3B82F6, "emoji": "ℹ️", "label": "P4 일상 (LOW)", "sla": "일일 집계"},
}
_METRIC_LABELS: dict[str, str] = {
    "attempts_3m": "3분 누적",
    "attempts_5m": "5분 누적",
    "attempts_10m": "10분 누적",
    "attempts_1h": "1시간 누적",
    "attempts_night": "야간 누적",
    "prior_burst_events": "선행 버스트",
}
_DISCORD_HOSTS = frozenset({"discord.com", "discordapp.com", "canary.discord.com", "ptb.discord.com"})


def _mask_token_prefix(value: str | None) -> str | None:
    if not value:
        return None
    if len(value) <= 18:
        return value
    return f"{value[:16]}…"


def _format_metrics_ko(metrics: dict) -> str:
    if not metrics:
        return "단건 즉시 탐지"
    parts: list[str] = []
    for k, v in metrics.items():
        if k == "llm_metrics" and isinstance(v, dict):
            tok = v.get("input_tokens")
            lat = v.get("latency_ms")
            sub = [s for s in (f"입력 {tok}tok" if tok is not None else "", f"{lat}ms" if lat is not None else "") if s]
            if sub:
                parts.append(" / ".join(sub))
            continue
        label = _METRIC_LABELS.get(k, k)
        parts.append(f"{label} **{v}회**" if isinstance(v, int) else f"{label} `{v}`")
    return " · ".join(parts) if parts else "단건 즉시 탐지"


def discord_channel_url(channel_id: str) -> str:
    """Discord Bot REST API 채널 메시지 전송 URL을 생성합니다."""
    return f"https://discord.com/api/v10/channels/{channel_id.strip()}/messages"


def is_discord_webhook_url(url: str) -> bool:
    """Discord Webhook URL인지 판별합니다."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return host in _DISCORD_HOSTS and parsed.path.startswith("/api/webhooks/")


def is_discord_bot_channel_url(url: str) -> bool:
    """Discord Bot REST API 채널 메시지 URL인지 판별합니다."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return (
        host in _DISCORD_HOSTS
        and "/channels/" in parsed.path
        and parsed.path.rstrip("/").endswith("/messages")
    )


def build_discord_webhook_body(
    payload: ServiceAlertWebhookPayload,
    *,
    include_username: bool = True,
    include_components: bool = False,
    username: str = "보안로그테스트",
) -> dict:
    """ServiceAlertWebhookPayload를 등급 색상과 핵심 지표를 담은 Discord Embed JSON으로 변환합니다."""
    style = _DISCORD_SEVERITY_STYLE.get(payload.severity, _DISCORD_SEVERITY_STYLE["P2"])
    emoji = str(style["emoji"])
    sev_label = str(style["label"])
    sla = str(style["sla"])
    color = int(style["color"])

    sev_badge = (
        f"**`{payload.severity_before} → {payload.severity}`** (승격)"
        if payload.severity_before
        else f"**`{sev_label}`**"
    )
    alert_header = "등급 승격 경보" if payload.alert_type == "incident.escalated" else "신규 보안 경보"
    metrics_text = _format_metrics_ko(payload.metrics)
    actions_text = (
        "\n\n".join(f"**{idx}.** {action}" for idx, action in enumerate(payload.recommended_actions, start=1))
        if payload.recommended_actions
        else "**1.** 보안 담당자 확인 및 대상 서비스 로그 점검이 필요합니다."
    )

    detail_lines = [
        f"• **탐지 지표**  {metrics_text}  (근거 로그 **{len(payload.evidence_event_ids)}건**)",
        f"• **트리거 코드**  `{payload.reason_code}`",
    ]

    entity_lines: list[str] = []
    if subj := _mask_token_prefix(payload.subject_ref):
        entity_lines.append(f"• **계정 / 대상**  `{subj}`")
    if ip := _mask_token_prefix(payload.ip_ref):
        entity_lines.append(f"• **출처 IP**  `{ip}`")
    if res := _mask_token_prefix(payload.resource_ref):
        entity_lines.append(f"• **대상 자원**  `{res}`")

    meta_block = "\n\n".join(
        [
            f"📌 **사건 번호**  `{payload.incident_id}`　·　🖥️ **서비스**  `{payload.service_id}` (`{payload.domain}`)",
            f"🛡️ **심각도**  {sev_badge}　·　⏱️ **SLA**  `{sla}`",
        ]
    )

    sections: list[str] = [
        f"\u200b\n> {payload.summary}",
        meta_block,
        "### 📊 탐지 상세\n\n" + "\n".join(detail_lines),
    ]
    if entity_lines:
        sections.append("### 🔍 관측 대상 (Zero-PII)\n\n" + "\n".join(entity_lines))
    sections.append("### ✅ 외부 서비스 권고 조치\n\n" + actions_text)

    description = "\n\n".join(sections)[:4096]

    embed: dict = {
        "author": {"name": f"WatchNyang v3 · {alert_header} · {sev_label}"},
        "title": f"{emoji} [{payload.rule_id}] {payload.rule_name}",
        "description": description,
        "color": color,
        "footer": {"text": f"WatchNyang v3 외부 알림 전용 (직접 제어 없음) · alert_id={payload.alert_id[:8]}"},
        "timestamp": payload.occurred_at.isoformat(),
    }

    body: dict = {"embeds": [embed]}
    if include_username:
        body["username"] = username or "보안로그테스트"
    if include_components and payload.detail_url:
        body["components"] = [
            {
                "type": 1,
                "components": [
                    {
                        "type": 2,
                        "style": 5,
                        "label": "사건 상세 확인하기",
                        "emoji": {"name": "🔗"},
                        "url": payload.detail_url,
                    }
                ],
            }
        ]
    return body


def build_webhook_signature(secret: str, timestamp: str, path: str, body: bytes) -> str:
    """WatchNyang v3 표준 HMAC-SHA256 Webhook 서명을 생성합니다."""
    body_hash = hashlib.sha256(body).hexdigest()
    canonical = f"{timestamp}.POST.{path}.{body_hash}".encode()
    digest = hmac.new(secret.encode("utf-8"), canonical, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_webhook_signature(
    secret: str,
    timestamp: str,
    path: str,
    body: bytes,
    signature: str,
    *,
    max_skew_seconds: int = 300,
    now_epoch: int | None = None,
) -> bool:
    """대상 서비스 수신 측에서 WatchNyang Webhook 서명과 타임스탬프를 검증할 때 사용하는 헬퍼."""
    try:
        ts = int(timestamp)
    except ValueError:
        return False
    now = int(time.time()) if now_epoch is None else now_epoch
    if abs(now - ts) > max_skew_seconds:
        return False
    expected = build_webhook_signature(secret, timestamp, path, body)
    return hmac.compare_digest(expected, signature)


@dataclass
class WebhookTarget:
    service_id: str
    url: str
    secret: str = ""
    enabled: bool = True
    notify_severities: frozenset[str] = field(default_factory=default_notify_severities)

    def to_view(self) -> WebhookTargetView:
        ordered: list[Severity] = [s for s in ("P1", "P2", "P3", "P4") if s in self.notify_severities]  # type: ignore[misc]
        return WebhookTargetView(
            service_id=self.service_id,
            url=self.url,
            enabled=self.enabled,
            has_secret=bool(self.secret),
            notify_severities=ordered,
        )


class WebhookRegistry:
    """감시 대상 `service_id`별 알림 수신 Webhook 설정 저장소."""

    def __init__(
        self,
        *,
        default_url: str = "",
        default_secret: str = "",
        initial_targets: dict[str, str] | None = None,
    ) -> None:
        self._lock = Lock()
        self._default_url = default_url.strip()
        self._default_secret = default_secret
        self._targets: dict[str, WebhookTarget] = {}
        for svc_id, url in (initial_targets or {}).items():
            if url and url.strip():
                self._targets[svc_id] = WebhookTarget(
                    service_id=svc_id,
                    url=url.strip(),
                    secret=self._default_secret,
                )

    def upsert(self, service_id: str, req: WebhookTargetUpsert) -> WebhookTarget:
        secret = req.secret if req.secret is not None else self._default_secret
        notify_sevs = frozenset(req.notify_severities) if req.notify_severities else default_notify_severities()
        target = WebhookTarget(
            service_id=service_id,
            url=req.url,
            secret=secret,
            enabled=req.enabled,
            notify_severities=notify_sevs,
        )
        with self._lock:
            self._targets[service_id] = target
        return target

    def remove(self, service_id: str) -> bool:
        with self._lock:
            return self._targets.pop(service_id, None) is not None

    def resolve(self, service_id: str) -> WebhookTarget | None:
        with self._lock:
            exact = self._targets.get(service_id)
            if exact is not None:
                return exact
        if self._default_url:
            return WebhookTarget(
                service_id=service_id,
                url=self._default_url,
                secret=self._default_secret,
                enabled=True,
                notify_severities=default_notify_severities(),
            )
        return None

    def list_targets(self) -> list[WebhookTargetView]:
        with self._lock:
            targets = list(self._targets.values())
        targets.sort(key=lambda t: t.service_id)
        return [t.to_view() for t in targets]

    @classmethod
    def from_env(
        cls,
        *,
        default_url: str = "",
        default_secret: str = "",
        service_webhooks_json: str = "",
        discord_bot_token: str = "",
        discord_security_channel_id: str = "",
    ) -> WebhookRegistry:
        parsed: dict[str, str] = {}
        if service_webhooks_json.strip():
            raw = json.loads(service_webhooks_json)
            if isinstance(raw, dict):
                parsed = {str(k): str(v) for k, v in raw.items() if v}

        resolved_default_url = default_url.strip()
        resolved_default_secret = default_secret
        if not resolved_default_url and discord_bot_token.strip() and discord_security_channel_id.strip():
            resolved_default_url = discord_channel_url(discord_security_channel_id)
            resolved_default_secret = discord_bot_token.strip()

        return cls(
            default_url=resolved_default_url,
            default_secret=resolved_default_secret,
            initial_targets=parsed,
        )


class WebhookNotifier(Protocol):
    def send(self, target: WebhookTarget, payload: ServiceAlertWebhookPayload) -> WebhookDeliveryResult: ...


class HttpWebhookNotifier:
    """실제 HTTP POST로 대상 서비스 Webhook을 호출하는 발송기 (HMAC 서명 + 재시도)."""

    def __init__(
        self,
        *,
        timeout_seconds: float = 3.0,
        max_retries: int = 2,
        retry_backoff_seconds: float = 0.2,
        discord_username: str = "보안로그테스트",
        client: httpx.Client | None = None,
    ) -> None:
        self._timeout = timeout_seconds
        self._max_retries = max(0, max_retries)
        self._backoff = max(0.0, retry_backoff_seconds)
        self._discord_username = discord_username
        self._client = client

    def send(self, target: WebhookTarget, payload: ServiceAlertWebhookPayload) -> WebhookDeliveryResult:
        if not target.enabled:
            return WebhookDeliveryResult(
                attempted=False,
                delivered=False,
                target_url=target.url,
                alert_id=payload.alert_id,
                skipped_reason="WEBHOOK_DISABLED",
            )

        if is_discord_bot_channel_url(target.url):
            if not target.secret:
                return WebhookDeliveryResult(
                    attempted=False,
                    delivered=False,
                    target_url=target.url,
                    alert_id=payload.alert_id,
                    skipped_reason="MISSING_DISCORD_BOT_TOKEN",
                )
            body = json.dumps(
                build_discord_webhook_body(payload, include_username=False, include_components=True),
                ensure_ascii=False,
            ).encode("utf-8")
            headers = {
                "Content-Type": "application/json",
                "User-Agent": "WatchNyang-RuleEngine/3.0",
                "Authorization": f"Bot {target.secret}",
            }
        elif is_discord_webhook_url(target.url):
            body = json.dumps(
                build_discord_webhook_body(payload, include_username=True, username=self._discord_username),
                ensure_ascii=False,
            ).encode("utf-8")
            headers = {
                "Content-Type": "application/json",
                "User-Agent": "WatchNyang-RuleEngine/3.0",
            }
        else:
            body = payload.model_dump_json().encode("utf-8")
            timestamp = str(int(time.time()))
            path = urlparse(target.url).path or "/"
            headers = {
                "Content-Type": "application/json",
                "User-Agent": "WatchNyang-RuleEngine/3.0",
                "X-WN-Event": "security.alert",
                "X-WN-Service-Id": payload.service_id,
                "X-WN-Timestamp": timestamp,
                "Idempotency-Key": payload.alert_id,
            }
            if target.secret:
                headers["X-WN-Signature"] = build_webhook_signature(target.secret, timestamp, path, body)

        last_status: int | None = None
        last_error: str | None = None
        total_attempts = self._max_retries + 1

        for attempt in range(1, total_attempts + 1):
            try:
                response = self._post(target.url, body, headers)
                last_status = response.status_code
                if 200 <= response.status_code < 300:
                    return WebhookDeliveryResult(
                        attempted=True,
                        delivered=True,
                        target_url=target.url,
                        status_code=response.status_code,
                        attempts=attempt,
                        alert_id=payload.alert_id,
                    )
                last_error = f"HTTP {response.status_code}"
                # 4xx(429 제외)는 재시도하지 않고 즉시 실패 반환
                if 400 <= response.status_code < 500 and response.status_code != 429:
                    break
            except httpx.HTTPError as exc:
                last_error = f"{type(exc).__name__}: {exc}"

            if attempt < total_attempts and self._backoff > 0:
                time.sleep(self._backoff * (2 ** (attempt - 1)))

        logger.warning(
            "서비스 Webhook 알림 발송 실패 service_id=%s incident_id=%s url=%s error=%s",
            payload.service_id,
            payload.incident_id,
            target.url,
            last_error,
        )
        return WebhookDeliveryResult(
            attempted=True,
            delivered=False,
            target_url=target.url,
            status_code=last_status,
            attempts=attempt,
            alert_id=payload.alert_id,
            error=last_error,
        )

    def _post(self, url: str, body: bytes, headers: dict[str, str]) -> httpx.Response:
        if self._client is not None:
            return self._client.post(url, content=body, headers=headers, timeout=self._timeout)
        with httpx.Client(timeout=self._timeout) as client:
            return client.post(url, content=body, headers=headers)


class RecordingWebhookNotifier:
    """로컬 리플레이/테스트에서 외부 네트워크 호출 없이 발송 내역을 수집하는 발송기."""

    def __init__(self, *, succeed: bool = True, status_code: int = 200) -> None:
        self.succeed = succeed
        self.status_code = status_code
        self.sent: list[tuple[WebhookTarget, ServiceAlertWebhookPayload]] = []

    def send(self, target: WebhookTarget, payload: ServiceAlertWebhookPayload) -> WebhookDeliveryResult:
        if not target.enabled:
            return WebhookDeliveryResult(
                attempted=False,
                delivered=False,
                target_url=target.url,
                alert_id=payload.alert_id,
                skipped_reason="WEBHOOK_DISABLED",
            )
        self.sent.append((target, payload))
        return WebhookDeliveryResult(
            attempted=True,
            delivered=self.succeed,
            target_url=target.url,
            status_code=self.status_code,
            attempts=1,
            alert_id=payload.alert_id,
            error=None if self.succeed else f"Simulated HTTP {self.status_code}",
        )

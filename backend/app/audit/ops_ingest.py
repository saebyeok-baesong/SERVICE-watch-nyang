"""통합 API(ops-api) 보안 이벤트 전송 클라이언트 및 공통 이벤트 1.0 변환기.

SPEC contracts/service-ingest.md · contracts/schemas/common-event-1.0.schema.json 규격을 따릅니다.
- 엔드포인트: POST http://ops-api.watchnyang.svc.cluster.local:8000/api/v1/events
- 인증 헤더: Authorization: Bearer <OPS_INGEST_TOKEN>
- 본문 형식: {"events": [{"event": <공통 이벤트 1.0 (71개 고정 키)>}]}
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import queue
import re
import threading
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

MAX_OPS_BATCH_SIZE = 500
_OPS_EVENT_NS = uuid.UUID("9e3d5b2a-4c1f-4e7a-8b9d-1a2c3e4f5a6b")

_PSEUDONYM_RE = re.compile(r"^[a-z]+_v[0-9]+_[0-9a-f]{64}$")
_EVENT_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
_INCIDENT_ID_RE = re.compile(r"^(INC|INF)-[0-9]{8}-[0-9]{2,3}$")
_ERROR_CODE_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
_SERVICE_NAME_RE = re.compile(r"^[a-z][a-z0-9-]*$")

_VALID_ENVIRONMENTS = frozenset({"production", "development", "local", "test"})
_VALID_SOURCES = frozenset({"application", "container", "cloud", "collector"})
_VALID_CATEGORIES = frozenset({"security", "audit", "infrastructure", "application"})
_VALID_LEVELS = frozenset({"DEBUG", "INFO", "WARN", "ERROR", "FATAL"})
_VALID_OUTCOMES = frozenset({"success", "failure", "unknown"})


def resolve_ops_events_url(url: str) -> str:
    """OPS_INGEST_URL이 베이스 URL이든 /api/v1/events 풀 URL이든 최종 전송 URL로 정규화합니다."""
    trimmed = url.strip().rstrip("/")
    if not trimmed:
        return ""
    if trimmed.endswith("/api/v1/events"):
        return trimmed
    return f"{trimmed}/api/v1/events"


def _hmac_pseudonym(kind: str, raw: str, *, key_version: str = "v1") -> str:
    normalized = raw.strip().lower()
    msg = json.dumps(["audit", settings.audit_tenant_id, kind, normalized], separators=(",", ":")).encode()
    digest = hmac.new(settings.audit_hmac_key.encode(), msg, hashlib.sha256).hexdigest()
    return f"{kind}_{key_version}_{digest}"


def normalize_pseudonym_ref(kind: str, raw: str | None) -> str | None:
    """SPEC 가명 형식(<종류>_v<버전>_<64hex>)을 보장합니다. 원문/타 토큰 형식이면 HMAC 가명으로 변환합니다."""
    if not raw:
        return None
    trimmed = raw.strip()
    if not trimmed:
        return None
    if len(trimmed) <= 80 and _PSEUDONYM_RE.match(trimmed):
        return trimmed
    return _hmac_pseudonym(kind, trimmed)


def normalize_event_id(raw_id: str | None) -> str:
    """UUID 소문자 36자 형식을 보장합니다. 비-UUID 문자열은 결정적 UUIDv5로 변환합니다."""
    if raw_id:
        trimmed = raw_id.strip()
        try:
            return str(uuid.UUID(trimmed)).lower()
        except ValueError:
            return str(uuid.uuid5(_OPS_EVENT_NS, trimmed)).lower()
    return str(uuid.uuid4()).lower()


def format_utc_ms(at: datetime | None) -> str:
    """SPEC 시각 규격(UTC, 밀리초 3자리, Z)으로 포맷합니다."""
    dt = at or datetime.now(UTC)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    else:
        dt = dt.astimezone(UTC)
    return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _opt_str(value: str | None, *, max_len: int) -> str | None:
    if value is None:
        return None
    trimmed = value.strip()
    if not trimmed:
        return None
    return trimmed[:max_len]


def _opt_nonneg_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value >= 0:
        return value
    return None


def _normalize_service_name(service: str | None) -> str:
    candidate = (service or settings.ops_ingest_service or "maemusae-api").strip().lower()
    if candidate and len(candidate) <= 64 and _SERVICE_NAME_RE.match(candidate):
        return candidate
    return "maemusae-api"


def _normalize_environment(env: str | None) -> str:
    candidate = (env or settings.app_env or "production").strip().lower()
    return candidate if candidate in _VALID_ENVIRONMENTS else "production"


def _normalize_category(category: str | None) -> str:
    candidate = (category or "security").strip().lower()
    return candidate if candidate in _VALID_CATEGORIES else "security"


def _normalize_level(level: str | None) -> str:
    candidate = (level or "INFO").strip().upper()
    if candidate == "CRITICAL":
        return "FATAL"
    if candidate == "WARNING":
        return "WARN"
    return candidate if candidate in _VALID_LEVELS else "INFO"


def _normalize_outcome(outcome: str | None) -> str:
    candidate = (outcome or "unknown").strip().lower()
    if candidate == "blocked":
        return "failure"
    return candidate if candidate in _VALID_OUTCOMES else "unknown"


def _normalize_event_name(event_name: str) -> str:
    candidate = event_name.strip().lower()[:64]
    if _EVENT_NAME_RE.match(candidate):
        return candidate
    return "security.event"


def _normalize_incident_id(incident_id: str | None) -> str | None:
    if not incident_id:
        return None
    trimmed = incident_id.strip()
    return trimmed if _INCIDENT_ID_RE.match(trimmed) else None


def _normalize_error_code(error_code: str | None) -> str | None:
    if not error_code:
        return None
    cleaned = re.sub(r"[^A-Z0-9_]+", "_", error_code.strip().upper()).strip("_")[:64]
    return cleaned if cleaned and _ERROR_CODE_RE.match(cleaned) else None


def _empty_infra_block() -> dict[str, Any]:
    return {
        "alert": {
            "name": None,
            "fingerprint": None,
            "severity": None,
            "status": None,
            "group_size": None,
            "deduplicated": None,
        },
        "target": {
            "cluster": None,
            "namespace": None,
            "app": None,
            "container": None,
            "pod": None,
        },
        "deploy": {
            "image": None,
            "previous": None,
            "commit": None,
            "deployed_at": None,
            "by_rollback": None,
        },
        "ai": {
            "node": None,
            "model": None,
            "tokens_in": None,
            "tokens_out": None,
            "usd_micros": None,
            "cache_hit": None,
            "llm_call_id": None,
            "doc_count": None,
            "spent_usd_micros": None,
        },
        "evidence": {
            "has_stacktrace": None,
        },
        "action": {
            "type": None,
            "result": None,
            "pr": None,
        },
        "elapsed_sec": None,
        "reason_code": None,
        "report_hash": None,
    }


def build_common_event_v1(
    *,
    event_name: str,
    event_id: str | None = None,
    occurred_at: datetime | None = None,
    tenant_id: str | None = None,
    service: str | None = None,
    environment: str | None = None,
    source: str = "application",
    category: str = "security",
    level: str = "INFO",
    outcome: str = "unknown",
    request_id: str | None = None,
    incident_id: str | None = None,
    actor_ref: str | None = None,
    error_code: str | None = None,
    rule_id: str | None = None,
    subject_ref: str | None = None,
    ip_ref: str | None = None,
    session_ref: str | None = None,
    resource_type: str | None = None,
    resource_ref: str | None = None,
    failed_count: int | None = None,
    lock_threshold: int | None = None,
    revoked_count: int | None = None,
) -> dict[str, Any]:
    """SPEC 공통 이벤트 형식 1.0(71개 고정 키)에 맞는 보안 이벤트 dict를 생성합니다."""
    norm_source = source if source in _VALID_SOURCES else "application"
    return {
        "schema_version": "1.0",
        "event_id": normalize_event_id(event_id),
        "timestamp": format_utc_ms(occurred_at),
        "tenant_id": _opt_str(tenant_id or settings.audit_tenant_id, max_len=64) or "watchnyang-default",
        "service": _normalize_service_name(service),
        "environment": _normalize_environment(environment),
        "source": norm_source,
        "category": _normalize_category(category),
        "event_name": _normalize_event_name(event_name),
        "level": _normalize_level(level),
        "outcome": _normalize_outcome(outcome),
        "request_id": _opt_str(request_id, max_len=64),
        "incident_id": _normalize_incident_id(incident_id),
        "actor": {"ref": normalize_pseudonym_ref("usr", actor_ref)},
        "error": {"code": _normalize_error_code(error_code)},
        "security": {
            "rule_id": _opt_str(rule_id, max_len=32),
            "subject_ref": normalize_pseudonym_ref("login", subject_ref),
            "ip_ref": normalize_pseudonym_ref("ip", ip_ref),
            "session_ref": normalize_pseudonym_ref("sess", session_ref),
            "resource_type": _opt_str(resource_type, max_len=32),
            "resource_ref": normalize_pseudonym_ref("res", resource_ref),
            "failed_count": _opt_nonneg_int(failed_count),
            "lock_threshold": _opt_nonneg_int(lock_threshold),
            "revoked_count": _opt_nonneg_int(revoked_count),
        },
        "infra": _empty_infra_block(),
        "privacy": {
            "policy_version": "2.0",
            "key_version": "v1",
            "status": "sanitized",
            "methods": ["field_policy", "hmac"],
        },
    }


@dataclass(frozen=True)
class OpsIngestDelivery:
    attempted: bool = False
    delivered: bool = False
    target_url: str | None = None
    status_code: int | None = None
    stored: int = 0
    opened: list[str] = field(default_factory=list)
    error: str | None = None
    skipped_reason: str | None = None


class OpsEventSender(Protocol):
    def send_events(self, events: list[dict[str, Any]]) -> OpsIngestDelivery: ...


class OpsIngestClient:
    """통합 API(POST /api/v1/events) Bearer 토큰 전송 클라이언트."""

    def __init__(
        self,
        *,
        url: str | None = None,
        token: str | None = None,
        timeout_seconds: float | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        raw_url = settings.ops_ingest_url if url is None else url
        raw_token = settings.ops_ingest_token if token is None else token
        self.target_url = resolve_ops_events_url(raw_url)
        self.token = raw_token.strip()
        self.timeout_seconds = (
            settings.ops_ingest_timeout_seconds if timeout_seconds is None else timeout_seconds
        )
        self._client = client

    @property
    def is_configured(self) -> bool:
        return bool(self.target_url and self.token)

    def send_events(self, events: list[dict[str, Any]]) -> OpsIngestDelivery:
        if not events:
            return OpsIngestDelivery(attempted=False, delivered=False, skipped_reason="EMPTY_EVENTS")
        if not self.target_url:
            return OpsIngestDelivery(attempted=False, delivered=False, skipped_reason="OPS_INGEST_URL_NOT_CONFIGURED")
        if not self.token:
            return OpsIngestDelivery(
                attempted=False,
                delivered=False,
                target_url=self.target_url,
                skipped_reason="OPS_INGEST_TOKEN_NOT_CONFIGURED",
            )

        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        }
        total_stored = 0
        all_opened: list[str] = []
        last_status: int | None = None

        for idx in range(0, len(events), MAX_OPS_BATCH_SIZE):
            chunk = events[idx : idx + MAX_OPS_BATCH_SIZE]
            body = {"events": [{"event": ev} for ev in chunk]}
            try:
                resp = self._post(body, headers)
                last_status = resp.status_code
                if 200 <= resp.status_code < 300:
                    try:
                        data = resp.json()
                        if isinstance(data, dict):
                            total_stored += int(data.get("stored", 0))
                            opened = data.get("opened")
                            if isinstance(opened, list):
                                all_opened.extend(str(item) for item in opened)
                    except ValueError:
                        pass
                    continue
                err_msg = f"HTTP {resp.status_code}"
                logger.warning("통합 API 이벤트 전송 실패 url=%s status=%s", self.target_url, resp.status_code)
                return OpsIngestDelivery(
                    attempted=True,
                    delivered=False,
                    target_url=self.target_url,
                    status_code=last_status,
                    stored=total_stored,
                    opened=all_opened,
                    error=err_msg,
                )
            except httpx.HTTPError as exc:
                err_msg = f"{type(exc).__name__}: {exc}"
                logger.warning("통합 API 이벤트 전송 오류 url=%s error=%s", self.target_url, err_msg)
                return OpsIngestDelivery(
                    attempted=True,
                    delivered=False,
                    target_url=self.target_url,
                    status_code=last_status,
                    stored=total_stored,
                    opened=all_opened,
                    error=err_msg,
                )

        return OpsIngestDelivery(
            attempted=True,
            delivered=True,
            target_url=self.target_url,
            status_code=last_status,
            stored=total_stored,
            opened=all_opened,
        )

    def _post(self, body: dict[str, Any], headers: dict[str, str]) -> httpx.Response:
        if self._client is not None:
            return self._client.post(self.target_url, json=body, headers=headers, timeout=self.timeout_seconds)
        with httpx.Client(timeout=self.timeout_seconds) as client:
            return client.post(self.target_url, json=body, headers=headers)


class BackgroundOpsIngestQueue:
    """사용자 요청을 막지 않고 통합 API로 보안 이벤트를 비동기 배치 전송하는 상한 큐."""

    def __init__(self, *, maxsize: int = 1000, flush_interval: float = 0.5, batch_limit: int = 100) -> None:
        self._queue: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=maxsize)
        self._flush_interval = flush_interval
        self._batch_limit = min(batch_limit, MAX_OPS_BATCH_SIZE)
        self._lock = threading.Lock()
        self._worker: threading.Thread | None = None

    def enqueue(self, event: dict[str, Any]) -> bool:
        if not (settings.ops_ingest_url.strip() and settings.ops_ingest_token.strip()):
            return False
        self._ensure_worker()
        try:
            self._queue.put_nowait(event)
            return True
        except queue.Full:
            logger.warning("통합 API 전송 큐 가득 참 — 이벤트 드롭 event_name=%s", event.get("event_name"))
            return False

    def _ensure_worker(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            return
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                return
            worker = threading.Thread(target=self._run, name="ops-ingest-sender", daemon=True)
            worker.start()
            self._worker = worker

    def _run(self) -> None:
        while True:
            first = self._queue.get()
            batch = [first]
            while len(batch) < self._batch_limit:
                try:
                    batch.append(self._queue.get(timeout=self._flush_interval))
                except queue.Empty:
                    break
            try:
                OpsIngestClient().send_events(batch)
            except Exception as exc:  # noqa: BLE001
                logger.warning("통합 API 백그라운드 전송 예외: %s", exc)


_background_queue = BackgroundOpsIngestQueue()


def enqueue_ops_event(event: dict[str, Any]) -> bool:
    """감사 로그 등 요청 경로에서 논블로킹으로 통합 API 전송 큐에 적재합니다."""
    return _background_queue.enqueue(event)

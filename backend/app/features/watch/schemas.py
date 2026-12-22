"""WatchNyang v3 단건 보안 로그 유입, 룰 평가 결과, 서비스 Webhook 알림 스키마."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

Severity = Literal["P1", "P2", "P3", "P4"]
PolicyAction = Literal["Pass", "Audit", "Block"]
EventOutcome = Literal["success", "failure", "blocked"]
EventLevel = Literal["INFO", "WARN", "ERROR", "CRITICAL"]

_FORBIDDEN_RAW_KEYS = frozenset(
    {
        "password",
        "passwd",
        "raw_prompt",
        "prompt",
        "authorization",
        "access_token",
        "refresh_token",
        "secret_key",
        "ssn",
        "resident_number",
    }
)


class EventActor(BaseModel):
    model_config = ConfigDict(extra="allow")

    ref: str | None = None
    role: str | None = None
    dept: str | None = None


class EventSubject(BaseModel):
    model_config = ConfigDict(extra="allow")

    login_ref: str | None = None


class EventIP(BaseModel):
    model_config = ConfigDict(extra="allow")

    ref: str | None = None
    is_known_ip: bool = False


class EventResource(BaseModel):
    model_config = ConfigDict(extra="allow")

    type: str | None = None
    ref: str | None = None
    criticality: str | None = None
    owner_team: str | None = None


class EventError(BaseModel):
    model_config = ConfigDict(extra="allow")

    code: str | None = None


class EventChange(BaseModel):
    model_config = ConfigDict(extra="allow")

    type: str | None = None
    before: str | None = None
    after: str | None = None


class EventLLMMetrics(BaseModel):
    model_config = ConfigDict(extra="allow")

    violation_type: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int | None = None
    http_status: int | None = None
    masked_entities: dict[str, int] | None = None


class EventPrivacy(BaseModel):
    model_config = ConfigDict(extra="allow")

    policy_version: str = "3.0"
    status: str = "sanitized"
    methods: list[str] = Field(default_factory=list)


class SecurityEventIn(BaseModel):
    """단건 유입 보안 이벤트 (v3 표준 + v2 리플레이 호환)."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_version: str = "3.0"
    event_id: str = Field(default_factory=lambda: str(uuid4()))
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    service_id: str = Field(
        default="maemusae",
        validation_alias=AliasChoices("service_id", "service"),
    )
    ingest_source: str = "live_service"
    environment: str = "production"
    category: str = "security"
    event_name: str
    level: EventLevel = "INFO"
    outcome: EventOutcome = "success"
    policy_action: PolicyAction = "Pass"
    request_id: str | None = None
    actor: EventActor | None = None
    subject: EventSubject | None = None
    ip: EventIP | None = None
    resource: EventResource | None = None
    rule_id: str | None = None
    severity: Severity | None = None
    severity_before: Severity | None = None
    incident_id: str | None = None
    error: EventError | None = None
    reason_code: str | None = None
    change: EventChange | None = None
    llm_metrics: EventLLMMetrics | None = None
    report_hash: str | None = None
    meta: dict[str, Any] = Field(default_factory=dict)
    privacy: EventPrivacy = Field(default_factory=EventPrivacy)

    @field_validator("timestamp", mode="after")
    @classmethod
    def _ensure_tz_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def _forbid_plaintext_secrets_in_meta(self) -> SecurityEventIn:
        bad_keys = [k for k in self.meta if k.lower() in _FORBIDDEN_RAW_KEYS]
        if bad_keys:
            raise ValueError(f"Zero-PII 위반: meta에 금지된 원문 키가 포함되어 있습니다: {', '.join(bad_keys)}")
        return self


class WebhookDeliveryResult(BaseModel):
    """서비스 Webhook 발송 결과."""

    attempted: bool = False
    delivered: bool = False
    target_url: str | None = None
    status_code: int | None = None
    attempts: int = 0
    alert_id: str | None = None
    error: str | None = None
    skipped_reason: str | None = None


class OpsIngestResult(BaseModel):
    """통합 API(POST /api/v1/events) 보안 이벤트 전송 결과."""

    attempted: bool = False
    delivered: bool = False
    target_url: str | None = None
    status_code: int | None = None
    stored: int = 0
    opened: list[str] = Field(default_factory=list)
    error: str | None = None
    skipped_reason: str | None = None


class ServiceAlertWebhookPayload(BaseModel):
    """대상 서비스로 전송되는 표준 보안 경보 Webhook 페이로드."""

    schema_version: str = "3.0"
    alert_id: str = Field(default_factory=lambda: str(uuid4()))
    alert_type: Literal["incident.opened", "incident.escalated"]
    response_mode: Literal["ALERT_AND_RECOMMENDATION_ONLY"] = "ALERT_AND_RECOMMENDATION_ONLY"
    occurred_at: datetime
    sent_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    service_id: str
    incident_id: str
    rule_id: str
    rule_name: str
    domain: str
    severity: Severity
    severity_before: Severity | None = None
    reason_code: str
    summary: str
    subject_ref: str | None = None
    ip_ref: str | None = None
    resource_ref: str | None = None
    metrics: dict[str, Any] = Field(default_factory=dict)
    evidence_event_ids: list[str] = Field(default_factory=list)
    recommended_actions: list[str] = Field(default_factory=list)
    detail_url: str | None = None


class RuleEvaluationResult(BaseModel):
    """단건 로그 1건에 대한 실시간 룰셋 평가 결과."""

    event_id: str
    service_id: str
    event_name: str
    occurred_at: datetime
    duplicate: bool = False
    matched: bool = False
    rule_id: str | None = None
    rule_name: str | None = None
    domain: str | None = None
    severity: Severity | None = None
    severity_before: Severity | None = None
    threshold_crossed: bool = False
    escalated: bool = False
    reason_code: str | None = None
    policy_action: PolicyAction | None = None
    window_counts: dict[str, int] = Field(default_factory=dict)
    incident_id: str | None = None
    incident_created: bool = False
    should_notify: bool = False
    alert_type: Literal["incident.opened", "incident.escalated"] | None = None
    alert_suppressed_reason: str | None = None
    summary: str | None = None
    evidence_event_ids: list[str] = Field(default_factory=list)
    recommended_actions: list[str] = Field(default_factory=list)
    detail_url: str | None = None
    ops_ingest: OpsIngestResult = Field(default_factory=OpsIngestResult)
    webhook: WebhookDeliveryResult = Field(default_factory=WebhookDeliveryResult)


class SecurityIncidentView(BaseModel):
    """실시간 룰 엔진이 생성·추적 중인 보안 사건 상태."""

    incident_id: str
    service_id: str
    rule_id: str
    rule_name: str
    domain: str
    group_key: str
    severity: Severity
    opened_at: datetime
    last_event_at: datetime
    event_count: int
    alert_count: int
    last_alerted_severity: Severity | None = None
    evidence_event_ids: list[str] = Field(default_factory=list)


class WebhookTargetUpsert(BaseModel):
    """서비스별 알림 수신 Webhook 등록/수정 요청."""

    url: str = Field(..., min_length=1, description="알림을 수신할 대상 서비스 Webhook URL (http/https)")
    secret: str | None = Field(default=None, description="HMAC-SHA256 서명용 공유 시크릿 (비우면 서버 기본값 사용)")
    enabled: bool = True
    notify_severities: list[Severity] | None = Field(
        default=None,
        description="알림 발송 등급 필터 (비우면 기본값 P1, P2)",
    )

    @field_validator("url")
    @classmethod
    def _validate_http_url(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed.startswith(("http://", "https://")):
            raise ValueError("Webhook URL은 http:// 또는 https://로 시작해야 합니다.")
        return trimmed


class WebhookTargetView(BaseModel):
    """등록된 서비스 Webhook 조회 응답 (시크릿 원문은 숨김)."""

    service_id: str
    url: str
    enabled: bool
    has_secret: bool
    notify_severities: list[Severity]


class BatchIngestRequest(BaseModel):
    """여러 건의 로그를 순서대로 1건씩 평가하기 위한 배치 요청."""

    events: list[SecurityEventIn] = Field(..., min_length=1, max_length=500)


class BatchIngestResponse(BaseModel):
    """배치 순차 평가 요약 응답."""

    total: int
    matched_count: int
    incidents_opened: int
    ops_ingested: int = 0
    alerts_dispatched: int
    results: list[RuleEvaluationResult]

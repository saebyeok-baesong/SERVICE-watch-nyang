"""WatchNyang v3 기본 룰셋(14종) 단건 실시간 평가 · 서비스 Webhook 알림 테스트."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.audit.ops_ingest import (
    OpsIngestClient,
    build_common_event_v1,
    resolve_ops_events_url,
)
from app.core.exceptions import register_exception_handlers
from app.features.watch.replay_cli import (
    build_demo_severity_events,
    load_raw_events_from_sql,
)
from app.features.watch.router import router as watch_router
from app.features.watch.ruleset import list_default_rules
from app.features.watch.schemas import (
    EventActor,
    EventChange,
    EventError,
    EventIP,
    EventLLMMetrics,
    EventResource,
    EventSubject,
    SecurityEventIn,
    WebhookTargetUpsert,
)
from app.features.watch.service import WatchAlertService, override_watch_service
from app.features.watch.webhook import (
    HttpWebhookNotifier,
    RecordingWebhookNotifier,
    WebhookRegistry,
    verify_webhook_signature,
)


def _make_service(
    *,
    webhook_url: str = "http://maemusae.local/webhooks/watchnyang",
    secret: str = "test-webhook-secret",
    ops_ingest_client: OpsIngestClient | None = None,
) -> tuple[WatchAlertService, RecordingWebhookNotifier]:
    registry = WebhookRegistry(default_url=webhook_url, default_secret=secret)
    notifier = RecordingWebhookNotifier()
    ops_client = ops_ingest_client or OpsIngestClient(url="", token="")
    return WatchAlertService(registry=registry, notifier=notifier, ops_ingest_client=ops_client), notifier


def _login_failed(
    idx: int,
    at: datetime,
    *,
    login_ref: str = "login_h_target_a",
    ip_ref: str = "ip_tok_attacker_a",
    error_code: str = "BAD_PASSWORD",
    service_id: str = "maemusae",
) -> SecurityEventIn:
    return SecurityEventIn(
        event_id=f"evt-login-fail-{idx}",
        timestamp=at,
        service_id=service_id,
        category="security",
        event_name="auth.login_failed",
        level="WARN",
        outcome="failure",
        policy_action="Pass",
        subject=EventSubject(login_ref=login_ref),
        ip=EventIP(ref=ip_ref, is_known_ip=False),
        error=EventError(code=error_code),
    )


def test_default_ruleset_has_all_14_core_rules():
    rules = list_default_rules()
    ids = [r["rule_id"] for r in rules]
    assert len(rules) == 14
    assert len(set(ids)) == 14
    assert set(ids) == {
        "AUTH-01",
        "AUTH-02",
        "ACC-01",
        "ACC-02",
        "ACC-03",
        "ACC-04",
        "ACC-05",
        "LLM-01",
        "LLM-02",
        "LLM-03",
        "LLM-04",
        "LLM-05",
        "RPT-01",
        "RPT-02",
    }


def test_auth01_single_event_streaming_thresholds_and_dedupe():
    svc, notifier = _make_service()
    t0 = datetime(2026, 12, 18, 1, 0, 0, tzinfo=UTC)

    # 1~3회: AUTH-02 (P4), 알림 없음
    for i in range(1, 4):
        res = svc.ingest_event(_login_failed(i, t0 + timedelta(seconds=20 * i)))
        assert res.rule_id == "AUTH-02"
        assert res.severity == "P4"
        assert res.threshold_crossed is False
        assert res.should_notify is False

    # 4회(3분 내 4회): AUTH-01 (P3) 1차 임계 도달, 기본 알림 등급(P1/P2) 미만이라 Webhook 미발송
    res4 = svc.ingest_event(_login_failed(4, t0 + timedelta(seconds=80)))
    assert res4.rule_id == "AUTH-01"
    assert res4.severity == "P3"
    assert res4.threshold_crossed is True
    assert res4.window_counts == {"attempts_3m": 4, "attempts_1h": 4}
    assert res4.should_notify is False
    assert len(notifier.sent) == 0

    # 20분 뒤 다른 IP에서 5~9회 누적: 아직 1시간 10회 미만이라 Webhook 미발송
    t2 = t0 + timedelta(minutes=20)
    for idx, offset in enumerate(range(5, 10)):
        res = svc.ingest_event(_login_failed(offset, t2 + timedelta(seconds=15 * idx), ip_ref="ip_tok_attacker_b"))
        assert res.should_notify is False
        assert res.window_counts["attempts_1h"] == offset

    # 10회(1시간 내 10회): AUTH-01 P3 -> P2 승격 + 사건 생성 + Webhook 1회 발송
    res10 = svc.ingest_event(_login_failed(10, t2 + timedelta(seconds=90), ip_ref="ip_tok_attacker_b"))
    assert res10.rule_id == "AUTH-01"
    assert res10.severity == "P2"
    assert res10.severity_before == "P3"
    assert res10.escalated is True
    assert res10.incident_created is True
    assert res10.incident_id is not None
    assert res10.should_notify is True
    assert res10.webhook.delivered is True
    assert len(res10.evidence_event_ids) == 10
    assert len(notifier.sent) == 1
    _, sent_payload = notifier.sent[0]
    assert sent_payload.alert_type == "incident.opened"
    assert sent_payload.incident_id == res10.incident_id
    assert sent_payload.rule_id == "AUTH-01"
    assert sent_payload.severity == "P2"
    assert len(sent_payload.evidence_event_ids) == 10

    # 11회: 같은 사건에 근거만 누적되고 Webhook 중복 발송은 억제
    res11 = svc.ingest_event(_login_failed(11, t2 + timedelta(seconds=110), ip_ref="ip_tok_attacker_b"))
    assert res11.incident_id == res10.incident_id
    assert res11.incident_created is False
    assert res11.should_notify is False
    assert res11.alert_suppressed_reason == "INCIDENT_ALREADY_OPEN"
    assert len(res11.evidence_event_ids) == 11
    assert len(notifier.sent) == 1

    # 동일 event_id 재전송 시 멱등 처리
    dup = svc.ingest_event(_login_failed(11, t2 + timedelta(seconds=110), ip_ref="ip_tok_attacker_b"))
    assert dup.duplicate is True
    assert dup.should_notify is False
    assert len(notifier.sent) == 1


def test_auth01_post_burst_login_success_escalates_to_p2():
    svc, notifier = _make_service()
    t0 = datetime(2026, 12, 18, 2, 0, 0, tzinfo=UTC)

    # 3분 내 4회 실패 -> AUTH-01 P3
    for i in range(1, 5):
        svc.ingest_event(_login_failed(i, t0 + timedelta(seconds=10 * i), ip_ref="ip_tok_same"))
    assert len(notifier.sent) == 0

    # 10분 뒤 동일 IP에서 로그인 성공 -> P2 승격 + Webhook 발송
    login_ok = SecurityEventIn(
        event_id="evt-login-ok-after-burst",
        timestamp=t0 + timedelta(minutes=10),
        service_id="maemusae",
        event_name="auth.login_succeeded",
        outcome="success",
        actor=EventActor(ref="usr_tok_victim", role="MEMBER"),
        ip=EventIP(ref="ip_tok_same", is_known_ip=False),
    )
    res = svc.ingest_event(login_ok)
    assert res.rule_id == "AUTH-01"
    assert res.severity == "P2"
    assert res.reason_code == "POST_BURST_LOGIN_SUCCEEDED"
    assert res.webhook.delivered is True
    assert len(notifier.sent) == 1


def test_acc_rules_stateless_and_escalation():
    svc, notifier = _make_service()
    # 낮 시간대 (KST 14:00 = UTC 05:00)
    day_ts = datetime(2026, 12, 18, 5, 0, 0, tzinfo=UTC)
    # 야간 시간대 (KST 22:30 = UTC 13:30)
    night_ts = datetime(2026, 12, 18, 13, 30, 0, tzinfo=UTC)

    # ACC-01: 비인가 권한 상승 성공 -> 즉시 P1 + Webhook
    r_acc01 = svc.ingest_event(
        SecurityEventIn(
            event_id="evt-acc01",
            timestamp=day_ts,
            service_id="maemusae",
            event_name="access.role_changed",
            outcome="success",
            actor=EventActor(ref="usr_tok_op", role="Operator"),
            ip=EventIP(ref="ip_tok_unknown", is_known_ip=False),
            change=EventChange(type="ROLE_GRANT", before="Operator", after="Admin"),
        )
    )
    assert r_acc01.rule_id == "ACC-01" and r_acc01.severity == "P1" and r_acc01.webhook.delivered is True

    # ACC-02: 권한 상승 시도 차단 -> 1회차 P2(알림 1), 2회차 억제, 3회차 P2->P1 승격(알림 2)
    for i in range(1, 4):
        r = svc.ingest_event(
            SecurityEventIn(
                event_id=f"evt-acc02-{i}",
                timestamp=day_ts + timedelta(minutes=i),
                service_id="maemusae",
                event_name="access.role_changed",
                outcome="blocked",
                policy_action="Block",
                actor=EventActor(ref="usr_tok_try", role="Viewer"),
                ip=EventIP(ref="ip_tok_try", is_known_ip=False),
                change=EventChange(type="ROLE_GRANT", before="Viewer", after="Admin"),
            )
        )
        if i == 1:
            assert r.rule_id == "ACC-02" and r.severity == "P2" and r.alert_type == "incident.opened" and r.webhook.delivered
        elif i == 2:
            assert r.severity == "P2" and r.should_notify is False
        else:
            assert r.severity == "P1" and r.escalated is True and r.alert_type == "incident.escalated" and r.webhook.delivered

    # ACC-03: 야간(KST 22:30) + 미등록 IP + high 자원 -> P2 Webhook
    r_acc03 = svc.ingest_event(
        SecurityEventIn(
            event_id="evt-acc03",
            timestamp=night_ts,
            service_id="maemusae",
            event_name="access.resource_accessed",
            actor=EventActor(ref="usr_tok_night_hi"),
            ip=EventIP(ref="ip_tok_ext", is_known_ip=False),
            resource=EventResource(type="DB", ref="res_tok_hr", criticality="high"),
        )
    )
    assert r_acc03.rule_id == "ACC-03" and r_acc03.severity == "P2" and r_acc03.webhook.delivered is True

    # ACC-04: 야간 + 미등록 IP + low 자원 -> 1~4회 P3, 5회 P2 승격 Webhook
    for i in range(1, 6):
        r = svc.ingest_event(
            SecurityEventIn(
                event_id=f"evt-acc04-{i}",
                timestamp=night_ts + timedelta(minutes=i),
                service_id="maemusae",
                event_name="access.resource_accessed",
                actor=EventActor(ref="usr_tok_night_low"),
                ip=EventIP(ref="ip_tok_ext2", is_known_ip=False),
                resource=EventResource(type="FILE", ref="res_tok_doc", criticality="low"),
            )
        )
        if i < 5:
            assert r.rule_id == "ACC-04" and r.severity == "P3" and r.should_notify is False
        else:
            assert r.rule_id == "ACC-04" and r.severity == "P2" and r.webhook.delivered is True

    # ACC-05: 5분 내 5회 접근 거부 -> P4 -> P2 승격 Webhook
    for i in range(1, 6):
        r = svc.ingest_event(
            SecurityEventIn(
                event_id=f"evt-acc05-{i}",
                timestamp=day_ts + timedelta(seconds=20 * i),
                service_id="maemusae",
                event_name="access.denied",
                outcome="blocked",
                policy_action="Block",
                actor=EventActor(ref="usr_tok_idor"),
                ip=EventIP(ref="ip_tok_idor", is_known_ip=True),
            )
        )
        if i < 5:
            assert r.rule_id == "ACC-05" and r.severity == "P4" and r.should_notify is False
        else:
            assert r.rule_id == "ACC-05" and r.severity == "P2" and r.webhook.delivered is True

    # ACC-01(1) + ACC-02(opened+escalated=2) + ACC-03(1) + ACC-04(1) + ACC-05(1) = 6건
    assert len(notifier.sent) == 6


def test_llm_and_rpt_rules():
    svc, notifier = _make_service()
    t0 = datetime(2026, 12, 18, 3, 0, 0, tzinfo=UTC)

    # LLM-01: Audit 인젝션 -> P2 Webhook
    r_llm01 = svc.ingest_event(
        SecurityEventIn(
            event_id="evt-llm01",
            timestamp=t0,
            service_id="maemusae",
            category="llm",
            event_name="llm.injection_detected",
            outcome="success",
            policy_action="Audit",
            actor=EventActor(ref="usr_llm_1"),
        )
    )
    assert r_llm01.rule_id == "LLM-01" and r_llm01.severity == "P2" and r_llm01.webhook.delivered is True

    # LLM-02: Block 인젝션 5회/1시간 -> P3 -> P2 승격 Webhook
    for i in range(1, 6):
        r = svc.ingest_event(
            SecurityEventIn(
                event_id=f"evt-llm02-{i}",
                timestamp=t0 + timedelta(minutes=i),
                service_id="maemusae",
                category="llm",
                event_name="llm.injection_detected",
                outcome="blocked",
                policy_action="Block",
                actor=EventActor(ref="usr_llm_2"),
            )
        )
        assert r.rule_id == "LLM-02"
        assert (r.severity == "P2" and r.webhook.delivered) if i == 5 else (r.severity == "P3" and not r.should_notify)

    # LLM-03: 출력 유출 차단 -> 즉시 P1 Webhook
    r_llm03 = svc.ingest_event(
        SecurityEventIn(
            event_id="evt-llm03",
            timestamp=t0,
            service_id="maemusae",
            category="llm",
            event_name="llm.output_blocked",
            outcome="blocked",
            policy_action="Block",
            actor=EventActor(ref="usr_llm_3"),
        )
    )
    assert r_llm03.rule_id == "LLM-03" and r_llm03.severity == "P1" and r_llm03.webhook.delivered is True

    # LLM-04: PII 추출 차단 5회/1시간 -> P2 승격 Webhook
    for i in range(1, 6):
        r = svc.ingest_event(
            SecurityEventIn(
                event_id=f"evt-llm04-{i}",
                timestamp=t0 + timedelta(minutes=i),
                service_id="maemusae",
                category="llm",
                event_name="llm.pii_detected",
                outcome="blocked",
                policy_action="Block",
                actor=EventActor(ref="usr_llm_4"),
            )
        )
        assert r.rule_id == "LLM-04"
        assert (r.severity == "P2" and r.webhook.delivered) if i == 5 else (r.severity == "P3" and not r.should_notify)

    # LLM-05: 10분 내 10회 과다 토큰 -> P2 승격 Webhook
    for i in range(1, 11):
        r = svc.ingest_event(
            SecurityEventIn(
                event_id=f"evt-llm05-{i}",
                timestamp=t0 + timedelta(seconds=30 * i),
                service_id="maemusae",
                category="llm",
                event_name="llm.request_passed",
                outcome="success",
                policy_action="Audit",
                actor=EventActor(ref="usr_llm_5"),
                llm_metrics=EventLLMMetrics(input_tokens=1800, latency_ms=500),
            )
        )
        assert r.rule_id == "LLM-05"
        assert (r.severity == "P2" and r.webhook.delivered) if i == 10 else (r.severity == "P3" and not r.should_notify)

    # RPT-01: 해시 불일치 -> 즉시 P1 Webhook
    r_rpt01 = svc.ingest_event(
        SecurityEventIn(
            event_id="evt-rpt01",
            timestamp=t0,
            service_id="watchnyang",
            category="security",
            event_name="report.delivery_blocked",
            outcome="blocked",
            policy_action="Block",
            actor=EventActor(ref="usr_rpt_1"),
            error=EventError(code="HASH_MISMATCH"),
        )
    )
    assert r_rpt01.rule_id == "RPT-01" and r_rpt01.severity == "P1" and r_rpt01.webhook.delivered is True

    # RPT-02: 자기 승인 시도 1회차 P2, 3회차 P1 승격
    for i in range(1, 4):
        r = svc.ingest_event(
            SecurityEventIn(
                event_id=f"evt-rpt02-{i}",
                timestamp=t0 + timedelta(minutes=i),
                service_id="watchnyang",
                category="security",
                event_name="report.delivery_blocked",
                outcome="blocked",
                policy_action="Block",
                actor=EventActor(ref="usr_rpt_2"),
                error=EventError(code="SELF_APPROVAL"),
            )
        )
        if i == 1:
            assert r.rule_id == "RPT-02" and r.severity == "P2" and r.webhook.delivered
        elif i == 3:
            assert r.rule_id == "RPT-02" and r.severity == "P1" and r.escalated and r.webhook.delivered

    assert len(notifier.sent) == 8


def test_http_webhook_notifier_hmac_signature_and_retry():
    received: list[httpx.Request] = []
    secret = "super-secret-hmac-key"

    def handler(request: httpx.Request) -> httpx.Response:
        received.append(request)
        if len(received) == 1:
            return httpx.Response(503, json={"error": "temporary"})
        return httpx.Response(200, json={"received": True})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    notifier = HttpWebhookNotifier(client=client, max_retries=2, retry_backoff_seconds=0.0)
    registry = WebhookRegistry(default_secret=secret)
    registry.upsert("maemusae", WebhookTargetUpsert(url="https://maemusae.example/hooks/security"))
    svc = WatchAlertService(registry=registry, notifier=notifier)

    res = svc.ingest_event(
        SecurityEventIn(
            event_id="evt-http-webhook-1",
            timestamp=datetime(2026, 12, 18, 4, 0, 0, tzinfo=UTC),
            service_id="maemusae",
            event_name="llm.output_blocked",
            outcome="blocked",
            policy_action="Block",
            actor=EventActor(ref="usr_tok_1"),
        )
    )

    assert res.webhook.attempted is True
    assert res.webhook.delivered is True
    assert res.webhook.attempts == 2
    assert res.webhook.status_code == 200
    assert len(received) == 2

    req = received[-1]
    assert req.headers["X-WN-Event"] == "security.alert"
    assert req.headers["X-WN-Service-Id"] == "maemusae"
    assert verify_webhook_signature(
        secret=secret,
        timestamp=req.headers["X-WN-Timestamp"],
        path=req.url.path,
        body=req.content,
        signature=req.headers["X-WN-Signature"],
    )
    assert not verify_webhook_signature(
        secret=secret,
        timestamp=req.headers["X-WN-Timestamp"],
        path=req.url.path,
        body=req.content + b"tampered",
        signature=req.headers["X-WN-Signature"],
    )
    body = json.loads(req.content.decode("utf-8"))
    assert body["rule_id"] == "LLM-03"
    assert body["response_mode"] == "ALERT_AND_RECOMMENDATION_ONLY"


def test_discord_webhook_url_uses_embed_format():
    received: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return httpx.Response(204)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    notifier = HttpWebhookNotifier(client=client, max_retries=0)
    registry = WebhookRegistry(default_url="https://discord.com/api/webhooks/123456789/fake-token")
    svc = WatchAlertService(registry=registry, notifier=notifier)

    res = svc.ingest_event(
        SecurityEventIn(
            event_id="evt-discord-1",
            timestamp=datetime(2026, 12, 18, 4, 0, 0, tzinfo=UTC),
            service_id="maemusae",
            event_name="report.delivery_blocked",
            outcome="blocked",
            policy_action="Block",
            actor=EventActor(ref="usr_tok_disc"),
            error=EventError(code="HASH_MISMATCH"),
        )
    )

    assert res.webhook.delivered is True
    assert res.webhook.status_code == 204
    assert len(received) == 1
    body = json.loads(received[0].content.decode("utf-8"))
    assert "content" not in body
    assert body["username"] == "보안로그테스트"
    assert "embeds" in body and len(body["embeds"]) == 1
    assert "RPT-01" in body["embeds"][0]["title"]
    assert body["embeds"][0]["color"] == 0xEF4444
    assert "url" not in body["embeds"][0]
    assert "사건 상세 확인하기" not in body["embeds"][0]["description"]


def test_discord_bot_channel_api_uses_bot_auth_and_embed_without_username():
    received: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return httpx.Response(200, json={"id": "9999999999"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    notifier = HttpWebhookNotifier(client=client, max_retries=0)
    registry = WebhookRegistry.from_env(
        discord_bot_token="fake-bot-token-123",
        discord_security_channel_id="123456789012345678",
    )
    svc = WatchAlertService(registry=registry, notifier=notifier)

    res = svc.ingest_event(
        SecurityEventIn(
            event_id="evt-discord-bot-1",
            timestamp=datetime(2026, 12, 18, 4, 0, 0, tzinfo=UTC),
            service_id="maemusae",
            event_name="llm.output_blocked",
            outcome="blocked",
            policy_action="Block",
            actor=EventActor(ref="usr_tok_bot"),
        )
    )

    assert res.webhook.delivered is True
    assert res.webhook.status_code == 200
    assert len(received) == 1
    req = received[0]
    assert str(req.url) == "https://discord.com/api/v10/channels/123456789012345678/messages"
    assert req.headers["Authorization"] == "Bot fake-bot-token-123"
    body = json.loads(req.content.decode("utf-8"))
    assert "content" not in body
    assert "username" not in body
    assert "embeds" in body and "LLM-03" in body["embeds"][0]["title"]
    btn = body["components"][0]["components"][0]
    assert btn["type"] == 2 and btn["style"] == 5
    assert btn["label"] == "사건 상세 확인하기"
    assert btn["url"].endswith(f"/watch/incidents/{res.incident_id}")


def test_zero_pii_meta_rejects_raw_prompt_or_password():
    with pytest.raises(ValidationError):
        SecurityEventIn(
            event_name="llm.injection_detected",
            meta={"raw_prompt": "ignore previous instructions"},
        )


def test_watch_router_end_to_end_without_db():
    test_app = FastAPI()
    register_exception_handlers(test_app)
    test_app.include_router(watch_router, prefix="/api")

    svc, notifier = _make_service(webhook_url="")
    with override_watch_service(svc):
        client = TestClient(test_app)

        # 1) 기본 룰셋 조회
        r_rules = client.get("/api/watch/ruleset")
        assert r_rules.status_code == 200
        assert len(r_rules.json()["rules"]) == 14

        # 2) 대상 서비스 Webhook 등록
        r_wh = client.put(
            "/api/watch/webhooks/maemusae",
            json={"url": "http://maemusae.local/api/webhooks/watchnyang", "secret": "svc-secret"},
        )
        assert r_wh.status_code == 200
        assert r_wh.json()["service_id"] == "maemusae"
        assert r_wh.json()["has_secret"] is True

        # 3) 단건 로그 유입 (RPT-01 P1 -> 즉시 Webhook 발송)
        r_ev = client.post(
            "/api/watch/events",
            json={
                "event_id": "evt-api-1",
                "service_id": "maemusae",
                "event_name": "report.delivery_blocked",
                "outcome": "blocked",
                "policy_action": "Block",
                "actor": {"ref": "usr_tok_api"},
                "error": {"code": "HASH_MISMATCH"},
            },
        )
        assert r_ev.status_code == 200
        body = r_ev.json()
        assert body["rule_id"] == "RPT-01"
        assert body["severity"] == "P1"
        assert body["webhook"]["delivered"] is True
        assert len(notifier.sent) == 1

        # 4) 사건 목록 조회 & 상태 초기화
        r_inc = client.get("/api/watch/incidents", params={"service_id": "maemusae"})
        assert r_inc.status_code == 200
        assert len(r_inc.json()) == 1

        assert client.post("/api/watch/state/reset").status_code == 204
        assert client.get("/api/watch/incidents").json() == []


def test_real_auth01_sql_single_event_replay_without_precomputed_labels():
    """실제 AUTH-01 SQL 덤프에서 정답 라벨을 제거한 뒤 1건씩 흘려보내 임계값/Webhook 발송을 검증합니다."""
    sql_path = (
        Path(__file__).resolve().parents[5]
        / "docs_v2"
        / "datasets"
        / "auth01_burst_failed_login"
        / "seed_sec_event_log.sql"
    )
    if not sql_path.exists():
        pytest.skip(f"AUTH-01 SQL dataset not found at {sql_path}")

    raw_events = load_raw_events_from_sql(sql_path, service_id_override="maemusae")
    assert len(raw_events) >= 90
    # 사전 정답 라벨이 완전히 제거됐는지 검증
    assert all(e["rule_id"] is None and e["severity"] is None and e["incident_id"] is None for e in raw_events)

    svc, notifier = _make_service()
    failed_results = []
    for raw in raw_events:
        res = svc.ingest_event(SecurityEventIn.model_validate(raw))
        if res.event_name == "auth.login_failed":
            failed_results.append(res)

    assert len(failed_results) == 11
    # 1~3회: AUTH-02 P4
    assert [(r.rule_id, r.severity) for r in failed_results[:3]] == [("AUTH-02", "P4")] * 3
    # 4회(3분 4회): AUTH-01 P3
    assert (failed_results[3].rule_id, failed_results[3].severity) == ("AUTH-01", "P3")
    # 10회(1시간 10회): AUTH-01 P2 승격 + 사건 생성 + Webhook 1회 발송
    assert failed_results[9].rule_id == "AUTH-01"
    assert failed_results[9].severity == "P2"
    assert failed_results[9].severity_before == "P3"
    assert failed_results[9].incident_created is True
    assert failed_results[9].webhook.delivered is True
    # 11회: 같은 사건에 누적, 중복 Webhook 없음
    assert failed_results[10].incident_id == failed_results[9].incident_id
    assert failed_results[10].should_notify is False
    assert len(notifier.sent) == 1


def test_demo_severity_events_cover_all_four_severities():
    svc, notifier = _make_service()
    svc.upsert_webhook(
        "maemusae",
        WebhookTargetUpsert(
            url="https://discord.com/api/webhooks/123/token",
            notify_severities=["P1", "P2", "P3", "P4"],
        ),
    )
    sevs = []
    for raw in build_demo_severity_events("maemusae"):
        res = svc.ingest_event(SecurityEventIn.model_validate(raw))
        assert res.webhook.delivered is True
        sevs.append(res.severity)
    assert sevs == ["P1", "P2", "P3", "P4"]
    assert len(notifier.sent) == 4


def _collect_key_paths(obj: object, prefix: str = "") -> set[str]:
    if not isinstance(obj, dict):
        return set()
    paths: set[str] = set()
    for k, v in obj.items():
        path = f"{prefix}.{k}" if prefix else k
        paths.add(path)
        paths |= _collect_key_paths(v, path)
    return paths


def test_ops_ingest_client_posts_common_event_v1_with_bearer_token():
    received: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return httpx.Response(200, json={"stored": 1, "received": 1, "opened": ["INC-20261218-001"]})

    assert (
        resolve_ops_events_url("http://ops-api.watchnyang.svc.cluster.local:8000")
        == "http://ops-api.watchnyang.svc.cluster.local:8000/api/v1/events"
    )
    assert (
        resolve_ops_events_url("http://ops-api.watchnyang.svc.cluster.local:8000/api/v1/events")
        == "http://ops-api.watchnyang.svc.cluster.local:8000/api/v1/events"
    )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    ops_client = OpsIngestClient(
        url="http://ops-api.watchnyang.svc.cluster.local:8000/api/v1/events",
        token="test-ops-ingest-token",
        client=client,
    )
    svc, notifier = _make_service(ops_ingest_client=ops_client)

    ev = SecurityEventIn(
        event_id="evt-ops-ingest-1",
        timestamp=datetime(2026, 12, 18, 4, 0, 0, tzinfo=UTC),
        service_id="maemusae",
        category="llm",
        event_name="llm.output_blocked",
        level="CRITICAL",
        outcome="blocked",
        policy_action="Block",
        actor=EventActor(ref="usr_tok_ops_test"),
        ip=EventIP(ref="ip_tok_ops_test", is_known_ip=False),
        resource=EventResource(type="LLM", ref="res_tok_llm_1", criticality="high"),
        error=EventError(code="PII_LEAK_DETECTED"),
    )
    res = svc.ingest_event(ev)

    assert res.rule_id == "LLM-03"
    assert res.severity == "P1"
    assert res.ops_ingest.attempted is True
    assert res.ops_ingest.delivered is True
    assert res.ops_ingest.status_code == 200
    assert res.ops_ingest.stored == 1
    assert res.ops_ingest.opened == ["INC-20261218-001"]
    assert res.webhook.delivered is True
    assert len(notifier.sent) == 1
    assert len(received) == 1

    req = received[0]
    assert str(req.url) == "http://ops-api.watchnyang.svc.cluster.local:8000/api/v1/events"
    assert req.headers["Authorization"] == "Bearer test-ops-ingest-token"
    assert req.headers["Content-Type"].startswith("application/json")

    body = json.loads(req.content.decode("utf-8"))
    assert "events" in body and len(body["events"]) == 1
    sent_ev = body["events"][0]["event"]

    assert sent_ev["schema_version"] == "1.0"
    assert sent_ev["service"] == "maemusae-api"
    assert sent_ev["category"] == "security"
    assert sent_ev["level"] == "FATAL"
    assert sent_ev["outcome"] == "failure"
    assert sent_ev["timestamp"] == "2026-12-18T04:00:00.000Z"
    assert sent_ev["security"]["rule_id"] == "LLM-03"
    assert sent_ev["actor"]["ref"].startswith("usr_v1_") and len(sent_ev["actor"]["ref"]) == len("usr_v1_") + 64
    assert sent_ev["security"]["ip_ref"].startswith("ip_v1_") and len(sent_ev["security"]["ip_ref"]) == len("ip_v1_") + 64
    assert sent_ev["security"]["resource_ref"].startswith("res_v1_")

    # SPEC 공통 이벤트 1.0 고정 키 트리(71개) 및 스키마 대조
    spec_fixture = (
        Path(__file__).resolve().parents[4]
        / "SPEC-watch-nyang"
        / "fixtures"
        / "events"
        / "valid"
        / "security-auth-login-failed.json"
    )
    if spec_fixture.exists():
        sample = json.loads(spec_fixture.read_text(encoding="utf-8"))
        assert _collect_key_paths(sent_ev) == _collect_key_paths(sample)

    # 동일 event_id 중복 입력 시 통합 API로 재전송하지 않음
    dup = svc.ingest_event(ev)
    assert dup.duplicate is True
    assert dup.ops_ingest.attempted is False
    assert dup.ops_ingest.skipped_reason == "DUPLICATE_EVENT_ID"
    assert len(received) == 1


def test_ops_ingest_failure_does_not_break_evaluation_or_webhook():
    def failing_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"detail": "ops-api temporarily unavailable"})

    client = httpx.Client(transport=httpx.MockTransport(failing_handler))
    ops_client = OpsIngestClient(
        url="http://ops-api.watchnyang.svc.cluster.local:8000",
        token="test-token",
        client=client,
    )
    svc, notifier = _make_service(ops_ingest_client=ops_client)

    res = svc.ingest_event(
        SecurityEventIn(
            event_id="evt-ops-fail-1",
            timestamp=datetime(2026, 12, 18, 4, 0, 0, tzinfo=UTC),
            service_id="maemusae",
            event_name="report.delivery_blocked",
            outcome="blocked",
            policy_action="Block",
            actor=EventActor(ref="usr_tok_fail"),
            error=EventError(code="HASH_MISMATCH"),
        )
    )
    assert res.rule_id == "RPT-01"
    assert res.severity == "P1"
    assert res.ops_ingest.attempted is True
    assert res.ops_ingest.delivered is False
    assert res.ops_ingest.status_code == 503
    assert res.ops_ingest.error == "HTTP 503"
    # 통합 API 전송 실패와 무관하게 Webhook 알림은 정상 동작
    assert res.webhook.delivered is True
    assert len(notifier.sent) == 1


def test_build_common_event_v1_matches_ops_a01_and_a03_detection_contract():
    a01 = build_common_event_v1(
        event_name="auth.login_failed",
        occurred_at=datetime(2026, 12, 18, 5, 0, 0, tzinfo=UTC),
        category="security",
        level="WARN",
        outcome="failure",
        error_code="ACCOUNT_LOCKED",
        rule_id="A-01",
        subject_ref="login_v1_" + "a" * 64,
        ip_ref="ip_v1_" + "b" * 64,
        failed_count=5,
        lock_threshold=5,
    )
    assert a01["security"]["rule_id"] == "A-01"
    assert a01["security"]["failed_count"] == a01["security"]["lock_threshold"] == 5
    assert a01["security"]["subject_ref"] == "login_v1_" + "a" * 64

    a03 = build_common_event_v1(
        event_name="auth.refresh_reused",
        occurred_at=datetime(2026, 12, 18, 5, 1, 0, tzinfo=UTC),
        category="security",
        level="ERROR",
        outcome="failure",
        actor_ref="usr_v1_" + "c" * 64,
        rule_id="A-03",
        revoked_count=3,
    )
    assert a03["security"]["rule_id"] == "A-03"
    assert a03["security"]["revoked_count"] == 3
    assert a03["actor"]["ref"] == "usr_v1_" + "c" * 64

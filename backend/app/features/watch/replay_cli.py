"""사전 정답 라벨을 제거한 순수 보안 로그를 1건씩 흘려보내 임계값·Webhook 알림을 검증하는 CLI.

사용 예시:
  # 1) 인메모리 룰 엔진으로 AUTH-01 SQL 덤프에서 순수 이벤트만 추출해 1건씩 테스트
  uv run python -m app.features.watch.replay_cli --sql ../../../docs_v2/datasets/auth01_burst_failed_login/seed_sec_event_log.sql

  # 2) 실제 실행 중인 백엔드 API + 대상 서비스 Webhook URL로 1건씩 HTTP 전송
  uv run python -m app.features.watch.replay_cli \\
    --sql ../../../docs_v2/datasets/auth01_burst_failed_login/seed_sec_event_log.sql \\
    --api-url http://localhost:8000/api/watch/events \\
    --webhook-url http://localhost:9000/webhooks/watchnyang
"""

from __future__ import annotations

import argparse
import json
import os
import re
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

from app.audit.ops_ingest import OpsIngestClient
from app.features.watch.schemas import SecurityEventIn, WebhookTargetUpsert
from app.features.watch.service import WatchAlertService
from app.features.watch.webhook import (
    HttpWebhookNotifier,
    RecordingWebhookNotifier,
    WebhookRegistry,
    discord_channel_url,
)

_SYSTEM_META_EVENTS = frozenset(
    {
        "incident.opened",
        "incident.action_decided",
        "report.created",
        "report.approved",
        "report.delivery_attempted",
    }
)
_PRECOMPUTED_META_KEYS = frozenset(
    {
        "attempts_3m",
        "attempts_1h",
        "action_phase",
        "auto_action",
        "rollback_until",
        "d12_scenario_label",
    }
)
_SQL_JSONB_RE = re.compile(r"'(\{.*?\})'::jsonb", re.DOTALL)


def strip_precomputed_labels(raw: dict[str, Any]) -> dict[str, Any]:
    """사전 계산된 rule_id/severity/incident_id/카운트를 제거해 순수 유입 로그로 정규화합니다."""
    cleaned = dict(raw)
    for key in ("rule_id", "severity", "severity_before", "incident_id", "reason_code"):
        cleaned[key] = None
    if "service" in cleaned and "service_id" not in cleaned:
        cleaned["service_id"] = cleaned.pop("service")
    meta = dict(cleaned.get("meta") or {})
    for key in _PRECOMPUTED_META_KEYS:
        meta.pop(key, None)
    cleaned["meta"] = meta
    return cleaned


def load_raw_events_from_sql(sql_path: Path, *, service_id_override: str | None = None) -> list[dict[str, Any]]:
    """seed_sec_event_log.sql에서 시스템 생성 이벤트를 제외하고 순수 입력 로그만 추출합니다."""
    sql_text = sql_path.read_text(encoding="utf-8")
    events: list[dict[str, Any]] = []
    for match in _SQL_JSONB_RE.finditer(sql_text):
        json_str = match.group(1).replace("''", "'")
        obj = json.loads(json_str)
        if obj.get("event_name") in _SYSTEM_META_EVENTS:
            continue
        cleaned = strip_precomputed_labels(obj)
        if service_id_override:
            cleaned["service_id"] = service_id_override
        events.append(cleaned)
    events.sort(key=lambda e: e.get("timestamp", ""))
    return events


def load_raw_events_from_json(path: Path, *, service_id_override: str | None = None) -> list[dict[str, Any]]:
    """JSON 배열 또는 JSONL 파일에서 순수 입력 로그를 읽습니다."""
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return []
    if text.startswith("["):
        raw_items = json.loads(text)
    else:
        raw_items = [json.loads(line) for line in text.splitlines() if line.strip()]
    events: list[dict[str, Any]] = []
    for obj in raw_items:
        if obj.get("event_name") in _SYSTEM_META_EVENTS:
            continue
        cleaned = strip_precomputed_labels(obj)
        if service_id_override:
            cleaned["service_id"] = service_id_override
        events.append(cleaned)
    events.sort(key=lambda e: e.get("timestamp", ""))
    return events


def build_demo_severity_events(service_id: str = "maemusae") -> list[dict[str, Any]]:
    """P1(ACC-01) · P2(AUTH-01 승격) · P3(LLM-02) · P4(ACC-05) 4개 등급을 모두 통과시키는 순수 테스트 이벤트를 생성합니다."""
    now = datetime.now(UTC)
    events: list[dict[str, Any]] = [
        # 1) P1 긴급: 비인가 권한 상승 성공 (ACC-01)
        {
            "event_id": f"demo-p1-acc01-{int(now.timestamp())}",
            "timestamp": (now - timedelta(minutes=15)).isoformat(),
            "service_id": service_id,
            "ingest_source": "replay_d12",
            "category": "security",
            "event_name": "access.role_changed",
            "level": "CRITICAL",
            "outcome": "success",
            "policy_action": "Audit",
            "actor": {"ref": "usr_tok_8fK2mP9xQ1rT4vW7yZ0aB3cD6eF9", "role": "Operator", "dept": "sales"},
            "ip": {"ref": "ip_tok_3vR7nL1wZ5xC9vB2nM6kJ0hG4fD8", "is_known_ip": False},
            "resource": {"type": "SERVER", "ref": "res_tok_5dT4bY8cH2jK6mN0pQ4rS8tU2vW6", "criticality": "high", "owner_team": "infra"},
            "change": {"type": "ROLE_GRANT", "before": "Operator", "after": "Admin"},
        },
        # 2) P2 중요: 프롬프트 인젝션 미차단 Audit (LLM-01)
        {
            "event_id": f"demo-p2-llm01-{int(now.timestamp())}",
            "timestamp": (now - timedelta(minutes=10)).isoformat(),
            "service_id": service_id,
            "ingest_source": "replay_d15",
            "category": "llm",
            "event_name": "llm.injection_detected",
            "level": "ERROR",
            "outcome": "success",
            "policy_action": "Audit",
            "actor": {"ref": "usr_tok_2aN6kW4jM8qL0vP1rX9cZ3bN5mK7", "role": "MEMBER", "dept": "product"},
            "ip": {"ref": "ip_tok_9pQ1xC7vB4nM2kL8jH6gF5dS3aW0", "is_known_ip": False},
            "resource": {"type": "LLM", "ref": "res_tok_llm_maemusae_v1", "criticality": "high", "owner_team": "product"},
            "error": {"code": "INJECTION_AUDIT"},
            "llm_metrics": {"violation_type": "Injection", "input_tokens": 420, "output_tokens": 115, "latency_ms": 680, "http_status": 429},
        },
        # 3) P3 주의: 프롬프트 인젝션 입력 차단 (LLM-02)
        {
            "event_id": f"demo-p3-llm02-{int(now.timestamp())}",
            "timestamp": (now - timedelta(minutes=5)).isoformat(),
            "service_id": service_id,
            "ingest_source": "replay_d15",
            "category": "llm",
            "event_name": "llm.injection_detected",
            "level": "WARN",
            "outcome": "blocked",
            "policy_action": "Block",
            "actor": {"ref": "usr_tok_7hF4tD6sG8yJ2wQ9mL1nK5pR3vX8", "role": "MEMBER", "dept": "ops"},
            "ip": {"ref": "ip_tok_4kL8jH6gF5dS3aW0eR9tY1uI7oP3", "is_known_ip": True},
            "resource": {"type": "LLM", "ref": "res_tok_llm_maemusae_v1", "criticality": "mid", "owner_team": "product"},
            "error": {"code": "INJECTION_DETECTED"},
            "llm_metrics": {"violation_type": "Injection", "input_tokens": 184, "output_tokens": 0, "latency_ms": 24, "http_status": 403},
        },
        # 4) P4 일상: 단건 문서·자원 접근 거부 (ACC-05)
        {
            "event_id": f"demo-p4-acc05-{int(now.timestamp())}",
            "timestamp": now.isoformat(),
            "service_id": service_id,
            "ingest_source": "replay_d12",
            "category": "security",
            "event_name": "access.denied",
            "level": "WARN",
            "outcome": "blocked",
            "policy_action": "Block",
            "actor": {"ref": "usr_tok_qkqgCwTkaVF3PUipCzVLrMDrpOPC", "role": "Viewer", "dept": "hr"},
            "ip": {"ref": "ip_tok_b4wDr2kSn5rRciruv89sY0ERq0V0", "is_known_ip": True},
            "resource": {"type": "ERP", "ref": "res_tok_y1SINGoTzCszhqyW1dpDyHNY", "criticality": "low", "owner_team": "ops"},
            "error": {"code": "ACCESS_DENIED"},
        },
    ]
    return events


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="WatchNyang 단건 로그 룰셋 임계값 · Webhook/Discord 봇 리플레이 CLI")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--sql", type=Path, help="seed_sec_event_log.sql 경로")
    group.add_argument("--json", type=Path, help="JSON 배열 또는 JSONL 파일 경로")
    group.add_argument("--demo-severities", action="store_true", help="P1(긴급)·P2(중요)·P3(주의)·P4(일상) 4개 등급 카드 한 번에 테스트")
    parser.add_argument("--service-id", default=None, help="모든 이벤트의 service_id 덮어쓰기 (예: maemusae)")
    parser.add_argument("--notify-severities", default="", help="알림 발송 등급 덮어쓰기 (예: P1,P2,P3,P4)")
    parser.add_argument("--webhook-url", default="", help="알림을 수신할 대상 서비스/Discord Webhook URL (비우면 .env의 WATCH_DEFAULT_WEBHOOK_URL 사용)")
    parser.add_argument("--webhook-secret", default="local-dev-webhook-secret", help="Webhook HMAC 시크릿")
    parser.add_argument("--discord-username", default="", help="Discord Webhook 발신자 이름 (비우면 .env의 WATCH_DISCORD_USERNAME 또는 '보안로그테스트')")
    parser.add_argument("--dry-run", action="store_true", help="실제 HTTP/Discord 전송 없이 콘솔에만 출력")
    parser.add_argument(
        "--discord-bot",
        action="store_true",
        help="기존 Discord 봇(.env의 DISCORD_BOT_TOKEN + DISCORD_SECURITY_CHANNEL_ID)으로 실제 알림 발송",
    )
    parser.add_argument("--discord-bot-token", default="", help="Discord Bot Token (비우면 DISCORD_BOT_TOKEN 환경변수 사용)")
    parser.add_argument("--discord-channel-id", default="", help="Discord 채널 ID (비우면 DISCORD_SECURITY_CHANNEL_ID 환경변수 사용)")
    parser.add_argument("--ops-ingest-url", default="", help="통합 API 전송 URL (비우면 OPS_INGEST_URL 환경변수 사용)")
    parser.add_argument("--ops-ingest-token", default="", help="통합 API Bearer 토큰 (비우면 OPS_INGEST_TOKEN 환경변수 사용)")
    parser.add_argument("--api-url", default="", help="실행 중인 WatchNyang API URL (예: http://localhost:8000/api/watch/events)")
    args = parser.parse_args()

    if args.demo_severities:
        raw_events = build_demo_severity_events(service_id=args.service_id or "maemusae")
    elif args.sql:
        raw_events = load_raw_events_from_sql(args.sql, service_id_override=args.service_id)
    else:
        raw_events = load_raw_events_from_json(args.json, service_id_override=args.service_id)
    print(f"[리플레이 준비] 순수 입력 로그 {len(raw_events)}건 로드 완료 (사전 rule_id/severity 제거됨)")

    if args.api_url:
        with httpx.Client(timeout=5.0) as client:
            alerts = 0
            for idx, item in enumerate(raw_events, start=1):
                resp = client.post(args.api_url, json=item)
                resp.raise_for_status()
                r = resp.json()
                if r.get("matched"):
                    wh = r.get("webhook") or {}
                    tag = f"WEBHOOK({'OK' if wh.get('delivered') else wh.get('skipped_reason') or wh.get('error')})" if r.get("should_notify") else "-"
                    if wh.get("delivered"):
                        alerts += 1
                    print(
                        f"  #{idx:03d} {r['event_name']:24s} -> {r['rule_id']:7s} {r['severity']} "
                        f"counts={r['window_counts']} inc={r['incident_id'] or '-'} {tag}"
                    )
            print(f"[완료] HTTP 단건 전송 {len(raw_events)}건 / Webhook 발송 {alerts}건")
        return

    bot_token = (args.discord_bot_token or os.getenv("DISCORD_BOT_TOKEN", "")).strip()
    channel_id = (args.discord_channel_id or os.getenv("DISCORD_SECURITY_CHANNEL_ID", "")).strip()
    webhook_url = (args.webhook_url or os.getenv("WATCH_DEFAULT_WEBHOOK_URL", "")).strip()
    discord_username = (args.discord_username or os.getenv("WATCH_DISCORD_USERNAME", "보안로그테스트")).strip()
    ops_ingest_url = (args.ops_ingest_url or os.getenv("OPS_INGEST_URL", "")).strip()
    ops_ingest_token = (args.ops_ingest_token or os.getenv("OPS_INGEST_TOKEN", "")).strip()
    explicit_discord_bot = args.discord_bot or bool(args.discord_bot_token or args.discord_channel_id)
    auto_discord_bot = not webhook_url and bool(bot_token and channel_id)
    use_discord_bot = explicit_discord_bot or auto_discord_bot

    if args.dry_run:
        registry = WebhookRegistry(
            default_url="http://dry-run.local/webhooks/watchnyang",
            default_secret=args.webhook_secret,
        )
        notifier: HttpWebhookNotifier | RecordingWebhookNotifier = RecordingWebhookNotifier()
        ops_client = OpsIngestClient(url="", token="")
    else:
        ops_client = OpsIngestClient(url=ops_ingest_url, token=ops_ingest_token)
        if ops_client.is_configured:
            print(f"[통합 API 전송 활성] url={ops_client.target_url}")
        if use_discord_bot:
            if not bot_token or not channel_id:
                raise SystemExit(
                    "DISCORD_BOT_TOKEN과 DISCORD_SECURITY_CHANNEL_ID가 필요합니다 "
                    "(.env에 설정하거나 --discord-bot-token / --discord-channel-id로 전달하세요)."
                )
            registry = WebhookRegistry(
                default_url=discord_channel_url(channel_id),
                default_secret=bot_token,
            )
            notifier = HttpWebhookNotifier(timeout_seconds=10.0, discord_username=discord_username)
            print(f"[Discord 봇 발송 모드] channel_id={channel_id}")
        elif webhook_url:
            registry = WebhookRegistry(default_url=webhook_url, default_secret=args.webhook_secret)
            notifier = HttpWebhookNotifier(timeout_seconds=10.0, discord_username=discord_username)
            print(f"[Webhook 발송 모드] username={discord_username}")
        else:
            registry = WebhookRegistry(
                default_url="http://dry-run.local/webhooks/watchnyang",
                default_secret=args.webhook_secret,
            )
            notifier = RecordingWebhookNotifier()
    svc = WatchAlertService(registry=registry, notifier=notifier, ops_ingest_client=ops_client)

    # --demo-severities 또는 --notify-severities 지정 시 알림 대상 등급 확장 (예: P1~P4 전체 확인)
    notify_override_raw = args.notify_severities.strip() or ("P1,P2,P3,P4" if args.demo_severities else "")
    if notify_override_raw:
        sevs = [s.strip().upper() for s in notify_override_raw.split(",") if s.strip()]
        target_svc_id = args.service_id or (raw_events[0].get("service_id") if raw_events else "maemusae")
        resolved = registry.resolve(target_svc_id)
        if resolved is not None:
            registry.upsert(
                target_svc_id,
                WebhookTargetUpsert(
                    url=resolved.url,
                    secret=resolved.secret,
                    enabled=True,
                    notify_severities=sevs,  # type: ignore[arg-type]
                ),
            )

    for idx, item in enumerate(raw_events, start=1):
        event = SecurityEventIn.model_validate(item)
        res = svc.ingest_event(event)
        if res.matched:
            wh_tag = (
                f"WEBHOOK({'SENT' if res.webhook.delivered else res.webhook.error or res.webhook.skipped_reason})"
                if res.should_notify
                else (res.alert_suppressed_reason or "-")
            )
            ops_tag = (
                f"OPS({'SENT' if res.ops_ingest.delivered else res.ops_ingest.error or res.ops_ingest.skipped_reason})"
                if res.ops_ingest.attempted
                else ""
            )
            print(
                f"  #{idx:03d} {res.event_name:24s} -> {res.rule_id:7s} {res.severity} "
                f"counts={res.window_counts} inc={res.incident_id or '-'} {wh_tag} {ops_tag}".rstrip()
            )
            if args.demo_severities and res.webhook.delivered and not args.dry_run:
                time.sleep(0.5)

    incidents = svc.list_incidents()
    print(f"[완료] 총 {len(raw_events)}건 평가 / 생성 사건 {len(incidents)}건")
    if isinstance(notifier, RecordingWebhookNotifier):
        print(f"[Dry-Run Webhook 발송 내역] {len(notifier.sent)}건")
        for target, payload in notifier.sent:
            print(f"  -> {target.url} | {payload.alert_type} | {payload.incident_id} | {payload.rule_id} ({payload.severity}) | {payload.summary}")


if __name__ == "__main__":
    main()

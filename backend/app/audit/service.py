"""보안 감사 로그(audit.sec_audit_log) 기록 서비스 (해시 체인)."""

import hashlib
import hmac
import json
import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.models import AuditChainHead, AuditLog
from app.audit.ops_ingest import build_common_event_v1, enqueue_ops_event
from app.core.config import settings
from app.core.request_context import get_client_ip, get_request_id

audit_logger = logging.getLogger("app.audit")


def hmac_ref(kind: str, raw: str) -> str:
    normalized = raw.strip().lower()
    msg = json.dumps(
        ["audit", settings.audit_tenant_id, kind, normalized], separators=(",", ":")
    ).encode()
    digest = hmac.new(settings.audit_hmac_key.encode(), msg, hashlib.sha256).hexdigest()
    return f"{kind}_v1_{digest}"


def _chain_hash(prev_hash: str | None, payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(f"{prev_hash or ''}|{canonical}".encode()).hexdigest()


def record_event(
    db: Session,
    *,
    event_name: str,
    category: str = "security",
    level: str = "INFO",
    outcome: str = "success",
    actor_user_id: int | None = None,
    subject_login_id: str | None = None,
    session_id: str | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    asn: int | None = None,
    rule_id: str | None = None,
    incident_id: str | None = None,
    error_code: str | None = None,
    detail_meta: dict | None = None,
    commit: bool = True,
) -> AuditLog:
    now = datetime.now(UTC)
    event_uuid = uuid.uuid4()
    event_id_str = str(event_uuid)
    actor_ref = hmac_ref("usr", str(actor_user_id)) if actor_user_id is not None else None
    client_ip = get_client_ip()
    ip_ref = hmac_ref("ip", client_ip) if client_ip else None
    session_ref = hmac_ref("sess", session_id) if session_id else None
    resource_ref = (
        hmac_ref("res", f"{resource_type}:{resource_id}")
        if resource_type and resource_id is not None
        else None
    )

    payload: dict = {
        "schema_version": "1.0",
        "event_id": event_id_str,
        "timestamp": now.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "tenant_id": settings.audit_tenant_id,
        "service": "watchnyang-api",
        "environment": settings.app_env,
        "source": "application",
        "category": category,
        "event_name": event_name,
        "level": level,
        "outcome": outcome,
        "request_id": get_request_id(),
        "actor": {"ref": actor_ref} if actor_ref else None,
        "privacy": {
            "policy_version": "2.0",
            "key_version": "v1",
            "status": "sanitized",
            "methods": ["field_policy", "hmac"],
        },
    }
    if subject_login_id:
        payload["subject"] = {"login_ref": hmac_ref("login", subject_login_id)}
    if ip_ref:
        payload["ip"] = {"ref": ip_ref}
    if session_ref:
        payload["session"] = {"ref": session_ref}
    if resource_ref:
        payload["resource"] = {"type": resource_type, "ref": resource_ref}
    if rule_id:
        payload["rule_id"] = rule_id
    if incident_id:
        payload["incident_id"] = incident_id
    if error_code:
        payload["error"] = {"code": error_code}
    if detail_meta:
        payload["meta"] = detail_meta

    head = db.execute(
        select(AuditChainHead).where(AuditChainHead.id == 1).with_for_update()
    ).scalar_one()
    next_seq = head.last_seq + 1
    prev_hash = head.last_hash
    cur_hash = _chain_hash(prev_hash, payload)

    row = AuditLog(
        occurred_at=now,
        seq=next_seq,
        event_id=event_uuid,
        event_name=event_name,
        category=category,
        level=level,
        outcome=outcome,
        rule_id=rule_id,
        incident_id=incident_id,
        actor_ref=actor_ref,
        ip_ref=ip_ref,
        session_ref=session_ref,
        resource_ref=resource_ref,
        resource_type=resource_type,
        asn=asn,
        payload=payload,
        prev_hash=prev_hash,
        hash=cur_hash,
    )
    db.add(row)
    head.last_seq = next_seq
    head.last_hash = cur_hash
    head.updated_at = now

    if commit:
        db.commit()
    else:
        db.flush()
    audit_logger.info(event_name, extra={"audit_event": payload})

    meta = detail_meta or {}
    failed_count = meta.get("failed_count") if isinstance(meta.get("failed_count"), int) else meta.get("attempts")
    lock_threshold = (
        settings.login_lock_max_attempts
        if event_name == "auth.login_failed" and settings.login_lock_max_attempts > 0 and (failed_count is not None or rule_id == "A-01")
        else None
    )
    enqueue_ops_event(
        build_common_event_v1(
            event_name=event_name,
            event_id=event_id_str,
            occurred_at=now,
            tenant_id=settings.audit_tenant_id,
            service=settings.ops_ingest_service,
            environment=settings.app_env,
            source="application",
            category=category,
            level=level,
            outcome=outcome,
            request_id=payload.get("request_id"),
            incident_id=incident_id,
            actor_ref=actor_ref,
            error_code=error_code,
            rule_id=rule_id,
            subject_ref=payload["subject"]["login_ref"] if "subject" in payload else None,
            ip_ref=ip_ref,
            session_ref=session_ref,
            resource_type=resource_type,
            resource_ref=resource_ref,
            failed_count=failed_count if isinstance(failed_count, int) else None,
            lock_threshold=lock_threshold,
            revoked_count=meta.get("revoked_count") if isinstance(meta.get("revoked_count"), int) else None,
        )
    )
    return row

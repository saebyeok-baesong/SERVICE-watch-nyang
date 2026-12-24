"""관리자용 변경 이력. 과거 업무 기록을 감사로그로 소급 발급하지 않는다."""

import json
from datetime import date, datetime, time, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.audit.models import AuditLog
from app.audit.service import hmac_ref
from app.core.config import settings
from app.core.database import get_db
from app.core.principal import require_admin
from app.features.watch_demo.people import private_response
from app.features.watch_demo.permission_guide import WATCH_ROLE_CODES, watch_role_name
from app.users.models import Role, User

router = APIRouter(tags=["watch-settings"], dependencies=[Depends(require_admin), Depends(private_response)])
KST = ZoneInfo("Asia/Seoul")
Action = Literal["draft", "create", "delete", "submit", "resubmit", "forward", "approve", "reject", "grant", "revoke"]


class AuditFilters(BaseModel):
    group: Literal["all", "revision", "approval", "role"] = "all"
    action: Action | None = None
    q: str = Field(default="", max_length=100)
    start: date | None = None
    end: date | None = None
    page: int = Field(default=1, ge=1, le=1_000_000)
    size: int = Field(default=20, ge=1, le=100)


class Entry(BaseModel):
    audit_no: str | None
    occurred_at: datetime
    actor: str | None
    target: str | None
    revision_no: int | None
    step_no: int | None
    action: Action
    preview: bool
    initial: bool
    added: list[str]
    removed: list[str]


class AuditPage(BaseModel):
    items: list[Entry]
    total: int
    role_names: dict[str, str]


# One row per committed change. A role replacement is one event with two deltas.
# Never assign a synthetic audit number to an unmatched business record.
_HISTORY = text("""
WITH accounts AS (
    SELECT * FROM jsonb_to_recordset(CAST(:accounts AS jsonb))
        AS u(id bigint, login text, actor_ref text, target_ref text)
), logs AS (
    SELECT seq, occurred_at, actor_ref, resource_ref, resource_type, event_name, payload->'meta' AS meta
    FROM audit.sec_audit_log
    WHERE category='audit' AND outcome='success'
      AND payload->>'tenant_id'=:tenant AND payload->>'environment'=:env
      AND event_name IN ('report.revision.created','report.revision.deleted','report.submit',
          'report.forward','report.approve','report.reject','report.local_role_granted','access.role_changed')
), role_changes AS (
    -- Apply the same role scope as people/history before counting or paging.
    SELECT l.seq, l.occurred_at, l.actor_ref, l.resource_ref,
           l.event_name='report.local_role_granted' AS initial,
           ARRAY(
               SELECT code FROM unnest(CAST(:codes AS text[])) code
               WHERE CASE WHEN l.event_name='report.local_role_granted' THEN l.meta->>'role'=code
                          ELSE l.meta->'added' @> jsonb_build_array(code) END
           ) AS added,
           ARRAY(
               SELECT code FROM unnest(CAST(:codes AS text[])) code
               WHERE l.event_name='access.role_changed' AND l.meta->'removed' @> jsonb_build_array(code)
           ) AS removed
    FROM logs l
    WHERE l.resource_type='user' AND l.event_name IN ('report.local_role_granted','access.role_changed')
      AND :area IN ('all','role')
), changes AS (
    SELECT v.id AS revision_id, 'revision' AS area,
           CASE WHEN v.revision_no=0 THEN 'draft' ELSE 'create' END AS action,
           'report.revision.created' AS event_name, v.created_at AS occurred_at, v.created_by AS actor_id,
           NULL::uuid AS request_id, NULL::int AS step_no, 'version:' || v.id AS tie
    FROM wn_report_revision v
    UNION ALL
    SELECT v.id, 'revision', 'delete', 'report.revision.deleted', v.deleted_at, v.deleted_by,
           NULL, NULL, 'delete:' || v.id
    FROM wn_report_revision v WHERE v.deleted_yn='Y' AND v.deleted_at IS NOT NULL
    UNION ALL
    SELECT a.revision_id, 'approval', CASE WHEN b.request_id IS NULL THEN 'submit' ELSE 'resubmit' END,
           'report.submit', a.requested_at, a.requested_by, a.id, NULL, 'request:' || a.id
    FROM wn_approval_request a LEFT JOIN wn_reporting.approval_resubmission b ON b.request_id=a.id
    UNION ALL
    SELECT a.revision_id, 'approval',
           CASE WHEN s.action='next' THEN 'forward' WHEN s.action='reject' THEN 'reject' ELSE 'approve' END,
           CASE WHEN s.action='next' THEN 'report.forward' WHEN s.action='reject' THEN 'report.reject' ELSE 'report.approve' END,
           s.decided_at, s.approver_id, a.id, s.step_no, 'step:' || s.id
    FROM wn_approval_step s JOIN wn_approval_request a ON a.id=s.request_id
    WHERE s.decision IN ('approved','rejected') AND s.decided_at IS NOT NULL AND s.action IN ('next','final','final_and_send','reject')
), version_logs AS (
    -- Match one audit event to one historical change. Ambiguous matches get no audit number.
    SELECT meta->>'report_no' AS report_no, meta->>'revision_no' AS revision_no,
           meta->>'approval_id' AS request_id, meta->>'step_no' AS step_no, event_name,
           min(seq) AS seq, min(occurred_at) AS occurred_at, min(actor_ref) AS actor_ref,
           min(resource_ref) AS resource_ref, bool_or(meta->>'preview'='true') AS preview
    FROM logs WHERE resource_type='report_revision' AND :area<>'role'
    GROUP BY 1,2,3,4,5 HAVING count(*)=1
), activity AS (
    SELECT c.area, c.action, COALESCE(l.occurred_at,c.occurred_at) AS occurred_at, l.seq,
           COALESCE(u.login, initiator.login) AS actor, r.report_no AS target, v.revision_no, c.step_no,
           v.id AS revision_id, l.resource_ref,
           COALESCE(l.preview,false) AS preview, false AS initial,
           ARRAY[]::text[] AS added, ARRAY[]::text[] AS removed, c.tie,
           CASE WHEN c.action='approve' AND count(*) FILTER (WHERE c.action='approve') OVER (PARTITION BY r.id)=1
                THEN u.actor_ref END AS sole_approver
    FROM changes c JOIN wn_report_revision v ON v.id=c.revision_id JOIN wn_report r ON r.id=v.report_id
    LEFT JOIN accounts u ON u.id=c.actor_id
    LEFT JOIN version_logs l ON l.event_name=c.event_name
        AND l.report_no=r.report_no AND l.revision_no=v.revision_no::text
        AND l.request_id IS NOT DISTINCT FROM c.request_id::text
        AND l.step_no IS NOT DISTINCT FROM c.step_no::text
        AND (c.actor_id IS NULL OR u.actor_ref=l.actor_ref)
    LEFT JOIN accounts initiator ON c.actor_id IS NULL AND initiator.actor_ref=l.actor_ref
    WHERE :area<>'role'
    UNION ALL
    SELECT 'role', CASE WHEN cardinality(l.added)>0 THEN 'grant' ELSE 'revoke' END,
           l.occurred_at, l.seq, u.login, t.login, NULL, NULL, NULL, NULL, false, l.initial,
           l.added, l.removed, 'role:' || l.seq, NULL
    FROM role_changes l
    LEFT JOIN accounts u ON u.actor_ref=l.actor_ref LEFT JOIN accounts t ON t.target_ref=l.resource_ref
    WHERE cardinality(l.added)>0 OR cardinality(l.removed)>0
), filtered AS (
    SELECT * FROM activity
    WHERE (:area='all' OR area=:area)
      AND (:action='' OR action=:action OR (:action='revoke' AND cardinality(removed)>0))
      AND (CAST(:start AS timestamptz) IS NULL OR occurred_at>=:start)
      AND (CAST(:until AS timestamptz) IS NULL OR occurred_at<:until)
      AND (:q='' OR strpos(lower(actor), lower(:q))>0 OR strpos(lower(target), lower(:q))>0)
), page AS (
    SELECT * FROM filtered ORDER BY occurred_at DESC, seq DESC NULLS LAST, tie
    LIMIT :size OFFSET :offset
)
SELECT page.*, n.total FROM (SELECT count(*) AS total FROM filtered) n LEFT JOIN page ON true
ORDER BY occurred_at DESC, seq DESC NULLS LAST, tie
""")


def _legacy_approvals(db, rows):
    """Old approvals referenced a report. Link only one final decision to one audit by the same actor."""
    candidates = {hmac_ref("res", "report:" + row["target"]): row for row in rows
                  if row["seq"] is None and row["sole_approver"]}
    if not candidates:
        return {}
    events = db.execute(select(
        AuditLog.resource_ref, func.min(AuditLog.actor_ref), func.min(AuditLog.seq), func.min(AuditLog.occurred_at),
    ).where(
        AuditLog.category == "audit", AuditLog.outcome == "success", AuditLog.event_name == "report.approve",
        AuditLog.resource_type == "report", AuditLog.resource_ref.in_(candidates.keys()),
        AuditLog.payload["tenant_id"].astext == settings.audit_tenant_id,
        AuditLog.payload["environment"].astext == settings.app_env,
    ).group_by(AuditLog.resource_ref).having(func.count() == 1))
    return {candidates[ref]["tie"]: (seq, stamp) for ref, actor, seq, stamp in events
            if candidates[ref]["sole_approver"] == actor}


@router.get("/settings/audit", summary="보고서 버전·결재·권한 감사로그 조회")
def audit_history(db: Annotated[Session, Depends(get_db)], filters: Annotated[AuditFilters, Query()]) -> AuditPage:
    if filters.start and filters.end and filters.start > filters.end:
        raise HTTPException(422, "시작일은 종료일보다 늦을 수 없습니다.")
    if filters.end == date.max:
        raise HTTPException(422, "종료일을 확인해 주세요.")
    users = db.execute(select(User.id, User.login_id).where(User.deleted_at.is_(None)))
    accounts = [{"id": uid, "login": login, "actor_ref": hmac_ref("usr", str(uid)),
                 "target_ref": hmac_ref("res", f"user:{uid}")} for uid, login in users]
    rows = db.execute(_HISTORY, {
        "codes": sorted(WATCH_ROLE_CODES), "accounts": json.dumps(accounts), "tenant": settings.audit_tenant_id, "env": settings.app_env,
        "area": filters.group, "action": filters.action or "", "q": filters.q.strip(),
        "start": datetime.combine(filters.start, time.min, KST) if filters.start else None,
        "until": datetime.combine(filters.end + timedelta(days=1), time.min, KST) if filters.end else None,
        "size": filters.size, "offset": (filters.page - 1) * filters.size,
    }).mappings().all()
    legacy = _legacy_approvals(db, rows)
    items = []
    for row in rows:
        if not row["tie"]:
            continue
        seq, instant = legacy.get(row["tie"], (row["seq"], row["occurred_at"]))
        if row["seq"] is not None and row["revision_id"] is not None:
            expected = hmac_ref("res", f"report_revision:{row['revision_id']}")
            if row["resource_ref"] != expected:
                seq = None
        number = f"AUD-WN-{instant.astimezone(KST):%Y%m%d}-{seq:06d}" if seq is not None else None
        items.append(Entry(audit_no=number, **row))
    roles = {role.code: watch_role_name(role) for role in db.scalars(
        select(Role).where(Role.code.in_(WATCH_ROLE_CODES))
    )}
    return AuditPage(items=items, total=rows[0]["total"], role_names=roles)

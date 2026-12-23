"""관리자 설정. 계정과 권한은 기존 회원 서비스에서 조회하고 필요한 항목만 응답한다."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import array
from sqlalchemy.orm import Session

from app.audit.models import AuditLog
from app.audit.service import hmac_ref
from app.auth import service as auth_service
from app.auth.deps import get_current_user
from app.core.config import settings
from app.core.database import get_db
from app.core.exceptions import AppError
from app.core.principal import require_admin
from app.features.watch_demo.permission_guide import (
    WATCH_ROLE_CODES,
    PermissionGuide,
    permission_guide,
    watch_role_name,
)
from app.users import service
from app.users.models import User


def private_response(response: Response):
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(
    prefix="/settings/people", tags=["watch-settings"],
    dependencies=[Depends(require_admin), Depends(private_response)],
)
Database = Annotated[Session, Depends(get_db)]


class RoleOption(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str


class Account(BaseModel):
    id: int
    login_id: str
    name: str
    is_active: bool
    role_codes: list[str]
    can_clear_roles: bool
    withdrawn: bool

    @classmethod
    def read(cls, user: User):
        return cls(
            id=user.id, login_id=user.login_id, name=user.name, is_active=user.is_active,
            role_codes=[code for code in user.role_codes if code in WATCH_ROLE_CODES],
            can_clear_roles=bool(set(user.role_codes) - WATCH_ROLE_CODES),
            withdrawn=bool(user.deactivated_at or user.deleted_at),
        )


class PeoplePage(BaseModel):
    items: list[Account]
    roles: list[RoleOption]
    total: int


class RoleChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    roles: list[str] = Field(description="저장할 와치냥 권한")
    expected_roles: list[str] = Field(description="편집을 시작할 때 확인한 와치냥 권한")


@router.get("", response_model=PeoplePage, summary="계정별 보유 권한과 전체 역할 조회")
def people(
    db: Database,
    q: Annotated[str | None, Query(max_length=100)] = None,
    role_id: Annotated[int | None, Query(gt=0)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    options = [
        RoleOption(id=r.id, code=r.code, name=watch_role_name(r))
        for r in service.list_roles(db) if r.code in WATCH_ROLE_CODES
    ]
    if role_id is not None and not any(option.id == role_id for option in options):
        raise AppError("UNKNOWN_ROLE", "와치냥 권한을 선택해 주세요.", status_code=422)
    users, total = service.search_users(db, q=q, role_id=role_id, status=None, page=page, size=size)
    return PeoplePage(items=[Account.read(user) for user in users], roles=options, total=total)


@router.get("/permissions", response_model=PermissionGuide, summary="등록된 역할과 업무별 권한 기준")
def permissions(db: Database):
    return permission_guide(db)


class HistoryEntry(BaseModel):
    seq: int
    occurred_at: datetime
    account: str | None
    changed_by: str | None
    initial: bool
    added: list[str]
    removed: list[str]


class HistoryPage(BaseModel):
    items: list[HistoryEntry]
    total: int


@router.get("/history", response_model=HistoryPage, summary="권한 추가·회수 감사 기록")
def role_history(
    db: Database, page: Annotated[int, Query(ge=1)] = 1, size: Annotated[int, Query(ge=1, le=50)] = 10,
):
    # 표시할 권한 변경만 먼저 고른 뒤 건수와 페이지를 계산한다. 원본 감사 기록은 유지한다.
    changes = AuditLog.payload["meta"]
    codes = array(sorted(WATCH_ROLE_CODES))
    filters = (
        AuditLog.category == "audit", AuditLog.resource_type == "user", AuditLog.outcome == "success",
        or_(
            (AuditLog.event_name == "access.role_changed")
            & (changes["added"].has_any(codes) | changes["removed"].has_any(codes)),
            (AuditLog.event_name == "report.local_role_granted")
            & changes["role"].astext.in_(WATCH_ROLE_CODES),
        ),
        AuditLog.payload["tenant_id"].astext == settings.audit_tenant_id,
        AuditLog.payload["environment"].astext == settings.app_env,
    )
    total = db.scalar(select(func.count()).select_from(AuditLog).where(*filters)) or 0
    if not total:
        return HistoryPage(items=[], total=0)
    events = db.execute(select(
        AuditLog.seq, AuditLog.occurred_at, AuditLog.actor_ref, AuditLog.resource_ref,
        AuditLog.event_name, AuditLog.payload["meta"].label("meta"),
    ).where(*filters).order_by(AuditLog.seq.desc()).offset((page - 1) * size).limit(size))
    # 감사 원문과 내부 참조값은 내보내지 않는다. 현재 확인 가능한 아이디만 대응한다.
    accounts = {}
    for user_id, login_id in db.execute(select(User.id, User.login_id).where(User.deleted_at.is_(None))):
        accounts[hmac_ref("usr", str(user_id))] = login_id
        accounts[hmac_ref("res", f"user:{user_id}")] = login_id
    entries = []
    for event in events:
        initial = event.event_name == "report.local_role_granted"
        meta = event.meta or {}
        added = [meta.get("role")] if initial else meta.get("added", [])
        entries.append(HistoryEntry(
            seq=event.seq, occurred_at=event.occurred_at, account=accounts.get(event.resource_ref),
            changed_by=accounts.get(event.actor_ref), initial=initial,
            added=[code for code in added if code in WATCH_ROLE_CODES],
            removed=[code for code in meta.get("removed", []) if code in WATCH_ROLE_CODES],
        ))
    return HistoryPage(items=entries, total=total)


@router.put("/{user_id}/roles", response_model=Account, summary="한 계정의 권한 변경")
def change_roles(user_id: int, body: RoleChange, db: Database, admin: Annotated[User, Depends(get_current_user)]):
    # 회원 서비스가 잠금 후 기존 역할과 expected_roles의 일치를 확인한다.
    user = auth_service.update_roles(
        db, admin, user_id, body.roles, expected_roles=body.expected_roles, editable_roles=WATCH_ROLE_CODES, commit=False,
    )
    result = Account.read(user)
    db.commit()
    return result

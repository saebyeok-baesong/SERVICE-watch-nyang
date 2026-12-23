"""관리자용 권한 설명. DB 역할과 실제 권한 검사에서 쓰는 정책을 연결한다."""

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.principal import ADMIN_ROLE
from app.features.watch_demo.log_roles import (
    INFRASTRUCTURE_LOG_ROLE,
    LOG_ROLE_AREAS,
    SECURITY_LOG_ROLE,
)
from app.features.watch_demo.report_roles import FIRST_FINALIZE_ROLE, REPORT_ROLES
from app.users.models import Role, UserRole

WATCH_ROLE_CODES = frozenset({
    ADMIN_ROLE, SECURITY_LOG_ROLE, INFRASTRUCTURE_LOG_ROLE, FIRST_FINALIZE_ROLE,
    *(role[0] for role in REPORT_ROLES.values()),
})


def watch_role_name(role: Role) -> str:
    return "와치냥 관리자" if role.code == ADMIN_ROLE else role.name


class RoleDescription(BaseModel):
    code: str
    name: str
    label: str
    description: str
    account_count: int


class TaskPermission(BaseModel):
    task: str
    rule: str
    allowed: list[str]
    conditional: list[str]


class PermissionGuide(BaseModel):
    roles: list[RoleDescription]
    tasks: list[TaskPermission]


def permission_guide(db: Session) -> PermissionGuide:
    author, first, final = (REPORT_ROLES[actor][0] for actor in ("author", "first", "second"))
    descriptions = {
        ADMIN_ROLE: ("관리자", "계정과 권한을 관리하고 두 영역의 로그와 사건을 조회합니다. 보고서 결재에는 별도 권한과 배정이 필요합니다."),
        SECURITY_LOG_ROLE: ("보안", "보안 로그와 보안 사건을 조회합니다. 인프라 담당 권한을 함께 가지면 두 영역 모두 볼 수 있습니다."),
        INFRASTRUCTURE_LOG_ROLE: ("인프라", "인프라 로그와 장애를 조회합니다. 보안 담당 권한을 함께 가지면 두 영역 모두 볼 수 있습니다."),
        author: ("보고서 작성", "담당자가 정해지지 않은 초안을 검토하고 작성한 판을 저장·상신합니다. 반려된 판은 새 판으로 보완합니다."),
        first: ("1차 결재", "본인에게 배정된 판을 검토하고 전결권에 따라 승인하거나 2차 결재자에게 올립니다. 사유를 적어 반려할 수 있습니다."),
        FIRST_FINALIZE_ROLE: ("1차 전결", "1차 결재 권한과 함께 보유하면 본인에게 배정된 1차 결재를 완료할 수 있습니다. 2차 후보 자격은 별도입니다."),
        final: ("2차 결재", "2차 결재자 후보가 되며 본인에게 배정된 2차 결재를 최종 승인하거나 반려합니다. 1차 전결권은 별도입니다."),
    }
    rows = db.execute(
        select(Role, func.count(UserRole.user_id)).outerjoin(UserRole, UserRole.role_id == Role.id)
        .where(Role.code.in_(WATCH_ROLE_CODES)).group_by(Role.id).order_by(Role.id)
    )
    roles = []
    for role, count in rows:
        label, description = descriptions.get(role.code, (role.name, "이 역할에 별도로 연결된 와치냥 업무가 없습니다."))
        roles.append(RoleDescription(code=role.code, name=watch_role_name(role), label=label, description=description,
                                     account_count=count))

    codes = [role.code for role in roles]
    tasks = []

    def row(task, rule, *, allow=(), conditional=()):
        tasks.append(TaskPermission(
            task=task, rule=rule,
            allowed=[code for code in codes if code in allow],
            conditional=[code for code in codes if code in conditional and code not in allow],
        ))

    # log_roles.authorized_log_area, home._accessible_reports, home.approved_documents
    row("운영 지표·수집 현황 조회", "영역 권한 없이 조회할 수 있습니다.", allow=codes)
    for area, title in (("security", "보안 로그·사건 조회"), ("infrastructure", "인프라 로그·장애 조회")):
        permits = {ADMIN_ROLE, *(code for code, value in LOG_ROLE_AREAS.items() if value == area)}
        row(title, "관리자와 해당 영역 담당자가 조회합니다.", allow=permits)
    row("긴급 최종보 000판 생성", "작성 권한과 해당 영역 조회 권한이 함께 필요합니다. 복구 근거가 확인된 사건당 한 건만 생성합니다.",
        conditional={author})
    row("결재 전 보고서 조회", "관리자는 전체, 그 외에는 작성·상신·배정 등 관련된 판만 조회합니다. 보고서 작성자는 미배정 초안도 볼 수 있습니다.",
        allow={ADMIN_ROLE}, conditional=codes)
    row("결재 완료본 열람", "역할과 관계없이 해당 판의 상신자와 실제 승인·이관한 결재자만 열 수 있습니다.", conditional=codes)
    row("최종 승인본 PDF 다운로드", "관리자와 승인된 판의 작성자 및 해당 결재에서 승인·이관한 사람만 내려받습니다.",
        allow={ADMIN_ROLE}, conditional=codes)

    # access.workflow_access, routes.author_access, workflow.submit / decide
    row("버전·결재 이력 조회", "작성자는 담당 문서, 결재자는 자신에게 배정된 판만 조회합니다.", conditional={author, first, final})
    row("분석 재시도·재분석", "결재 완료 전, 재분석용 입력이 저장된 보고서에서 지원합니다.", conditional={author})
    row("초안 확인·버전 저장", "일일보고서와 긴급 최종보의 000판을 검토해 001판을 만듭니다. 상신 전 최신 작성본은 수정할 수 있습니다.", conditional={author})
    row("버전 삭제", "작성자가 저장한 미상신 작성 완료본만 삭제합니다. 000판과 반려를 포함한 모든 상신본은 보호합니다.", conditional={author})
    row("인용 근거 추가", "상신 전 또는 반려 보완 시 일일보고서는 기준일 로그에서, 긴급 최종보는 해당 사건의 로그에서 선택합니다.", conditional={author})
    row("상신·재상신", "본인이 작성한 최신 확인본을 1차로 올립니다. 반려 후에는 수정한 새 판으로 재상신합니다.", conditional={author})
    row("1차 전결", "해당 판에 배정된 1차 결재자에게 1차 결재 권한과 1차 전결권이 모두 필요합니다.", conditional={first, FIRST_FINALIZE_ROLE})
    row("2차 결재 요청", "상신자와 기존 결재자를 제외한 최종 승인 권한자를 선택합니다.", conditional={first})
    row("2차 최종 승인", "1차에서 올린 판에 배정된 2차 결재자가 최종 승인합니다.", conditional={final})
    row("반려", "현재 차수에 배정된 1·2차 결재자가 사유를 적어 반려합니다.", conditional={first, final})
    row("계정·권한 이력 조회", "관리자만 계정 목록, 권한 변경 이력과 보고서·권한 감사로그를 볼 수 있습니다.", allow={ADMIN_ROLE})
    row("권한 추가·회수", "본인과 탈퇴 계정은 제외하며, 계정에는 최소 한 개의 권한이 필요합니다.", conditional={ADMIN_ROLE})
    return PermissionGuide(roles=roles, tasks=tasks)

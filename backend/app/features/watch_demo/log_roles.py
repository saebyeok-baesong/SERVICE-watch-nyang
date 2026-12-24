"""로그 화면과 관리자 권한표가 공유하는 영역별 조회 권한."""

from typing import Literal

from app.core.exceptions import ForbiddenError
from app.core.principal import ADMIN_ROLE, Principal

LogArea = Literal["all", "infrastructure", "security"]
SECURITY_LOG_ROLE = "WATCH_SECURITY"
INFRASTRUCTURE_LOG_ROLE = "WATCH_INFRA"
LOG_ROLE_AREAS: dict[str, LogArea] = {
    SECURITY_LOG_ROLE: "security",
    INFRASTRUCTURE_LOG_ROLE: "infrastructure",
}


def authorized_log_area(principal: Principal, requested: LogArea) -> LogArea:
    if ADMIN_ROLE in principal.roles:
        return requested

    allowed = [area for role, area in LOG_ROLE_AREAS.items() if role in principal.roles]
    if requested in allowed:
        return requested
    if requested == "all" and allowed:
        return allowed[0] if len(allowed) == 1 else "all"
    raise ForbiddenError("FORBIDDEN", "이 영역의 로그를 조회할 권한이 없습니다.")

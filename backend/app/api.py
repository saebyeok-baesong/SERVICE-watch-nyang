from fastapi import APIRouter

from app.account.admin_router import router as users_admin_router
from app.account.me_router import router as users_me_router
from app.auth.router import router as auth_router
from app.codes.admin_router import router as codes_admin_router
from app.codes.router import router as codes_router
from app.core.config import settings
from app.features.ops.router import router as ops_read_router
from app.features.watch.ops_router import router as ops_notify_router
from app.features.watch.router import router as watch_router
from app.features.watch_demo import people
from app.features.watch_reports.incidents import router as incidents_router
from app.features.watch_reports.router import router as reporting_router


def create_api_router() -> APIRouter:
    router = APIRouter()
    router.include_router(auth_router)
    router.include_router(users_me_router)  # /users/{user_id} 보다 먼저
    router.include_router(users_admin_router)
    router.include_router(codes_router)
    router.include_router(codes_admin_router)
    router.include_router(watch_router)
    # 통합 API(OPS) 장애 알림 수신. 사용자 로그인 대신 HMAC 서명으로 확인합니다
    router.include_router(ops_notify_router)
    router.include_router(ops_read_router)
    router.include_router(reporting_router)
    router.include_router(incidents_router)
    router.include_router(people.router, prefix="/watch")
    if settings.app_env == "local":
        router.include_router(people.router, prefix="/watch-demo")
    return router

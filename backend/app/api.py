from fastapi import APIRouter

from app.account.admin_router import router as users_admin_router
from app.account.me_router import router as users_me_router
from app.auth.router import router as auth_router
from app.codes.admin_router import router as codes_admin_router
from app.codes.router import router as codes_router
from app.core.config import settings
from app.features.watch.router import router as watch_router

# 모든 라우터를 여기서 한 번에 등록합니다. main.py 에서 "/api" 아래에 붙습니다.
api_router = APIRouter()

# 킷 (공통 기반)
api_router.include_router(auth_router)
api_router.include_router(users_me_router)  # /users/{user_id} 보다 먼저
api_router.include_router(users_admin_router)
api_router.include_router(codes_router)
api_router.include_router(codes_admin_router)

# 와치냥 기능 (기본 룰셋 단건 로그 평가 · 서비스 Webhook 알림 API)
api_router.include_router(watch_router)

# 로컬 가상 데이터 미리보기. 운영 환경에서는 등록하지 않는다.

if settings.app_env == "local":
    from app.features.watch_demo.home import router as watch_demo_router
    from app.features.watch_demo.people import router as watch_people_router
    from app.features.watch_demo.routes import router as report_workflow_router

    api_router.include_router(watch_demo_router)
    api_router.include_router(watch_people_router)
    api_router.include_router(report_workflow_router)

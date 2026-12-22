from fastapi import APIRouter

from app.account.admin_router import router as users_admin_router
from app.account.me_router import router as users_me_router
from app.auth.router import router as auth_router
from app.codes.admin_router import router as codes_admin_router
from app.codes.router import router as codes_router
from app.features.watch.ops_router import router as ops_notify_router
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

# 통합 API(OPS) 장애 알림 수신. 사용자 로그인 대신 HMAC 서명으로 확인합니다
api_router.include_router(ops_notify_router)

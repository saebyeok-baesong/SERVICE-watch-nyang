from fastapi import APIRouter

from app.account.admin_router import router as users_admin_router
from app.account.me_router import router as users_me_router
from app.auth.router import router as auth_router
from app.codes.admin_router import router as codes_admin_router
from app.codes.router import router as codes_router

# 모든 라우터를 여기서 한 번에 등록합니다. main.py 에서 "/api" 아래에 붙습니다.
api_router = APIRouter()

# 킷 (공통 기반)
api_router.include_router(auth_router)
api_router.include_router(users_me_router)  # /users/{user_id} 보다 먼저
api_router.include_router(users_admin_router)
api_router.include_router(codes_router)
api_router.include_router(codes_admin_router)

# 와치냥 기능 (대시보드·로그 목록/상세·보고서·검토/승인/전달 API)
# TODO: 와치냥 라우터는 아직 없습니다. 기본 API를 만들면 여기에 등록합니다 (추후 업데이트).

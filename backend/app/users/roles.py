# 역할 코드. roles 테이블의 code 값과 같습니다 (초기 데이터는 마이그레이션에서 넣음).
# 역할은 회원 데이터라 users 에 둡니다. 관리자 역할(ADMIN_ROLE)과 권한 검사는 core/principal.py 에 있습니다.
# 멤버 관리에서 편집하는 공통 역할입니다. 와치냥 업무 권한은 사람·역할에서 편집합니다.
MASTER = "MASTER"
OWNER = "OWNER"
VIEWER = "VIEWER"
WRITER = "WRITER"

COMMON_ROLES = (MASTER, OWNER, VIEWER, WRITER)
ALL = COMMON_ROLES

DEFAULT_ROLE = VIEWER  # 가입하면 받는 역할

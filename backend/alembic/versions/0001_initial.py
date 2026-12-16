"""Watch냥 초기 스키마

users·roles·auth 토큰·약관·공통 코드, 감사 로그(audit.sec_audit_log 월 파티션, 해시 체인 머리).
SQL 본문은 0001_initial_schema.sql 에 있습니다.

Revision ID: 0001_initial
Revises:
"""

from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "0001_initial"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SQL = Path(__file__).with_name("0001_initial_schema.sql")


def upgrade() -> None:
    # psycopg 가 % 를 자리표시자로 읽으므로 %% 로 바꿔 넣습니다
    sql = _SQL.read_text(encoding="utf-8").replace("%", "%%")
    op.get_bind().exec_driver_sql(sql)


def downgrade() -> None:
    op.execute("DROP SCHEMA IF EXISTS audit CASCADE")
    for table in (
        "user_term_agreements",
        "user_roles",
        "auth_login_id_mails",
        "auth_refresh_tokens",
        "password_reset_tokens",
        "email_verifications",
        "common_codes",
        "common_code_groups",
        "terms",
        "roles",
        "users",
    ):
        op.execute(f"DROP TABLE IF EXISTS public.{table} CASCADE")
    for enum in ("log_outcome_t", "log_level_t", "log_category_t"):
        op.execute(f"DROP TYPE IF EXISTS public.{enum}")

"""Register the first approver's optional finalization permission without granting it."""

from alembic import op

revision = "0004_first_finalize"
down_revision = "0003_reporting"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        INSERT INTO public.roles (code, name)
        VALUES ('WATCH_REPORT_FIRST_FINALIZE', '보고서 1차 전결권')
        ON CONFLICT (code) DO NOTHING
    """)


def downgrade() -> None:
    # Keep any explicit assignments. Never cascade a role removal to accounts.
    op.execute("""
        DELETE FROM public.roles r
        WHERE r.code='WATCH_REPORT_FIRST_FINALIZE' AND r.name='보고서 1차 전결권'
          AND NOT EXISTS (SELECT 1 FROM public.user_roles ur WHERE ur.role_id=r.id)
    """)

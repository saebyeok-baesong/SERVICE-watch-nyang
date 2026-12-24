"""Accept infrastructure display numbers without rewriting historical reports."""

from alembic import op

revision = "0008_inf_reports"
down_revision = "0007_citation_errors"
branch_labels = None
depends_on = None


def _replace_identity(prefixes: str) -> None:
    # One transactional DDL change. If a downgrade would invalidate INF reports,
    # PostgreSQL refuses it and retains the original constraint and every row.
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(f"""
        ALTER TABLE public.wn_report
          DROP CONSTRAINT ck_wn_report_identity,
          ADD CONSTRAINT ck_wn_report_identity CHECK (
            (kind = 'daily' AND report_date IS NOT NULL AND incident_id IS NULL
             AND report_no = 'RPT-D-' || to_char(report_date, 'YYYYMMDD')) OR
            (kind = 'incident' AND report_date IS NULL AND incident_id IS NOT NULL
             AND incident_id ~ '^({prefixes})-[0-9]{{8}}-[0-9]{{3}}$'
             AND report_no = 'RPT-I-' || incident_id)
          )
    """)


def upgrade() -> None:
    _replace_identity("SEC|INF|INC")


def downgrade() -> None:
    _replace_identity("SEC|INC")

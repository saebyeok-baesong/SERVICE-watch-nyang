"""Preserve one OPS metrics response per KST reporting day."""

from alembic import op

revision = "0010_ops_daily_http"
down_revision = "0009_wn_alert_receipt"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE wn_log.daily_http_summary (
            report_date date PRIMARY KEY,
            summary jsonb NOT NULL CHECK (jsonb_typeof(summary) = 'object'),
            collected_at timestamptz NOT NULL DEFAULT clock_timestamp()
        )
    """)


def downgrade():
    op.execute("DROP TABLE wn_log.daily_http_summary")

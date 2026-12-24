"""Keep only safe citation diagnostics with the original model attempt."""

from alembic import op

revision = "0007_citation_errors"
down_revision = "0006_wn_log"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("""
        ALTER TABLE wn_reporting.ai_report_attempt
            ADD COLUMN requested_by integer REFERENCES public.users(id) ON DELETE SET NULL,
            ADD COLUMN citation_errors jsonb,
            ADD CONSTRAINT ck_attempt_citation_errors CHECK (
                citation_errors IS NULL OR (
                    status = 'failed' AND jsonb_typeof(citation_errors) = 'array'
                    AND jsonb_array_length(citation_errors) > 0
                )
            )
    """)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("""
        LOCK TABLE wn_reporting.ai_report_attempt IN ACCESS EXCLUSIVE MODE;
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM wn_reporting.ai_report_attempt
                       WHERE requested_by IS NOT NULL OR citation_errors IS NOT NULL) THEN
                RAISE EXCEPTION 'Cannot discard recorded AI attempt metadata';
            END IF;
        END $$;
        ALTER TABLE wn_reporting.ai_report_attempt
            DROP CONSTRAINT ck_attempt_citation_errors,
            DROP COLUMN citation_errors, DROP COLUMN requested_by
    """)

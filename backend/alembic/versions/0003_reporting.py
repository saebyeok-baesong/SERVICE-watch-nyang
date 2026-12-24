"""Register reporting roles and bring analysis and revision history under Alembic.

A legacy local database keeps automatically updatable aliases for the old preview.
New installations have no dependency on the preview schema or its seed scripts.
"""

from alembic import op

revision = "0003_reporting"
down_revision = "0002_watch_report"
branch_labels = None
depends_on = None

_TABLES = (
    "analysis_input", "analysis_attempt", "saved_candidate", "revision_edit",
    "approval_resubmission", "ai_report_input", "ai_report_attempt",
)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("CREATE SCHEMA IF NOT EXISTS wn_reporting")
    for table in _TABLES:
        # Moving the original object keeps rows, keys, constraints and referencing FKs intact.
        # Never merge two independently populated histories.
        op.execute(f"""
        DO $$
        BEGIN
            IF to_regclass('wn_reporting.{table}') IS NOT NULL THEN
                RAISE EXCEPTION 'Unexpected existing table wn_reporting.{table}';
            END IF;
            IF to_regclass('wn_report_demo.{table}') IS NOT NULL THEN
                ALTER TABLE wn_report_demo.{table} SET SCHEMA wn_reporting;
                CREATE VIEW wn_report_demo.{table} AS SELECT * FROM wn_reporting.{table};
            END IF;
        END $$;
        """)
    # The view created before RENAME retains the old column name for legacy readers.
    op.execute("""
    ALTER TABLE IF EXISTS wn_reporting.ai_report_input RENAME COLUMN sample_day TO report_date;
    ALTER INDEX IF EXISTS wn_reporting.ix_demo_analysis_attempt_revision RENAME TO ix_analysis_attempt_revision;
    """)
    op.execute("""
    CREATE TABLE IF NOT EXISTS wn_reporting.analysis_input (
        revision_id uuid NOT NULL REFERENCES public.wn_report_revision(id),
        input_no integer NOT NULL CHECK (input_no > 0),
        logs jsonb NOT NULL CHECK (jsonb_typeof(logs) = 'array'),
        captured_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY (revision_id, input_no)
    );

    CREATE TABLE IF NOT EXISTS wn_reporting.analysis_attempt (
        id uuid PRIMARY KEY,
        revision_id uuid NOT NULL,
        input_no integer NOT NULL,
        mode text NOT NULL CHECK (mode IN ('original', 'retry', 'latest')),
        result jsonb NOT NULL CHECK (jsonb_typeof(result) = 'object'),
        attempted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        FOREIGN KEY (revision_id, input_no)
            REFERENCES wn_reporting.analysis_input(revision_id, input_no)
    );

    CREATE INDEX IF NOT EXISTS ix_analysis_attempt_revision
        ON wn_reporting.analysis_attempt (revision_id, attempted_at DESC);

    CREATE TABLE IF NOT EXISTS wn_reporting.saved_candidate (
        revision_id uuid PRIMARY KEY REFERENCES public.wn_report_revision(id),
        attempt_id uuid NOT NULL UNIQUE REFERENCES wn_reporting.analysis_attempt(id)
    );

    CREATE TABLE IF NOT EXISTS wn_reporting.revision_edit (
        revision_id uuid PRIMARY KEY REFERENCES public.wn_report_revision(id),
        base_revision_id uuid NOT NULL UNIQUE REFERENCES public.wn_report_revision(id)
    );

    CREATE TABLE IF NOT EXISTS wn_reporting.approval_resubmission (
        request_id uuid PRIMARY KEY REFERENCES public.wn_approval_request(id),
        previous_request_id uuid NOT NULL UNIQUE REFERENCES public.wn_approval_request(id)
    );

    CREATE TABLE IF NOT EXISTS wn_reporting.ai_report_input (
        report_no text PRIMARY KEY,
        kind text NOT NULL CHECK (kind IN ('daily', 'incident')),
        report_date date NOT NULL,
        incident_id text,
        provider text NOT NULL CHECK (provider IN ('openai', 'apple')),
        model text NOT NULL,
        system_prompt text NOT NULL,
        request_text text NOT NULL,
        sources jsonb NOT NULL CHECK (jsonb_typeof(sources) = 'array'),
        captured_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        CHECK ((kind = 'incident') = (incident_id IS NOT NULL))
    );

    CREATE TABLE IF NOT EXISTS wn_reporting.ai_report_attempt (
        report_no text NOT NULL REFERENCES wn_reporting.ai_report_input(report_no),
        attempt_no integer NOT NULL CHECK (attempt_no > 0),
        status text NOT NULL CHECK (status IN ('running', 'failed', 'succeeded')),
        started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        finished_at timestamptz,
        error_code text,
        revision_id uuid REFERENCES public.wn_report_revision(id),
        PRIMARY KEY (report_no, attempt_no),
        CHECK ((status = 'running') = (finished_at IS NULL)),
        CHECK ((status = 'failed') = (error_code IS NOT NULL)),
        CHECK ((status = 'succeeded') = (revision_id IS NOT NULL))
    );
    """)
    op.execute("""
    INSERT INTO public.roles (code, name)
    SELECT item.code, item.name FROM (VALUES
        ('WATCH_SECURITY', '보안 담당'),
        ('WATCH_INFRA', '인프라 담당'),
        ('WATCH_REPORT_AUTHOR', '보고서 작성 담당자'),
        ('WATCH_REPORT_FIRST', '보고서 1차 결재자'),
        ('WATCH_REPORT_FINAL', '보고서 2차 최종 결재자')
    ) AS item(code, name)
    WHERE NOT EXISTS (SELECT 1 FROM public.roles r WHERE r.code = item.code)
    ON CONFLICT (code) DO NOTHING
    """)


def downgrade() -> None:
    # Restore the previous layout without deleting any history or user role assignments.
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("CREATE SCHEMA IF NOT EXISTS wn_report_demo")
    op.execute("ALTER TABLE wn_reporting.ai_report_input RENAME COLUMN report_date TO sample_day")
    op.execute("ALTER INDEX wn_reporting.ix_analysis_attempt_revision RENAME TO ix_demo_analysis_attempt_revision")
    for table in reversed(_TABLES):
        op.execute(f"DROP VIEW IF EXISTS wn_report_demo.{table}")
        op.execute(f"ALTER TABLE wn_reporting.{table} SET SCHEMA wn_report_demo")

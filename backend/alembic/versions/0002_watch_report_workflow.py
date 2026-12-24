"""Add Watch냥 report numbering and approval records.

Revision ID: 0002_watch_report
Revises: 0001_initial

Only service-owned tables are created. Incident/log source tables are not modified.
"""

from alembic import op

revision = "0002_watch_report"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE wn_report (
        id uuid PRIMARY KEY,
        report_no text NOT NULL UNIQUE,
        kind text NOT NULL CHECK (kind IN ('daily', 'incident')),
        report_date date,
        incident_id text,
        title text NOT NULL,
        created_by integer REFERENCES public.users(id),
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT ck_wn_report_identity CHECK (
            (kind = 'daily' AND report_date IS NOT NULL AND incident_id IS NULL
             AND report_no = 'RPT-D-' || to_char(report_date, 'YYYYMMDD')) OR
            (kind = 'incident' AND report_date IS NULL AND incident_id IS NOT NULL
             AND incident_id ~ '^(SEC|INC)-[0-9]{8}-[0-9]{3}$'
             AND report_no = 'RPT-I-' || incident_id)
        ),
        CONSTRAINT uq_wn_daily_date UNIQUE (report_date),
        CONSTRAINT uq_wn_incident_id UNIQUE (incident_id)
    )
    """)
    op.execute("""
    CREATE TABLE wn_report_revision (
        id uuid PRIMARY KEY,
        report_id uuid NOT NULL REFERENCES wn_report(id),
        revision_no integer NOT NULL CHECK (revision_no BETWEEN 0 AND 999),
        title text NOT NULL,
        report_stage text CHECK (report_stage IN ('initial', 'progress', 'final')),
        body_markdown text NOT NULL,
        appendix_markdown text,
        content_format_version integer NOT NULL DEFAULT 1 CHECK (content_format_version > 0),
        status text NOT NULL DEFAULT 'draft' CHECK (status IN
            ('draft','completed','approval_pending','approved','rejected','delivered')),
        source_type text NOT NULL CHECK (source_type IN ('ai','human','mixed','system')),
        ai_provider text,
        ai_model text,
        generated_at timestamptz,
        created_by integer REFERENCES public.users(id),
        created_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT uq_wn_report_revision UNIQUE (report_id, revision_no)
    )
    """)
    op.execute("""
    CREATE TABLE wn_report_evidence (
        id uuid PRIMARY KEY,
        revision_id uuid NOT NULL REFERENCES wn_report_revision(id),
        ref_label text NOT NULL,
        source_system text NOT NULL,
        source_type text NOT NULL,
        source_id text NOT NULL,
        source_revision text,
        masked_excerpt text,
        observed_at timestamptz,
        retrieved_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT uq_wn_revision_evidence_label UNIQUE (revision_id, ref_label)
    )
    """)
    op.execute(
        "CREATE INDEX ix_wn_evidence_source ON wn_report_evidence (source_system, source_type, source_id)"
    )
    op.execute("""
    CREATE TABLE wn_approval_request (
        id uuid PRIMARY KEY,
        revision_id uuid NOT NULL REFERENCES wn_report_revision(id),
        requested_by integer NOT NULL REFERENCES public.users(id),
        requested_at timestamptz NOT NULL DEFAULT now(),
        status text NOT NULL CHECK (status IN ('pending','approved','rejected','invalidated')),
        content_digest text NOT NULL,
        report_hash text,
        hash_scope text NOT NULL CHECK (hash_scope IN ('content_only','content_and_recipients')),
        CONSTRAINT ck_wn_approval_hash CHECK
            (hash_scope <> 'content_and_recipients' OR report_hash IS NOT NULL),
        CONSTRAINT uq_wn_approval_revision_id UNIQUE (id, revision_id)
    )
    """)
    op.execute(
        "CREATE INDEX ix_wn_approval_request_status ON wn_approval_request (status)"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_wn_one_pending_approval ON wn_approval_request (revision_id) WHERE status = 'pending'"
    )
    op.execute("""
    CREATE TABLE wn_approval_step (
        id uuid PRIMARY KEY,
        request_id uuid NOT NULL REFERENCES wn_approval_request(id),
        step_no integer NOT NULL CHECK (step_no > 0),
        approver_id integer NOT NULL REFERENCES public.users(id),
        decision text NOT NULL DEFAULT 'pending' CHECK (decision IN ('pending','approved','rejected')),
        action text CHECK (action IN ('next','final','final_and_send','reject')),
        reason_code text,
        reason_text text,
        decided_at timestamptz,
        CONSTRAINT ck_wn_step_decision CHECK (
            (decision = 'pending' AND action IS NULL AND decided_at IS NULL) OR
            (decision = 'approved' AND action IS NOT NULL AND action IN ('next','final','final_and_send') AND decided_at IS NOT NULL) OR
            (decision = 'rejected' AND action IS NOT NULL AND action = 'reject' AND decided_at IS NOT NULL
             AND (NULLIF(btrim(reason_code), '') IS NOT NULL OR NULLIF(btrim(reason_text), '') IS NOT NULL))
        ),
        CONSTRAINT uq_wn_approval_step UNIQUE (request_id, step_no),
        CONSTRAINT uq_wn_approval_person UNIQUE (request_id, approver_id)
    )
    """)
    op.execute(
        "CREATE UNIQUE INDEX uq_wn_one_pending_step ON wn_approval_step (request_id) WHERE decision = 'pending'"
    )
    op.execute(
        "CREATE INDEX ix_wn_approval_step_user ON wn_approval_step (approver_id, decision)"
    )
    op.execute("""
    CREATE TABLE wn_delivery_batch (
        id uuid PRIMARY KEY,
        revision_id uuid NOT NULL REFERENCES wn_report_revision(id),
        approval_request_id uuid NOT NULL,
        requested_by integer NOT NULL REFERENCES public.users(id),
        approved_package_digest text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        status text NOT NULL CHECK (status IN ('pending','completed','partial_failure','failed')),
        CONSTRAINT fk_wn_delivery_same_approval_revision FOREIGN KEY (approval_request_id, revision_id)
            REFERENCES wn_approval_request(id, revision_id)
    )
    """)
    op.execute("""
    CREATE TABLE wn_delivery_recipient (
        id uuid PRIMARY KEY,
        batch_id uuid NOT NULL REFERENCES wn_delivery_batch(id),
        recipient_user_id integer REFERENCES public.users(id),
        recipient_ref text,
        channel text NOT NULL CHECK (channel IN ('email','discord','in_app')),
        status text NOT NULL CHECK (status IN ('pending','sent','failed')),
        CONSTRAINT ck_wn_delivery_recipient CHECK (recipient_user_id IS NOT NULL OR NULLIF(btrim(recipient_ref), '') IS NOT NULL)
    )
    """)
    op.execute(
        "CREATE INDEX ix_wn_delivery_recipient_user ON wn_delivery_recipient (recipient_user_id, status)"
    )
    op.execute("""
    CREATE TABLE wn_delivery_attempt (
        id uuid PRIMARY KEY,
        recipient_id uuid NOT NULL REFERENCES wn_delivery_recipient(id),
        attempt_no integer NOT NULL CHECK (attempt_no > 0),
        attempted_at timestamptz NOT NULL DEFAULT now(),
        result text NOT NULL CHECK (result IN ('success','failed')),
        error_code text,
        CONSTRAINT uq_wn_delivery_attempt UNIQUE (recipient_id, attempt_no)
    )
    """)
    op.execute("""
    CREATE TABLE wn_report_read (
        id uuid PRIMARY KEY,
        recipient_id uuid NOT NULL REFERENCES wn_delivery_recipient(id),
        reader_user_id integer NOT NULL REFERENCES public.users(id),
        read_at timestamptz NOT NULL DEFAULT now()
    )
    """)
    op.execute("""
    CREATE TABLE wn_report_included_revision (
        daily_revision_id uuid NOT NULL REFERENCES wn_report_revision(id),
        included_revision_id uuid NOT NULL REFERENCES wn_report_revision(id),
        sort_order integer NOT NULL CHECK (sort_order > 0),
        PRIMARY KEY (daily_revision_id, included_revision_id),
        CHECK (daily_revision_id <> included_revision_id)
    )
    """)

    # 문서 번호는 보고서 고유 번호와 판 번호를 결합해 일관되게 표시한다.
    op.execute("""
    CREATE VIEW wn_report_document AS
    SELECT r.id AS report_id, v.id AS revision_id, r.kind, r.report_date,
           r.incident_id, r.report_no, v.revision_no,
           r.report_no || '-' || lpad(v.revision_no::text, 3, '0') AS document_no,
           v.title, v.report_stage, v.status, v.created_at
    FROM wn_report r JOIN wn_report_revision v ON v.report_id = r.id
    """)


def downgrade() -> None:
    op.execute("DROP VIEW wn_report_document")
    for name in (
        "wn_report_included_revision",
        "wn_report_read",
        "wn_delivery_attempt",
        "wn_delivery_recipient",
        "wn_delivery_batch",
        "wn_approval_step",
        "wn_approval_request",
        "wn_report_evidence",
        "wn_report_revision",
        "wn_report",
    ):
        op.drop_table(name)

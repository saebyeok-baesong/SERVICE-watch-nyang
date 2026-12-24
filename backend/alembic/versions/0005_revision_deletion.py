"""Retain withdrawn working versions, their evidence and their original lineage."""

from alembic import op

revision = "0005_revision_deletion"
down_revision = "0004_first_finalize"
branch_labels = None
depends_on = None

# A previous child can be deleted and a new one saved from the same base or analysis.
_LINKS = (("revision_edit", "base_revision_id"), ("saved_candidate", "attempt_id"))


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("""
        ALTER TABLE public.wn_report_revision
          ADD COLUMN deleted_yn text NOT NULL DEFAULT 'N',
          ADD COLUMN deleted_at timestamptz,
          ADD COLUMN deleted_by integer REFERENCES public.users(id),
          ADD CONSTRAINT ck_wn_revision_deletion CHECK (
            (deleted_yn='N' AND deleted_at IS NULL AND deleted_by IS NULL)
            OR (deleted_yn='Y' AND deleted_at IS NOT NULL AND deleted_by IS NOT NULL
                AND created_by IS NOT NULL AND deleted_by=created_by
                AND revision_no>0 AND source_type='human' AND status='completed')
          ),
          ADD CONSTRAINT uq_wn_revision_deletion UNIQUE(id, deleted_yn)
    """)
    for table, key in _LINKS:
        # The FK propagates the deletion marker. Keep one live child per source.
        op.execute(f"""
            ALTER TABLE wn_reporting.{table}
              ADD COLUMN deleted_yn text NOT NULL DEFAULT 'N',
              ADD CONSTRAINT fk_{table}_deletion FOREIGN KEY (revision_id, deleted_yn)
                REFERENCES public.wn_report_revision(id, deleted_yn) ON UPDATE CASCADE,
              DROP CONSTRAINT {table}_{key}_key
        """)
        op.execute(f"""
            CREATE UNIQUE INDEX uq_{table}_active ON wn_reporting.{table} ({key}) WHERE deleted_yn='N'
        """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT FROM public.wn_report_revision WHERE deleted_yn='Y') THEN
            RAISE EXCEPTION 'Cannot discard report deletion history';
          END IF;
        END $$;
    """)
    for table, key in _LINKS:
        op.execute(f"""
            ALTER TABLE wn_reporting.{table} DROP COLUMN deleted_yn,
              ADD CONSTRAINT {table}_{key}_key UNIQUE ({key})
        """)
    op.execute("""
        ALTER TABLE public.wn_report_revision
          DROP COLUMN deleted_by, DROP COLUMN deleted_at, DROP COLUMN deleted_yn
    """)

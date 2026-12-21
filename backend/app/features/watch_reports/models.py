"""Report storage metadata; workflow authorization belongs in the service layer."""

from sqlalchemy import (
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    MetaData,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)

from app.core.database import Base

metadata: MetaData = Base.metadata


def uid(name, *args, **kwargs):
    return Column(name, Uuid, *args, **kwargs)


def txt(name, *args, **kwargs):
    return Column(name, Text, *args, **kwargs)


def ts(name, **kwargs):
    return Column(name, DateTime(timezone=True), **kwargs)


def user(name, nullable=True):
    return Column(name, Integer, ForeignKey("users.id"), nullable=nullable)


report = Table(
    "wn_report",
    metadata,
    uid("id", primary_key=True),
    txt("report_no", nullable=False, unique=True),
    txt("kind", nullable=False),
    Column("report_date", Date),
    txt("incident_id"),
    txt("title", nullable=False),
    user("created_by"),
    ts("created_at", nullable=False, server_default=text("now()")),
    ts("updated_at", nullable=False, server_default=text("now()")),
    CheckConstraint("kind IN ('daily', 'incident')"),
    CheckConstraint(
        "(kind = 'daily' AND report_date IS NOT NULL AND incident_id IS NULL AND report_no = 'RPT-D-' || to_char(report_date, 'YYYYMMDD')) OR (kind = 'incident' AND report_date IS NULL AND incident_id IS NOT NULL AND incident_id ~ '^(SEC|INC)-[0-9]{8}-[0-9]{3}$' AND report_no = 'RPT-I-' || incident_id)",
        name="ck_wn_report_identity",
    ),
    UniqueConstraint("report_date", name="uq_wn_daily_date"),
    UniqueConstraint("incident_id", name="uq_wn_incident_id"),
)
revision = Table(
    "wn_report_revision",
    metadata,
    uid("id", primary_key=True),
    uid("report_id", ForeignKey("wn_report.id"), nullable=False),
    Column("revision_no", Integer, nullable=False),
    txt("title", nullable=False),
    txt("report_stage"),
    txt("body_markdown", nullable=False),
    txt("appendix_markdown"),
    Column("content_format_version", Integer, nullable=False, server_default=text("1")),
    txt("status", nullable=False, server_default=text("'draft'")),
    txt("source_type", nullable=False),
    txt("ai_provider"),
    txt("ai_model"),
    ts("generated_at"),
    user("created_by"),
    ts("created_at", nullable=False, server_default=text("now()")),
    CheckConstraint("revision_no BETWEEN 0 AND 999"),
    CheckConstraint("report_stage IN ('initial', 'progress', 'final')"),
    CheckConstraint("content_format_version > 0"),
    CheckConstraint(
        "status IN ('draft','completed','approval_pending','approved','rejected','delivered')"
    ),
    CheckConstraint("source_type IN ('ai','human','mixed','system')"),
    UniqueConstraint("report_id", "revision_no", name="uq_wn_report_revision"),
)
evidence = Table(
    "wn_report_evidence",
    metadata,
    uid("id", primary_key=True),
    uid("revision_id", ForeignKey("wn_report_revision.id"), nullable=False),
    txt("ref_label", nullable=False),
    txt("source_system", nullable=False),
    txt("source_type", nullable=False),
    txt("source_id", nullable=False),
    txt("source_revision"),
    txt("masked_excerpt"),
    ts("observed_at"),
    ts("retrieved_at", nullable=False, server_default=text("now()")),
    UniqueConstraint("revision_id", "ref_label", name="uq_wn_revision_evidence_label"),
    Index("ix_wn_evidence_source", "source_system", "source_type", "source_id"),
)
approval_request = Table(
    "wn_approval_request",
    metadata,
    uid("id", primary_key=True),
    uid("revision_id", ForeignKey("wn_report_revision.id"), nullable=False),
    user("requested_by", False),
    ts("requested_at", nullable=False, server_default=text("now()")),
    txt("status", nullable=False),
    txt("content_digest", nullable=False),
    txt("report_hash"),
    txt("hash_scope", nullable=False),
    CheckConstraint("status IN ('pending','approved','rejected','invalidated')"),
    CheckConstraint("hash_scope IN ('content_only','content_and_recipients')"),
    CheckConstraint(
        "hash_scope <> 'content_and_recipients' OR report_hash IS NOT NULL",
        name="ck_wn_approval_hash",
    ),
    UniqueConstraint("id", "revision_id", name="uq_wn_approval_revision_id"),
    Index("ix_wn_approval_request_status", "status"),
    Index(
        "uq_wn_one_pending_approval",
        "revision_id",
        unique=True,
        postgresql_where=text("status = 'pending'"),
    ),
)
approval_step = Table(
    "wn_approval_step",
    metadata,
    uid("id", primary_key=True),
    uid("request_id", ForeignKey("wn_approval_request.id"), nullable=False),
    Column("step_no", Integer, nullable=False),
    user("approver_id", False),
    txt("decision", nullable=False, server_default=text("'pending'")),
    txt("action"),
    txt("reason_code"),
    txt("reason_text"),
    ts("decided_at"),
    CheckConstraint("step_no > 0"),
    CheckConstraint("decision IN ('pending','approved','rejected')"),
    CheckConstraint("action IN ('next','final','final_and_send','reject')"),
    CheckConstraint(
        "(decision = 'pending' AND action IS NULL AND decided_at IS NULL) OR (decision = 'approved' AND action IS NOT NULL AND action IN ('next','final','final_and_send') AND decided_at IS NOT NULL) OR (decision = 'rejected' AND action IS NOT NULL AND action = 'reject' AND decided_at IS NOT NULL AND (NULLIF(btrim(reason_code), '') IS NOT NULL OR NULLIF(btrim(reason_text), '') IS NOT NULL))",
        name="ck_wn_step_decision",
    ),
    UniqueConstraint("request_id", "step_no", name="uq_wn_approval_step"),
    UniqueConstraint("request_id", "approver_id", name="uq_wn_approval_person"),
    Index(
        "uq_wn_one_pending_step",
        "request_id",
        unique=True,
        postgresql_where=text("decision = 'pending'"),
    ),
    Index("ix_wn_approval_step_user", "approver_id", "decision"),
)
delivery_batch = Table(
    "wn_delivery_batch",
    metadata,
    uid("id", primary_key=True),
    uid("revision_id", ForeignKey("wn_report_revision.id"), nullable=False),
    uid("approval_request_id", nullable=False),
    user("requested_by", False),
    txt("approved_package_digest", nullable=False),
    ts("created_at", nullable=False, server_default=text("now()")),
    txt("status", nullable=False),
    CheckConstraint("status IN ('pending','completed','partial_failure','failed')"),
    ForeignKeyConstraint(
        ["approval_request_id", "revision_id"],
        ["wn_approval_request.id", "wn_approval_request.revision_id"],
        name="fk_wn_delivery_same_approval_revision",
    ),
)
delivery_recipient = Table(
    "wn_delivery_recipient",
    metadata,
    uid("id", primary_key=True),
    uid("batch_id", ForeignKey("wn_delivery_batch.id"), nullable=False),
    user("recipient_user_id"),
    txt("recipient_ref"),
    txt("channel", nullable=False),
    txt("status", nullable=False),
    CheckConstraint("channel IN ('email','discord','in_app')"),
    CheckConstraint("status IN ('pending','sent','failed')"),
    CheckConstraint(
        "recipient_user_id IS NOT NULL OR NULLIF(btrim(recipient_ref), '') IS NOT NULL",
        name="ck_wn_delivery_recipient",
    ),
    Index("ix_wn_delivery_recipient_user", "recipient_user_id", "status"),
)
delivery_attempt = Table(
    "wn_delivery_attempt",
    metadata,
    uid("id", primary_key=True),
    uid("recipient_id", ForeignKey("wn_delivery_recipient.id"), nullable=False),
    Column("attempt_no", Integer, nullable=False),
    ts("attempted_at", nullable=False, server_default=text("now()")),
    txt("result", nullable=False),
    txt("error_code"),
    CheckConstraint("attempt_no > 0"),
    CheckConstraint("result IN ('success','failed')"),
    UniqueConstraint("recipient_id", "attempt_no", name="uq_wn_delivery_attempt"),
)
report_read = Table(
    "wn_report_read",
    metadata,
    uid("id", primary_key=True),
    uid("recipient_id", ForeignKey("wn_delivery_recipient.id"), nullable=False),
    user("reader_user_id", False),
    ts("read_at", nullable=False, server_default=text("now()")),
)
included_revision = Table(
    "wn_report_included_revision",
    metadata,
    uid("daily_revision_id", ForeignKey("wn_report_revision.id"), primary_key=True),
    uid("included_revision_id", ForeignKey("wn_report_revision.id"), primary_key=True),
    Column("sort_order", Integer, nullable=False),
    CheckConstraint("sort_order > 0"),
    CheckConstraint("daily_revision_id <> included_revision_id"),
)

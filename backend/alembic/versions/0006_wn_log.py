"""Shared WatchNyang log storage. Does not read the local fixtures or move evidence."""

from alembic import op

revision = "0006_wn_log"
down_revision = "0005_revision_deletion"
branch_labels = None
depends_on = None

# Child tables first. A downgrade must never discard collected records.
_TABLES = (
    "daily_metric", "daily_collection", "daily_lookup_run",
    "incident_history", "incident_evidence", "incident",
    "inf_telemetry", "inf_service_event", "sec_event_log",
)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    # Refuse to adopt a pre-existing schema with unknown ownership or contents.
    op.execute("CREATE SCHEMA wn_log")
    op.execute("""
        CREATE TABLE wn_log.sec_event_log (
            id bigserial PRIMARY KEY,
            event_id uuid NOT NULL UNIQUE,
            occurred_at timestamptz NOT NULL,
            service_id text NOT NULL,
            event_name text NOT NULL,
            level text NOT NULL,
            incident_id text,
            payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
            received_at timestamptz NOT NULL DEFAULT now(),
            collected_at timestamptz NOT NULL DEFAULT clock_timestamp()
        );
        CREATE INDEX ix_sec_event_service_time ON wn_log.sec_event_log (service_id, occurred_at DESC, id DESC);
        CREATE INDEX ix_sec_event_name_time ON wn_log.sec_event_log (event_name, occurred_at DESC);
        CREATE INDEX ix_sec_event_level_time ON wn_log.sec_event_log (level, occurred_at DESC);
        CREATE INDEX ix_sec_event_incident_time ON wn_log.sec_event_log (incident_id, occurred_at)
            WHERE incident_id IS NOT NULL;
        COMMENT ON COLUMN wn_log.sec_event_log.incident_id IS '보안팀 원본 사건 번호. 사건 미연결 시 NULL';
        COMMENT ON COLUMN wn_log.sec_event_log.collected_at IS '와치냥 적재 시각. received_at은 통합 API 수신 시각';
    """)
    op.execute("""
        CREATE TABLE wn_log.inf_service_event (
            event_id uuid PRIMARY KEY,
            occurred_at timestamptz NOT NULL,
            event_received_at timestamptz NOT NULL DEFAULT now(),
            service text NOT NULL,
            event_name text NOT NULL,
            level text NOT NULL,
            incident_id text,
            payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
            collected_at timestamptz NOT NULL DEFAULT clock_timestamp()
        );
        CREATE INDEX ix_inf_event_service_time ON wn_log.inf_service_event (service, occurred_at DESC);
        CREATE INDEX ix_inf_event_incident_time ON wn_log.inf_service_event (incident_id, occurred_at)
            WHERE incident_id IS NOT NULL;
        COMMENT ON COLUMN wn_log.inf_service_event.incident_id IS '인프라 표시 번호. 원본 수신 시점에는 사건이 없을 수 있음';
        COMMENT ON COLUMN wn_log.inf_service_event.collected_at IS '와치냥 적재 시각. event_received_at은 통합 API 수신 시각';
    """)
    # Range partitioning preserves the upstream composite identity. No local retention job.
    op.execute("""
        CREATE TABLE wn_log.inf_telemetry (
            telemetry_id bigserial NOT NULL,
            type text NOT NULL CHECK (type IN ('log', 'span', 'metric')),
            time timestamptz NOT NULL,
            received_at timestamptz NOT NULL DEFAULT now(),
            data jsonb NOT NULL CHECK (jsonb_typeof(data) = 'object'),
            collected_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            PRIMARY KEY (telemetry_id, received_at)
        ) PARTITION BY RANGE (received_at);
        CREATE TABLE wn_log.inf_telemetry_default PARTITION OF wn_log.inf_telemetry DEFAULT;
        CREATE INDEX ix_inf_telemetry_service_time ON wn_log.inf_telemetry
            ((data->>'service'), (data->>'instance'), type, time DESC);
        CREATE INDEX ix_inf_telemetry_trace ON wn_log.inf_telemetry ((data->>'trace_id'))
            WHERE data->>'trace_id' IS NOT NULL;
        COMMENT ON TABLE wn_log.inf_telemetry IS '원본 telemetry_id와 received_at을 함께 유지하는 관측 기록';
        COMMENT ON COLUMN wn_log.inf_telemetry.collected_at IS '와치냥 적재 시각. received_at은 통합 API 수신 시각';
    """)
    op.execute("""
        CREATE TABLE wn_log.incident (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            domain text NOT NULL CHECK (domain IN ('security','infrastructure')),
            source_incident_id text NOT NULL,
            display_id text,
            title text NOT NULL,
            service text NOT NULL,
            environment text NOT NULL,
            severity text,
            status text NOT NULL CHECK (status IN ('investigating','mitigating','resolved','closed','unknown')),
            occurred_at timestamptz,
            detected_at timestamptz NOT NULL,
            resolved_at timestamptz,
            impact_summary text,
            updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (domain, source_incident_id),
            UNIQUE (domain, display_id),
            CHECK (resolved_at IS NULL OR resolved_at >= detected_at)
        );
        CREATE INDEX ix_incident_status_time ON wn_log.incident (status, detected_at DESC);
        COMMENT ON COLUMN wn_log.incident.id IS '와치냥 내부 사건 키. 외부 번호와 기존 보고서 번호는 그대로 보존';
        COMMENT ON COLUMN wn_log.incident.source_incident_id IS '원본 시스템 내부 사건 키';
        COMMENT ON COLUMN wn_log.incident.display_id IS '원본 시스템의 표시용 사건 번호';
    """)
    # Keep real FKs to all three sources, including both halves of telemetry's PK.
    op.execute("""
        CREATE TABLE wn_log.incident_evidence (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            incident_id uuid NOT NULL REFERENCES wn_log.incident(id),
            link_type text NOT NULL CHECK (link_type IN ('detection','evidence','action','recovery','context')),
            sec_event_id uuid REFERENCES wn_log.sec_event_log(event_id),
            inf_event_id uuid REFERENCES wn_log.inf_service_event(event_id),
            telemetry_id bigint,
            telemetry_received_at timestamptz,
            FOREIGN KEY (telemetry_id, telemetry_received_at)
                REFERENCES wn_log.inf_telemetry(telemetry_id, received_at) MATCH FULL,
            CHECK (num_nonnulls(sec_event_id, inf_event_id, telemetry_id) = 1),
            UNIQUE (incident_id, sec_event_id),
            UNIQUE (incident_id, inf_event_id),
            UNIQUE (incident_id, telemetry_id, telemetry_received_at)
        );
        CREATE INDEX ix_incident_evidence_sec ON wn_log.incident_evidence (sec_event_id) WHERE sec_event_id IS NOT NULL;
        CREATE INDEX ix_incident_evidence_inf ON wn_log.incident_evidence (inf_event_id) WHERE inf_event_id IS NOT NULL;
        CREATE INDEX ix_incident_evidence_telemetry ON wn_log.incident_evidence (telemetry_id, telemetry_received_at)
            WHERE telemetry_id IS NOT NULL;
        COMMENT ON TABLE wn_log.incident_evidence IS '사건과 원본 로그의 연결. 보고서 판별 인용은 public.wn_report_evidence에 유지';
    """)
    op.execute("""
        CREATE TABLE wn_log.incident_history (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            incident_id uuid NOT NULL REFERENCES wn_log.incident(id),
            source_history_id text NOT NULL,
            occurred_at timestamptz NOT NULL,
            entry_type text NOT NULL,
            actor_ref text,
            summary_text text NOT NULL,
            detail_body jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(detail_body) = 'object'),
            collected_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            UNIQUE (incident_id, source_history_id)
        );
        CREATE INDEX ix_incident_history_time ON wn_log.incident_history (incident_id, occurred_at);
    """)
    op.execute("""
        CREATE TABLE wn_log.daily_lookup_run (
            report_date date PRIMARY KEY,
            status text NOT NULL CHECK (status IN ('running','complete','check','failed')),
            started_at timestamptz NOT NULL,
            finished_at timestamptz,
            CHECK ((status='running') = (finished_at IS NULL)),
            CHECK (finished_at IS NULL OR finished_at >= started_at)
        );
        CREATE TABLE wn_log.daily_collection (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            report_date date NOT NULL REFERENCES wn_log.daily_lookup_run(report_date),
            category text NOT NULL CHECK (category IN ('security','security_incident','infrastructure','application','audit')),
            service text NOT NULL,
            period_start timestamptz NOT NULL,
            period_end timestamptz NOT NULL,
            status text NOT NULL CHECK (status IN ('complete','partial','missing','not_operating','unknown','failed')),
            record_count bigint CHECK (record_count >= 0),
            last_received_at timestamptz,
            collected_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            provider text NOT NULL,
            note text,
            CHECK (period_end > period_start),
            UNIQUE (report_date, category, service)
        );
        CREATE TABLE wn_log.daily_metric (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            collection_id uuid NOT NULL REFERENCES wn_log.daily_collection(id),
            metric_name text NOT NULL,
            value numeric,
            unit text NOT NULL,
            status text NOT NULL CHECK (status IN ('available','unavailable')),
            numerator numeric,
            denominator numeric,
            method text,
            generated_at timestamptz NOT NULL DEFAULT now(),
            CHECK ((status='available') = (value IS NOT NULL)),
            CHECK (denominator IS NULL OR denominator > 0),
            UNIQUE (collection_id, metric_name)
        );
    """)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    tables = ", ".join(f"wn_log.{table}" for table in _TABLES)
    op.execute(f"LOCK TABLE {tables} IN ACCESS EXCLUSIVE MODE")
    for table in _TABLES:
        op.execute(f"""
            DO $$ BEGIN
                IF EXISTS (SELECT FROM wn_log.{table}) THEN
                    RAISE EXCEPTION 'Refusing to drop non-empty wn_log.{table}';
                END IF;
            END $$;
        """)
    op.execute(f"DROP TABLE {tables}")
    op.execute("DROP SCHEMA wn_log")

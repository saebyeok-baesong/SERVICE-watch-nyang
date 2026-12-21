-- 로컬 합성 데이터 전용: 운영 수집기·보안 원본/감사 체인을 대체하지 않는다.
CREATE SCHEMA wn_log_demo;

CREATE TABLE wn_log_demo.schema_version (
    version integer PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO wn_log_demo.schema_version(version) VALUES (1);

CREATE TABLE wn_log_demo.incident (
    incident_id text PRIMARY KEY,
    domain text NOT NULL CHECK (domain IN ('security','infrastructure')),
    title text NOT NULL,
    service text NOT NULL,
    environment text NOT NULL,
    severity text,
    status text NOT NULL CHECK (status IN ('investigating','mitigating','resolved','closed','unknown')),
    occurred_at timestamptz,
    detected_at timestamptz NOT NULL,
    resolved_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now(),
    impact_summary text,
    CHECK (resolved_at IS NULL OR resolved_at >= detected_at)
);

CREATE TABLE wn_log_demo.event (
    event_id uuid PRIMARY KEY,
    timestamp timestamptz NOT NULL,
    observed_at timestamptz NOT NULL,
    schema_version text NOT NULL,
    service text NOT NULL,
    environment text NOT NULL,
    source text NOT NULL,
    category text NOT NULL CHECK (category IN ('security','infrastructure','application','audit')),
    event_name text NOT NULL,
    level text NOT NULL CHECK (level IN ('DEBUG','INFO','WARN','ERROR','FATAL')),
    outcome text NOT NULL CHECK (outcome IN ('success','failure','unknown')),
    outcome_subject text,
    request_id text,
    trace_id text,
    actor_ref text,
    ip_ref text,
    resource_ref text,
    rule_id text,
    reason_code text,
    summary text,
    attributes jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(attributes) = 'object')
);
CREATE INDEX ix_wn_demo_event_time ON wn_log_demo.event (timestamp DESC);
CREATE INDEX ix_wn_demo_event_category_time ON wn_log_demo.event (category, timestamp DESC);
CREATE INDEX ix_wn_demo_event_request ON wn_log_demo.event (request_id) WHERE request_id IS NOT NULL;

CREATE TABLE wn_log_demo.incident_event (
    incident_id text NOT NULL REFERENCES wn_log_demo.incident(incident_id),
    event_id uuid NOT NULL REFERENCES wn_log_demo.event(event_id),
    link_type text NOT NULL CHECK (link_type IN ('detection','evidence','action','recovery','context')),
    PRIMARY KEY (incident_id, event_id)
);
CREATE INDEX ix_wn_demo_incident_event_event ON wn_log_demo.incident_event(event_id);

CREATE TABLE wn_log_demo.incident_note (
    id uuid PRIMARY KEY,
    incident_id text NOT NULL REFERENCES wn_log_demo.incident(incident_id),
    recorded_at timestamptz NOT NULL,
    note_type text NOT NULL CHECK (note_type IN ('analysis','impact','action','status','correction')),
    author_type text NOT NULL CHECK (author_type IN ('system','ai','human','unknown')),
    certainty text NOT NULL CHECK (certainty IN ('suspected','confirmed','unknown','not_applicable')),
    body text NOT NULL,
    event_id uuid REFERENCES wn_log_demo.event(event_id),
    supersedes_id uuid REFERENCES wn_log_demo.incident_note(id),
    CHECK (supersedes_id IS NULL OR supersedes_id <> id)
);
CREATE INDEX ix_wn_demo_note_incident_time ON wn_log_demo.incident_note(incident_id, recorded_at);

CREATE TABLE wn_log_demo.daily_collection (
    id uuid PRIMARY KEY,
    report_date date NOT NULL,
    category text NOT NULL CHECK (category IN ('security','infrastructure','application','audit')),
    service text NOT NULL,
    period_start timestamptz NOT NULL,
    period_end timestamptz NOT NULL,
    status text NOT NULL CHECK (status IN ('complete','partial','missing','not_operating','unknown')),
    last_received_at timestamptz,
    collected_at timestamptz NOT NULL,
    provider text NOT NULL,
    note text,
    CHECK (period_end > period_start),
    UNIQUE(report_date, category, service)
);

CREATE TABLE wn_log_demo.daily_metric (
    id uuid PRIMARY KEY,
    collection_id uuid NOT NULL REFERENCES wn_log_demo.daily_collection(id),
    metric_name text NOT NULL,
    value numeric,
    unit text NOT NULL,
    status text NOT NULL CHECK (status IN ('available','unavailable')),
    numerator numeric,
    denominator numeric,
    method text,
    generated_at timestamptz NOT NULL,
    CHECK ((status = 'available' AND value IS NOT NULL) OR (status = 'unavailable' AND value IS NULL)),
    CHECK (denominator IS NULL OR denominator > 0),
    UNIQUE(collection_id, metric_name)
);

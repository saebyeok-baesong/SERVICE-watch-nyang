CREATE TABLE IF NOT EXISTS wn_log_demo.daily_lookup_run (
    report_date date PRIMARY KEY,
    status text NOT NULL CHECK (status IN ('running', 'complete', 'check', 'failed')),
    started_at timestamptz NOT NULL,
    finished_at timestamptz,
    CHECK ((status = 'running') = (finished_at IS NULL)),
    CHECK (finished_at IS NULL OR finished_at >= started_at)
);

INSERT INTO wn_log_demo.schema_version(version) VALUES (2) ON CONFLICT DO NOTHING;

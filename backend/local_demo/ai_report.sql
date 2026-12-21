CREATE SCHEMA IF NOT EXISTS wn_report_demo;

CREATE TABLE IF NOT EXISTS wn_report_demo.ai_report_input (
    report_no text PRIMARY KEY,
    kind text NOT NULL CHECK (kind IN ('daily', 'incident')),
    sample_day date NOT NULL,
    incident_id text,
    provider text NOT NULL CHECK (provider IN ('openai', 'apple')),
    model text NOT NULL,
    system_prompt text NOT NULL,
    request_text text NOT NULL,
    sources jsonb NOT NULL CHECK (jsonb_typeof(sources) = 'array'),
    captured_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK ((kind = 'incident') = (incident_id IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS wn_report_demo.ai_report_attempt (
    report_no text NOT NULL REFERENCES wn_report_demo.ai_report_input(report_no),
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

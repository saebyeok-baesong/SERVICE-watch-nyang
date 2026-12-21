CREATE SCHEMA IF NOT EXISTS wn_report_demo;

CREATE TABLE IF NOT EXISTS wn_report_demo.analysis_input (
    revision_id uuid NOT NULL REFERENCES public.wn_report_revision(id),
    input_no integer NOT NULL CHECK (input_no > 0),
    logs jsonb NOT NULL CHECK (jsonb_typeof(logs) = 'array'),
    captured_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (revision_id, input_no)
);

CREATE TABLE IF NOT EXISTS wn_report_demo.analysis_attempt (
    id uuid PRIMARY KEY,
    revision_id uuid NOT NULL,
    input_no integer NOT NULL,
    mode text NOT NULL CHECK (mode IN ('original', 'retry', 'latest')),
    result jsonb NOT NULL CHECK (jsonb_typeof(result) = 'object'),
    attempted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (revision_id, input_no)
        REFERENCES wn_report_demo.analysis_input(revision_id, input_no)
);

CREATE INDEX IF NOT EXISTS ix_demo_analysis_attempt_revision
    ON wn_report_demo.analysis_attempt (revision_id, attempted_at DESC);

CREATE TABLE IF NOT EXISTS wn_report_demo.saved_candidate (
    revision_id uuid PRIMARY KEY REFERENCES public.wn_report_revision(id),
    attempt_id uuid NOT NULL UNIQUE REFERENCES wn_report_demo.analysis_attempt(id)
);

CREATE TABLE IF NOT EXISTS wn_report_demo.revision_edit (
    revision_id uuid PRIMARY KEY REFERENCES public.wn_report_revision(id),
    base_revision_id uuid NOT NULL UNIQUE REFERENCES public.wn_report_revision(id)
);

CREATE TABLE IF NOT EXISTS wn_report_demo.approval_resubmission (
    request_id uuid PRIMARY KEY REFERENCES public.wn_approval_request(id),
    previous_request_id uuid NOT NULL UNIQUE REFERENCES public.wn_approval_request(id)
);

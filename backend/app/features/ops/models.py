"""Typed projections only. Do not relay arbitrary upstream fields to a browser or model."""

from datetime import date
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    Field,
    StrictBool,
    StrictInt,
    model_validator,
)

from app.features.watch_reports.sanitization import safe_text

Count = Annotated[StrictInt, Field(ge=0)]
Ratio = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
Text = Annotated[str, Field(max_length=500), AfterValidator(safe_text)]
TraceId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
IncidentId = Annotated[str, Field(pattern=r"^[0-9a-f]{12}$")]
CaseNo = Annotated[str, Field(pattern=r"^(INF|SEC)-\d{8}-\d{3}$")]
Category = Literal["infrastructure", "security", "application", "audit"]


class Bucket(BaseModel):
    start: AwareDatetime
    end: AwareDatetime
    requests: Count | None
    server_errors: Count | None
    error_rate: Ratio | None
    p50_ms: float | None = None
    p95_ms: float | None = None

    @model_validator(mode="after")
    def valid_counts(self) -> Self:
        n, errors, rate = self.requests, self.server_errors, self.error_rate
        if self.start >= self.end or (n is None) != (errors is None):
            raise ValueError("invalid interval or missing counts")
        if n is not None and errors > n:
            raise ValueError("impossible error count")
        if (not n and rate is not None) or (n and (rate is None or abs(rate - errors / n) > 0.00005001)):
            raise ValueError("invalid error rate")
        return self


class Route(BaseModel):
    method: Text
    route: Text | None
    status_code: StrictInt
    requests: Count


class Metrics(BaseModel):
    service: Literal["maemusae-api"]
    start: AwareDatetime
    end: AwareDatetime
    step_sec: Literal[60, 300, 3600, 86400]
    expired: StrictBool
    computed_at: AwareDatetime
    total: Bucket
    series: list[Bucket]
    routes: list[Route]

    @model_validator(mode="after")
    def valid_series(self) -> Self:
        at = self.start
        for item in self.series:
            if item.start != at or (item.end-item.start).total_seconds() > self.step_sec:
                raise ValueError("invalid series")
            at = item.end
        if at != self.end or (self.total.start, self.total.end) != (self.start, self.end):
            raise ValueError("invalid summary range")
        return self

    @property
    def login_failures(self) -> int | None:
        if self.total.requests is None:
            return None
        return sum(r.requests for r in self.routes if (r.method, r.route, r.status_code) == ("POST", "/api/auth/login", 401))

    def display(self):
        return {**self.model_dump(exclude={"routes"}), "login_failures": self.login_failures}


class Page(BaseModel):
    start: AwareDatetime
    end: AwareDatetime
    next_cursor: str | None


class LogLine(BaseModel):
    log_id: str
    time: AwareDatetime
    severity: Text
    logger: Text
    request_id: Text | None
    trace_id: TraceId | None
    # Free-form body, attrs and exception stacks can contain identifying data.


class Logs(Page):
    expired: StrictBool
    logs: list[LogLine]


class Event(BaseModel):
    event_id: UUID
    timestamp: AwareDatetime
    service: Text
    environment: str
    category: Category
    event_name: Text
    level: Text
    outcome: Text | None = None
    request_id: Text | None = None


class EventRow(BaseModel):
    received_at: AwareDatetime
    incident_ids: list[CaseNo]
    event: Event


class Events(Page):
    total: Count
    events: list[EventRow]


class Span(BaseModel):
    span_id: str
    parent_span_id: str | None
    service: Text
    kind: Text
    start: AwareDatetime
    duration_ms: float
    status: Text


class Trace(BaseModel):
    trace_id: TraceId
    spans: list[Span] = Field(min_length=1)


class Incident(BaseModel):
    incident_id: IncidentId
    display_id: CaseNo | None
    status: Text
    alertname: Text | None = None
    app: Text | None = None
    severity: Text | None = None
    alert_started_at: AwareDatetime | None = None
    alert_resolved_at: AwareDatetime | None = None


class Incidents(BaseModel):
    incidents: list[Incident]


class IncidentHttp(BaseModel):
    incident: Bucket
    before: Bucket
    previous_day: Bucket
    series: list[Bucket]


class Impact(BaseModel):
    incident_id: IncidentId
    status: Literal["in_progress", "final"]
    http: IncidentHttp | None


class RequestSpan(BaseModel):
    trace_id: TraceId
    request_id: Text | None
    method: Text | None
    route: Text | None
    start: AwareDatetime
    status_code: int | None
    duration_ms: float


class IncidentTraces(BaseModel):
    incident_id: IncidentId
    expired: StrictBool
    server_spans: Count | None
    error_spans: Count | None
    errors: list[RequestSpan]
    slowest: list[RequestSpan]


class SecuritySummary(BaseModel):
    new_count: Count
    posted_at: AwareDatetime | None


class Daily(Incidents):
    date: date
    security: SecuritySummary | None


class RouteSummary(BaseModel):
    method: Text
    route: Text | None
    requests: Count
    server_errors: Count
    error_rate: Ratio
    p95_ms: float


class DailyTraces(BaseModel):
    date: date
    expired: StrictBool
    server_spans: Count
    error_spans: Count
    routes: list[RouteSummary]

"""Server-only, fixed-path OPS reads. Never send browser credentials upstream."""

import time
from collections import OrderedDict, deque
from datetime import UTC, date, datetime
from functools import lru_cache
from threading import Lock

import httpx
from pydantic import BaseModel, SecretStr, ValidationError

from app.core.config import settings
from app.core.exceptions import AppError
from app.features.ops import models as m

# A full KST day can take longer to aggregate than a live query.
DAILY_READ_TIMEOUT = 20
BASES = {
    "http://ops-api.watchnyang.svc:8000", "http://ops-api:8000",
    "http://ops-api.watchnyang.svc.cluster.local:8000", "https://ops-api.watchnyang.click",
}
ERRORS = {
    401: ("OPS_AUTH", "통합 API 인증 설정을 확인해 주세요.", 502),
    403: ("OPS_FORBIDDEN", "통합 API 접근이 차단됐습니다. 서버의 네트워크 허용 설정을 확인해 주세요.", 502),
    404: ("OPS_NOT_FOUND", "요청한 통합 API 기록이 없습니다.", 404),
    422: ("OPS_INVALID_QUERY", "통합 API 조회 기간이나 조건을 확인해 주세요.", 422),
    429: ("OPS_RATE_LIMIT", "통합 API 조회 한도에 도달했습니다. 잠시 후 다시 시도해 주세요.", 503),
    502: ("OPS_UNAVAILABLE", "통합 API를 지금 조회할 수 없습니다.", 502),
    503: ("OPS_UNAVAILABLE", "통합 API를 지금 조회할 수 없습니다.", 503),
    504: ("OPS_TIMEOUT", "통합 API 응답 대기 시간이 초과됐습니다.", 504),
}


def invalid_response():
    return AppError("OPS_RESPONSE", "통합 API 응답 형식을 확인해 주세요.", status_code=502)


def utc(value: datetime):
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


class OpsClient:
    def __init__(self, base: str, token: SecretStr):
        self.base = base.rstrip("/")
        self.token = token
        self.cache = OrderedDict()
        self.calls = deque()
        self.guard = Lock()
        self.locks = [Lock() for _ in range(16)]

    def _read[T: BaseModel](self, path: str, model: type[T], *, read_timeout: float = 6, **params) -> T:
        token = self.token.get_secret_value().strip()
        if self.base not in BASES or not token or not token.isascii() or any(c.isspace() for c in token):
            raise AppError("OPS_CONFIG", "통합 API 주소와 조회 토큰 설정이 필요합니다.", status_code=503)
        query = {k: v for k, v in params.items() if v is not None}
        key = (path, str(httpx.QueryParams(query)))
        # Serialize identical misses without holding a global lock during network I/O.
        with self.locks[hash(key) % len(self.locks)]:
            now = time.monotonic()
            with self.guard:
                while self.cache and next(iter(self.cache.values()))[0] <= now:
                    self.cache.popitem(last=False)
                if key in self.cache:
                    return self.cache[key][1]
                if self.base.startswith("https://"):
                    while self.calls and now - self.calls[0] >= 300:
                        self.calls.popleft()
                    if len(self.calls) >= 300:
                        raise AppError(*ERRORS[429][:2], status_code=503)
                    self.calls.append(now)
            try:
                response = httpx.get(
                    self.base + "/api/v1/" + path, params=query,
                    timeout=httpx.Timeout(6, read=read_timeout), follow_redirects=False,
                    headers={"Authorization": f"Bearer {token}"}, trust_env=False,
                )
            except httpx.TimeoutException:
                code, message, status = ERRORS[504]
                raise AppError(code, message, status_code=status) from None
            except httpx.HTTPError:
                raise AppError("OPS_NETWORK", "통합 API에 연결할 수 없습니다.", status_code=503) from None
            if response.status_code != 200:
                code, message, status = ERRORS.get(response.status_code, ("OPS_ERROR", "통합 API 조회에 실패했습니다.", 502))
                # An upstream 401 must not cause the browser to refresh the user's session.
                raise AppError(code, message, status_code=status)
            try:
                result = model.model_validate_json(response.content)
            except ValidationError:
                raise invalid_response() from None
            with self.guard:
                self.cache[key] = (time.monotonic() + 60, result)
                if len(self.cache) > 64:
                    self.cache.popitem(last=False)
            return result

    def metrics(self, start: datetime, end: datetime, step: int):
        data = self._read("metrics/summary", m.Metrics, service="maemusae-api", start=utc(start), end=utc(end),
                          step=step, read_timeout=DAILY_READ_TIMEOUT if step == 3600 else 6)
        if (data.start, data.end, data.step_sec) != (start, end, step):
            raise invalid_response()
        return data

    def logs(self, start, end, cursor=None, severity=None):
        return self._read("logs", m.Logs, start=utc(start), end=utc(end), cursor=cursor, severity=severity)

    def events(self, start, end, *, category=None, event_name=None, cursor=None, service=None, limit=50):
        return self._read("events", m.Events, start=utc(start), end=utc(end), category=category,
                          event_name=event_name, cursor=cursor, service=service, limit=limit)

    def trace(self, trace_id: str):
        trace = self._read(f"traces/{trace_id}", m.Trace)
        if trace.trace_id != trace_id:
            raise invalid_response()
        return trace

    def incidents(self, day: date):
        return self._read("incidents", m.Incidents, day=day.isoformat(), limit=200)

    def incident(self, identifier: str):
        path = f"incidents/{identifier}"
        info = self._read(path, m.Incident)
        if info.incident_id != identifier or (info.display_id and not info.display_id.startswith("INF-")):
            raise invalid_response()
        impact = self._read(path + "/metrics", m.Impact)
        spans = self._read(path + "/traces", m.IncidentTraces, limit=10)
        if impact.incident_id != identifier or spans.incident_id != identifier:
            raise invalid_response()
        return {"incident": info, "metrics": impact, "traces": spans}

    def daily_summary(self, day: date):
        report = self._read(f"reports/daily/{day.isoformat()}", m.Daily, read_timeout=DAILY_READ_TIMEOUT)
        if report.date != day:
            raise invalid_response()
        return report

    def daily(self, day: date):
        report = self.daily_summary(day)
        traces = self._read(f"reports/daily/{day.isoformat()}/traces", m.DailyTraces,
                            service="maemusae-api", read_timeout=DAILY_READ_TIMEOUT)
        if traces.date != day:
            raise invalid_response()
        return report, traces


@lru_cache(maxsize=1)
def _client(base: str, token: SecretStr):
    return OpsClient(base, token)


def get_client() -> OpsClient:
    return _client(settings.ops_api_base_url, settings.ops_api_fullstack_token)

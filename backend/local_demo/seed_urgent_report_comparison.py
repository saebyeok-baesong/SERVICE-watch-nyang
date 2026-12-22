"""Add two synthetic urgent reports for comparing the incident reference and report views."""

import argparse
import json
from dataclasses import dataclass, replace
from datetime import date, datetime, time
from textwrap import dedent

from sqlalchemy import create_engine, text

from app.features.watch_demo.home import (
    KST,
    local_service_db_url,
)
from local_demo.manage import demo_id
from local_demo.seed_report_document_preview import seed_documents

PRACTICE_EVIDENCE_REPORT_NO = "RPT-I-INC-20261216-956"
RESUBMISSION_REPORT_NO = "RPT-I-INC-20261216-957"
DAY = date(2026, 12, 16)
SERVICE = "watchnyang-urgent-comparison"


@dataclass(frozen=True)
class Event:
    at: str
    name: str
    level: str
    outcome: str
    link: str
    summary: str
    attributes: dict | None = None

    @property
    def timestamp(self) -> datetime:
        return datetime.combine(DAY, time.fromisoformat(self.at), tzinfo=KST)


@dataclass(frozen=True)
class Sample:
    incident: str
    domain: str
    target: str
    title: str
    severity: str
    impact: str
    body: str
    events: tuple[Event, ...]

    @property
    def report_no(self) -> str:
        return f"RPT-I-{self.incident}"


SAMPLES = (
    Sample(
        incident="SEC-20261216-951",
        domain="security",
        target="로그인 인증",
        title="로그인 실패 반복 탐지와 접근 제한",
        severity="P2",
        impact="가상 사용자 A의 후속 요청 3건이 제한됐고, 점검 구간에서 비인가 로그인 성공은 확인되지 않음",
        body=dedent("""\
            ## 사건 개요
            보안 시스템이 14:05에 가상 사용자 A로 향한 반복 로그인 실패를 탐지했습니다.
            앞선 5분간 실패 12건이 관측됐습니다. [근거-1] [근거-2] [근거-3]

            ## 발생 경위와 분석
            탐지 뒤 14:06에 담당자에게 공유할 1차 경보 요약이 기록됐습니다.
            반복 실패가 짧은 구간에 집중돼 원인과 요청의 정상 여부를 확인할 필요가 있습니다. [근거-2] [근거-3] [근거-4]

            ## 영향 범위
            대상 서비스는 후속 인증 요청 3건을 제한했습니다.
            가상 점검 구간에서 비인가 로그인 성공, 권한 변경, 외부 반출 징후는 확인되지 않았습니다. [근거-5] [근거-6]

            ## 조치와 복구 확인
            요청 제한은 대상 서비스에서 이루어졌습니다.
            14:24에 담당자가 추가 반복 실패가 없고 정상 인증이 가능함을 확인했습니다. [근거-5] [근거-7]

            ## 확인 필요
            담당자가 사용자 A의 정상 이용 여부를 확인하고, 같은 패턴이 다시 관측되는지 점검합니다. [근거-3] [근거-6] [근거-7]
        """),
        events=(
            Event("14:05:10", "security.login_failures_aggregated", "WARN", "failure", "evidence",
                  "가상 사용자 A 관련 5분 구간 로그인 실패 12건 집계", {"window_minutes": 5, "failure_count": 12}),
            Event("14:05:10", "security.repeated_login_failures", "WARN", "success", "detection",
                  "보안 시스템이 반복 로그인 실패 패턴 탐지"),
            Event("14:06:00", "incident.alert_summary_recorded", "INFO", "success", "context",
                  "담당자 공유용 1차 경보 요약을 기록"),
            Event("14:06:35", "auth.requests_restricted", "WARN", "success", "action",
                  "대상 서비스가 가상 사용자 A 관련 후속 인증 요청 3건을 제한", {"restricted_count": 3}),
            Event("14:16:00", "security.audit_reviewed", "INFO", "success", "evidence",
                  "점검 구간에서 비인가 로그인 성공·권한 변경·외부 반출 징후 미확인"),
            Event("14:24:00", "security.recovery_confirmed", "INFO", "success", "recovery",
                  "추가 반복 실패 없음과 정상 인증 가능 확인"),
        ),
    ),
    Sample(
        incident="INC-20261216-952",
        domain="infrastructure",
        target="결제 내역 조회 API",
        title="신규 배포 직후 결제 내역 조회 오류 증가",
        severity="P2",
        impact="신규 버전의 결제 내역 조회 요청 200건 중 24건 오류, 영향받은 고유 사용자 수는 미확인",
        body=dedent("""\
            ## 사건 개요
            15:00에 결제 내역 조회 API의 신규 버전 demo-v2가 배포됐습니다.
            인프라 시스템이 배포 후 15:05에 5xx 오류율 상승을 탐지했습니다. [근거-1] [근거-2] [근거-4]

            ## 발생 경위와 분석
            15:04에 같은 시간대·같은 API의 버전별 집계를 비교했습니다.
            이전 버전 demo-v1은 200건 중 1건(0.50%), 신규 버전 demo-v2는 200건 중 24건(12.00%)이 5xx였습니다.
            오류가 신규 버전에 집중됐으나, 직접 원인은 추가 확인이 필요합니다. [근거-2] [근거-3] [근거-4]

            ## 영향 범위
            신규 버전에서 관측한 결제 내역 조회 요청 24건이 오류로 끝났습니다.
            여러 요청의 사용자가 같은지 확인되지 않아 영향받은 고유 사용자 수는 집계하지 않았습니다. [근거-3] [근거-5]

            ## 조치와 복구 확인
            인프라 담당자가 15:09에 직전 버전 demo-v1으로 되돌렸습니다.
            15:14에 같은 API의 복구 확인 구간에서 요청 200건 중 5xx 0건(0.00%)을 기록했습니다. [근거-6] [근거-7]

            ## 확인 필요
            배포 변경 항목과 오류 로그를 대조해 원인을 규명하고, 재배포 전 같은 오류에 대한 검증을 추가합니다. [근거-2] [근거-3] [근거-7]
        """),
        events=(
            Event("15:00:00", "deploy.completed", "INFO", "success", "context",
                  "결제 내역 조회 API 신규 버전 demo-v2 배포", {"service_version": "demo-v2"}),
            Event("15:04:00", "infra.api_error_rate_observed", "ERROR", "failure", "evidence",
                  "동일 시간·API 비교: demo-v1 1/200(0.50%), demo-v2 24/200(12.00%)가 5xx",
                  {"previous": {"requests": 200, "errors_5xx": 1}, "current": {"requests": 200, "errors_5xx": 24}}),
            Event("15:05:00", "infra.alert_firing", "ERROR", "failure", "detection",
                  "인프라 시스템이 결제 내역 조회 API 오류율 상승 탐지"),
            Event("15:05:00", "infra.user_impact_observed", "WARN", "unknown", "evidence",
                  "실패한 요청 수는 집계됐으나 고유 사용자 범위는 미확인"),
            Event("15:09:00", "deploy.rollback_completed", "INFO", "success", "action",
                  "인프라 담당자가 직전 버전 demo-v1으로 롤백"),
            Event("15:14:00", "infra.recovery_confirmed", "INFO", "success", "recovery",
                  "복구 확인 구간에서 전체 요청 200건 대비 5xx 0건", {"requests": 200, "errors_5xx": 0}),
        ),
    ),
)

COMPARISON_REPORT_IDS = {
    sample.report_no: demo_id(f"urgent-comparison:report:{sample.report_no}") for sample in SAMPLES
}
AI_SAMPLES = {
    sample.report_no: sample for sample in (
        replace(SAMPLES[0], incident="SEC-20261216-955"),
        replace(SAMPLES[1], incident="INC-20261216-954"),
        replace(SAMPLES[1], incident="INC-20261216-956", title="결제 내역 조회 오류 · 본문 편집 실습"),
    )
}


# A separate system fixture, never submitted to the model or registered as an AI attempt.
RESUBMISSION_SAMPLE = replace(
    SAMPLES[1], incident=RESUBMISSION_REPORT_NO.removeprefix("RPT-I-"), title="결제 내역 조회 오류 · 반려와 재상신",
)
REVIEW_SAMPLES = {**AI_SAMPLES, RESUBMISSION_REPORT_NO: RESUBMISSION_SAMPLE}


def review_report_id(number):
    prefix = "resubmission" if number == RESUBMISSION_REPORT_NO else "ai-report"
    return demo_id(f"{prefix}:{number}")


def sample_event_id(sample, event):
    return demo_id(f"urgent-comparison:{sample.incident}:{event.name}")


def seed_sample_event(source, sample, event, *, late=False):
    event_id = sample_event_id(sample, event)
    source.execute(text("""
        INSERT INTO wn_log_demo.event
            (event_id, timestamp, observed_at, schema_version, service, environment,
             source, category, event_name, level, outcome, summary, attributes)
        VALUES (:id, :at, CASE WHEN :late THEN clock_timestamp() ELSE :at END, '1.0', :service, 'demo', :service,
                :category, :name, :level, :outcome, :summary, CAST(:attributes AS jsonb))
        ON CONFLICT (event_id) DO NOTHING
    """), {
        "id": event_id, "at": event.timestamp, "late": late, "service": SERVICE, "category": sample.domain,
        "name": event.name, "level": event.level, "outcome": event.outcome,
        "summary": event.summary, "attributes": json.dumps(event.attributes or {}, ensure_ascii=False),
    })
    source.execute(text("""
        INSERT INTO wn_log_demo.incident_event (incident_id, event_id, link_type)
        VALUES (:incident, :event, :link)
        ON CONFLICT (incident_id, event_id) DO NOTHING
    """), {"incident": sample.incident, "event": event_id, "link": event.link})
    return event_id


def seed_practice_evidence_events(source, report_no=PRACTICE_EVIDENCE_REPORT_NO):
    sample = REVIEW_SAMPLES[report_no]
    owner = source.scalar(text("""
        SELECT service FROM wn_log_demo.incident WHERE incident_id=:id AND environment='demo'
    """), {"id": sample.incident})
    if owner != SERVICE:
        raise RuntimeError("편집 실습용 가상 사건을 먼저 준비해 주세요.")
    events = (
        Event("15:12:15", "infra.checkout_followup_probe", "INFO", "success", "evidence",
              "롤백 후 결제 내역 조회 확인 요청이 정상 응답했습니다.", {"http_status": 200, "service_version": "demo-v1"}),
        Event("15:18:40", "infra.checkout_followup_metric", "INFO", "success", "evidence",
              "추가 복구 관찰 구간의 결제 내역 조회 50건에서 서버 오류가 없었습니다.", {"requests": 50, "errors_5xx": 0}),
    )
    return [seed_sample_event(source, sample, event, late=True) for event in events]


def seed_sample_events(source, sample):
    detected = next(event for event in sample.events if event.link == "detection").timestamp
    recovered = sample.events[-1].timestamp
    source.execute(text("""
        INSERT INTO wn_log_demo.incident
            (incident_id, domain, title, service, environment, severity, status,
             occurred_at, detected_at, resolved_at, updated_at, impact_summary)
        VALUES (:incident, :domain, :title, :service, 'demo', :severity, 'resolved',
                :occurred, :detected, :recovered, :recovered, :impact)
        ON CONFLICT (incident_id) DO NOTHING
    """), {
        "incident": sample.incident, "domain": sample.domain, "title": sample.title,
        "service": SERVICE, "severity": sample.severity, "occurred": sample.events[0].timestamp,
        "detected": detected, "recovered": recovered, "impact": sample.impact,
    })
    owner = source.scalar(text("SELECT service FROM wn_log_demo.incident WHERE incident_id=:id"), {"id": sample.incident})
    if owner != SERVICE:
        raise RuntimeError(f"{sample.incident} 번호를 사용하는 기존 사건이 있습니다.")

    references = [("incident", sample.incident, sample.impact)]
    timeline = []
    for n, event in enumerate(sample.events, start=2):
        event_id = seed_sample_event(source, sample, event)
        references.append(("event", event_id, event.summary))
        timeline.append(f"{event.at} · {event.summary} [근거-{n}]")
    return {
        "number": sample.report_no, "kind": "incident", "day": None, "incident": sample.incident,
        "stage": "final", "title": f"[비교 샘플] {sample.title}", "generated": recovered,
        "source_type": "system", "body": sample.body.strip(),
        "appendix": "## 주요 기록 (KST)\n" + "\n".join(timeline),
        "refs": references,
    }


def seed_resubmission(reports, source):
    sample = RESUBMISSION_SAMPLE
    document = seed_sample_events(source, sample)
    document["title"] = sample.title
    document["body"] = sample.body.strip().replace("## 사건 개요", "## 탐지").replace("## 발생 경위와 분석", "## 분석 판단")
    added = seed_documents(reports, [document], report_ids={sample.report_no: review_report_id(sample.report_no)})
    seed_practice_evidence_events(source, sample.report_no)
    return added


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--resubmission", action="store_true", help="Add only the independent resubmission practice draft")
    mode.add_argument("--ai-inputs", action="store_true", help="Seed only the source incidents and events for AI generation")
    mode.add_argument("--practice-evidence", action="store_true", help="Seed late evidence logs for the report editing exercise")
    args = parser.parse_args()
    url = local_service_db_url()
    source_engine = create_engine(url.set(database="watchnyang_source_local"), connect_args={"connect_timeout": 3})
    if args.practice_evidence:
        try:
            with source_engine.begin() as source:
                events = seed_practice_evidence_events(source)
            print(f"{PRACTICE_EVIDENCE_REPORT_NO} 실습용 지연 로그 {len(events)}건을 확인했습니다.")
        finally:
            source_engine.dispose()
        return
    if args.ai_inputs:
        try:
            with source_engine.begin() as source:
                for sample in AI_SAMPLES.values():
                    seed_sample_events(source, sample)
            print("긴급 최종보 가상 분석 입력 준비. " + ", ".join(AI_SAMPLES))
        finally:
            source_engine.dispose()
        return
    reports_engine = create_engine(url, connect_args={"connect_timeout": 3})
    try:
        # Source evidence commits first. If reports fail after that, the seed is safe to rerun.
        with reports_engine.begin() as reports, source_engine.begin() as source:
            if reports.scalar(text("SELECT current_database()")) != "watchnyang_service":
                raise RuntimeError("Unexpected report database.")
            if source.scalar(text("SELECT current_database()")) != "watchnyang_source_local":
                raise RuntimeError("Unexpected source database.")
            if args.resubmission:
                added = seed_resubmission(reports, source)
                print(f"{RESUBMISSION_REPORT_NO} 재상신 실습용 초안 {added}건 추가")
                return
            documents = [seed_sample_events(source, sample) for sample in SAMPLES]
            added = seed_documents(reports, documents, report_ids=COMPARISON_REPORT_IDS)
        print(f"비교용 긴급 최종보 {added}건 추가. " + ", ".join(COMPARISON_REPORT_IDS))
    finally:
        reports_engine.dispose()
        source_engine.dispose()


if __name__ == "__main__":
    main()

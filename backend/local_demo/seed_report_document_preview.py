"""Store synthetic AI-style documents and evidence in the existing local report schema."""

from datetime import date, datetime

from sqlalchemy import create_engine, text

from app.features.watch_demo.home import KST, local_service_db_url
from local_demo.manage import demo_id

DAY = date(2026, 12, 16)
DAILY_NO = "RPT-D-20261216"
INCIDENT_NO = "INC-20261216-902"
URGENT_NO = f"RPT-I-{INCIDENT_NO}"
PREVIEW_REPORT_IDS = {
    number: demo_id(f"report-document-preview:{number}") for number in (DAILY_NO, URGENT_NO)
}
PREVIEW_EVENTS = (
    ("detected", 21, "infra.alert_firing", "ERROR", "failure", "문서 분석 API 응답 오류 탐지", "detection"),
    ("rollback", 26, "infra.rollback_completed", "INFO", "success", "직전 정상 버전으로 롤백 완료", "action"),
    ("recovered", 32, "infra.recovery_confirmed", "INFO", "success", "복구 확인 구간에서 API 정상 응답", "recovery"),
)


def seed_evidence(db):
    metrics = {
        row["metric_name"]: row
        for row in db.execute(text("""
            SELECT m.id, m.metric_name, m.value, m.numerator, m.denominator
            FROM wn_log_demo.daily_metric m
            JOIN wn_log_demo.daily_collection c ON c.id = m.collection_id
            WHERE c.report_date = :day AND c.provider = 'synthetic' AND c.category = 'application'
              AND c.service = 'maemusae-api' AND m.status = 'available'
              AND m.metric_name IN ('request_count', 'http_5xx_rate', 'login_failure_count')
        """), {"day": DAY}).mappings()
    }
    if set(metrics) != {"request_count", "http_5xx_rate", "login_failure_count"}:
        raise RuntimeError("12월 16일 로컬 가상 운영 집계가 필요합니다.")

    detection = datetime(2026, 12, 16, 10, 21, tzinfo=KST)
    recovery = detection.replace(minute=32)
    inserted = db.scalar(text("""
        INSERT INTO wn_log_demo.incident
            (incident_id, domain, title, service, environment, severity, status,
             occurred_at, detected_at, resolved_at, updated_at, impact_summary)
        VALUES (:incident, 'infrastructure', '문서 분석 API 응답 오류', 'maemusae-api',
             'demo', 'P3', 'resolved', :detection, :detection, :recovery, :recovery,
             '문서 분석 API 일부 요청에서 오류가 탐지됐으며 영향 사용자 수는 확인되지 않음')
        ON CONFLICT (incident_id) DO NOTHING RETURNING incident_id
    """), {"incident": INCIDENT_NO, "detection": detection, "recovery": recovery})
    if inserted is None and not db.scalar(text("""
        SELECT EXISTS (
            SELECT 1 FROM wn_log_demo.incident WHERE incident_id = :incident
              AND environment = 'demo' AND domain = 'infrastructure' AND title = '문서 분석 API 응답 오류'
              AND detected_at = :detection AND resolved_at = :recovery
        )
    """), {"incident": INCIDENT_NO, "detection": detection, "recovery": recovery}):
        raise RuntimeError(f"{INCIDENT_NO} 번호를 사용하는 기존 사건이 있습니다.")
    for key, minute, name, level, outcome, summary, link_type in PREVIEW_EVENTS:
        event_id = demo_id(f"report-document-preview:event:{key}")
        db.execute(text("""
            INSERT INTO wn_log_demo.event
                (event_id, timestamp, observed_at, schema_version, service, environment,
                 source, category, event_name, level, outcome, summary)
            VALUES (:id, :at, :at, '1.0', 'maemusae-api', 'demo', 'report-preview',
                    'infrastructure', :name, :level, :outcome, :summary)
            ON CONFLICT (event_id) DO NOTHING
        """), {
            "id": event_id, "at": detection.replace(minute=minute), "name": name,
            "level": level, "outcome": outcome, "summary": summary,
        })
        db.execute(text("""
            INSERT INTO wn_log_demo.incident_event (incident_id, event_id, link_type)
            VALUES (:incident, :event, :link_type)
            ON CONFLICT (incident_id, event_id) DO NOTHING
        """), {"incident": INCIDENT_NO, "event": event_id, "link_type": link_type})
    return metrics


def sample_documents(metrics):
    requests = int(metrics["request_count"]["value"])
    rate = metrics["http_5xx_rate"]
    errors, total = int(rate["numerator"]), int(rate["denominator"])
    failures = int(metrics["login_failure_count"]["value"])
    metric_refs = [
        ("metric_aggregate", metrics["request_count"]["id"], f"전체 요청 {requests}건"),
        ("metric_aggregate", rate["id"], f"5xx 오류 {errors}건 / {total}건 · {rate['value']:.2f}%"),
        ("metric_aggregate", metrics["login_failure_count"]["id"], f"로그인 실패 {failures}건"),
    ]
    incident = ("incident", INCIDENT_NO, "P3 · 문서 분석 API 응답 오류, 10:32 복구 확인")
    timeline_refs = [
        ("event", demo_id(f"report-document-preview:event:{key}"), f"10:{minute:02d} {summary}")
        for key, minute, _, _, _, summary, _ in PREVIEW_EVENTS
    ]
    return (
        {
            "number": DAILY_NO, "kind": "daily", "day": DAY, "incident": None, "stage": None,
            "title": f"[샘플] {DAY} 일일 종합 보고서",
            "generated": datetime(2026, 12, 17, 8, 41, tzinfo=KST),
            "body": (
                "## 요약\n"
                f"전체 요청 {requests}건 중 서버 오류는 {errors}건({rate['value']:.2f}%)이었습니다. [근거-1] [근거-2]\n"
                "문서 분석 API 응답 장애는 당일 복구됐습니다. [근거-4]\n\n"
                "## 핵심 이슈\n"
                f"인프라에서는 문서 분석 API 응답 오류가 탐지됐습니다. 로그인 실패는 {failures}건이 관측됐습니다. [근거-5] [근거-3]\n\n"
                "## 조치 결과\n"
                "담당자가 직전 정상 버전으로 롤백했고, 이후 API 정상 응답을 확인했습니다. [근거-6] [근거-7]\n\n"
                "## 사람 판단 필요 사항\n"
                "배포 변경과 오류의 연관성, 실제 영향 사용자 범위를 확인해야 합니다. "
                "로그인 실패 건은 반복 여부와 계정 분포를 확인한 뒤 사건 분류를 결정합니다. [근거-4] [근거-3]"
            ),
            "appendix": (
                "## 조회 범위\n"
                "2026-12-16 00:00~23:59 (KST) · 매무새 API의 로컬 가상 집계 [근거-1] [근거-2] [근거-3]\n\n"
                "## 시간대별 기록 (KST)\n"
                "10:21 문서 분석 API 응답 오류 탐지 [근거-5]\n"
                "10:26 직전 정상 버전으로 롤백 [근거-6]\n"
                "10:32 API 정상 응답과 복구 확인 [근거-7]\n"
                f"관련 장애 번호 {INCIDENT_NO} [근거-4]"
            ),
            "refs": [*metric_refs, incident, *timeline_refs],
        },
        {
            "number": URGENT_NO, "kind": "incident", "day": None, "incident": INCIDENT_NO, "stage": "final",
            "title": "[샘플] 긴급 보고서 · 문서 분석 API 응답 오류",
            "generated": datetime(2026, 12, 16, 10, 41, tzinfo=KST),
            "body": (
                "## 사건 요약\n"
                f"장애 번호 {INCIDENT_NO} · 심각도 P3 · 복구 완료 [근거-1]\n"
                "문서 분석 API에서 10:21에 응답 오류가 탐지됐고, 10:32에 복구를 확인했습니다. [근거-2] [근거-4]\n\n"
                "## 영향 범위\n"
                f"일일 요청 집계에서는 {total}건 중 서버 오류 {errors}건이 확인됩니다. "
                "이 집계만으로 해당 장애의 영향 사용자 수를 확정하기 어렵습니다. [근거-1] [근거-5]\n\n"
                "## 조치와 복구 확인\n"
                "담당자가 10:26에 직전 정상 버전으로 롤백했습니다. 10:32 복구 확인 구간에서 API 응답이 정상으로 돌아왔습니다. [근거-3] [근거-4]\n\n"
                "## 추가 확인 사항\n"
                "배포 변경 사항과 오류 로그를 대조해 원인을 확인하고, "
                "복구 이후 같은 패턴이 다시 발생하는지 점검합니다. [근거-2] [근거-4]"
            ),
            "appendix": (
                "## 장애 타임라인 (KST)\n"
                "10:21 오류 탐지 [근거-2]\n"
                "10:26 롤백 완료 [근거-3]\n"
                "10:32 정상 응답 확인 [근거-4]\n\n"
                "## 관련 집계\n"
                "5xx 비율은 장애 시간대가 아닌 12월 16일 전체 요청을 기준으로 계산했습니다. [근거-5]"
            ),
            "refs": [incident, *timeline_refs, metric_refs[1]],
        },
    )


def seed_documents(db, documents, *, report_ids=PREVIEW_REPORT_IDS):
    added = 0
    for document in documents:
        number = document["number"]
        report_id = report_ids[number]
        revision_id = demo_id(f"report-document-preview:revision:{number}:0")
        source_type = document.get("source_type", "ai")
        params = {
            **document, "id": report_id, "revision": revision_id, "source_type": source_type,
            "ai_provider": document.get("ai_provider", "local-preview") if source_type == "ai" else None,
            "ai_model": document.get("ai_model", "sample-analysis") if source_type == "ai" else None,
        }
        inserted = db.scalar(text("""
            INSERT INTO wn_report (id, report_no, kind, report_date, incident_id, title)
            VALUES (:id, :number, :kind, :day, :incident, :title)
            ON CONFLICT (report_no) DO NOTHING RETURNING id
        """), params)
        if inserted is None:
            existing = db.scalar(text("SELECT id FROM wn_report WHERE report_no = :number"), params)
            if existing != report_id:
                raise RuntimeError(f"{number} 번호를 사용하는 기존 보고서가 있습니다.")
            continue
        db.execute(text("""
            INSERT INTO wn_report_revision (id, report_id, revision_no, title, report_stage, body_markdown,
                appendix_markdown, status, source_type, ai_provider, ai_model, generated_at)
            VALUES (:revision, :id, 0, :title, :stage, :body, :appendix,
                    'draft', :source_type, :ai_provider, :ai_model, :generated)
        """), params)
        db.execute(text("""
            INSERT INTO wn_report_evidence (id, revision_id, ref_label, source_system, source_type,
                source_id, masked_excerpt)
            VALUES (:id, :revision, :label, 'local_demo', :kind, :source, :excerpt)
        """), [
            {"id": demo_id(f"report-document-preview:evidence:{number}:{n}"), "revision": revision_id,
             "label": f"근거-{n}", "kind": kind, "source": str(source_id), "excerpt": excerpt}
            for n, (kind, source_id, excerpt) in enumerate(document["refs"], 1)
        ])
        added += 1
    return added


def main():
    url = local_service_db_url()
    report_db = create_engine(url, connect_args={"connect_timeout": 3})
    source_db = create_engine(url.set(database="watchnyang_source_local"), connect_args={"connect_timeout": 3})
    try:
        with report_db.begin() as reports, source_db.begin() as source:
            added = seed_documents(reports, sample_documents(seed_evidence(source)))
        print(f"문서 미리보기 {added}건 추가. 보고서 번호 {DAILY_NO}, {URGENT_NO}")
    finally:
        report_db.dispose()
        source_db.dispose()


if __name__ == "__main__":
    main()

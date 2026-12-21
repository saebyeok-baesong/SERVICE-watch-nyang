"""Add synthetic report assignments for the local home and login tests."""

from datetime import date
from hashlib import sha256

from sqlalchemy import create_engine, text

from app.features.watch_demo.home import local_service_db_url
from local_demo.manage import demo_id

TASK_PREVIEW_ACCOUNTS = {"security": "wn_security_test", "infra": "wn_infra_test"}
APPROVAL_REPORT_NO = "RPT-I-INC-20261211-001"
REWRITE_REPORT_NO = "RPT-D-20261208"
TASK_REPORT_IDS = tuple(demo_id(f"report:{number}") for number in (APPROVAL_REPORT_NO, REWRITE_REPORT_NO))


def seed_report_tasks(db, *, security_id: int, infra_id: int) -> int:
    """Add two independent examples without modifying existing reports or assignments."""
    reason = "영향 범위와 조치 결과를 보완해 주세요."
    examples = (
        {
            "number": APPROVAL_REPORT_NO,
            "kind": "incident",
            "day": None,
            "incident": "INC-20261211-001",
            "stage": "initial",
            "title": "[가상] 문서 분석 API 5xx 급증 긴급 보고서",
            "body": "## 요약\n문서 분석 API에서 서버 오류가 늘었습니다.\n\n## 조치\n담당자가 복구 조치와 영향 범위를 확인했습니다.",
            "state": "approval_pending",
            "reason": None,
        },
        {
            "number": REWRITE_REPORT_NO,
            "kind": "daily",
            "day": date(2026, 12, 8),
            "incident": None,
            "stage": None,
            "title": "[가상] 2026-12-08 일일 종합 보고서",
            "body": f"## 요약\n주요 운영 및 보안 상황을 정리했습니다.\n\n## 반려 사유\n{reason}",
            "state": "rejected",
            "reason": reason,
        },
    )
    inserted = 0
    for item in examples:
        number = item["number"]
        report_id = demo_id(f"report:{number}")
        created = db.scalar(
            text("""
                INSERT INTO wn_report (id, report_no, kind, report_date, incident_id, title)
                VALUES (:report_id, :number, :kind, :day, :incident, :title)
                ON CONFLICT DO NOTHING RETURNING id
            """),
            {"report_id": report_id, **item},
        )
        if created is None:
            continue

        revision_id = demo_id(f"report-revision:{number}:0")
        request_id = demo_id(f"task-approval-request:{number}")
        db.execute(
            text("""
                INSERT INTO wn_report_revision
                    (id, report_id, revision_no, title, report_stage, body_markdown, status, source_type)
                VALUES (:revision_id, :report_id, 0, :title, :stage, :body, :state, 'system')
            """),
            {"report_id": report_id, "revision_id": revision_id, **item},
        )
        decision = "rejected" if item["reason"] else "pending"
        db.execute(
            text("""
                INSERT INTO wn_approval_request
                    (id, revision_id, requested_by, status, content_digest, hash_scope)
                VALUES (:request_id, :revision_id, :author, :decision, :digest, 'content_only')
            """),
            {
                "request_id": request_id,
                "revision_id": revision_id,
                "author": security_id,
                "decision": decision,
                "digest": sha256(item["body"].encode()).hexdigest(),
            },
        )
        db.execute(
            text("""
                INSERT INTO wn_approval_step (id, request_id, step_no, approver_id,
                    decision, action, reason_text, decided_at)
                VALUES (:id, :request_id, 1, :approver, :decision,
                    CASE WHEN :decision = 'rejected' THEN 'reject' END,
                    :reason, CASE WHEN :decision = 'rejected' THEN now() END)
            """),
            {
                "id": demo_id(f"task-approval-step:{number}"),
                "request_id": request_id,
                "approver": infra_id,
                "decision": decision,
                "reason": item["reason"],
            },
        )
        inserted += 1
    return inserted


def main():
    engine = create_engine(local_service_db_url(), connect_args={"connect_timeout": 3})
    try:
        with engine.begin() as db:
            if db.scalar(text("SELECT current_database()")) != "watchnyang_service":
                raise RuntimeError("Unexpected report database")
            accounts = dict(db.execute(
                text("SELECT login_id, id FROM users WHERE login_id IN (:security, :infra) AND is_active"),
                TASK_PREVIEW_ACCOUNTS,
            ).all())
            if len(accounts) != len(TASK_PREVIEW_ACCOUNTS):
                raise RuntimeError("기존 로컬 보안·인프라 테스트 계정이 필요합니다.")
            count = seed_report_tasks(
                db,
                security_id=accounts[TASK_PREVIEW_ACCOUNTS["security"]],
                infra_id=accounts[TASK_PREVIEW_ACCOUNTS["infra"]],
            )
        print(f"가상 할 일 보고서 {count}건 추가")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()

"""Explicit, additive setup for the three existing local sign-in accounts only."""

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.audit.service import record_event
from app.features.watch_demo.home import local_service_db_url
from app.features.watch_demo.report_roles import REPORT_ROLES
from app.features.watch_demo.workflow import actor_ids


def grant_report_roles(db):
    assignments = actor_ids(db)
    if len(set(assignments.values())) != 3:
        raise RuntimeError("작성자와 1·2차 결재 계정이 서로 달라야 합니다.")
    added = 0
    for actor, (code, name) in REPORT_ROLES.items():
        user_id = assignments[actor]
        if not db.scalar(text("""
            SELECT id FROM users WHERE id=:id AND is_active AND has_password
                AND deleted_at IS NULL AND deactivated_at IS NULL FOR UPDATE
        """), {"id": user_id}):
            raise RuntimeError("활성화된 기존 결재 실습 계정을 확인해 주세요.")
        db.execute(text("INSERT INTO roles (code, name) VALUES (:code, :name) ON CONFLICT (code) DO NOTHING"),
                   {"code": code, "name": name})
        role_id = db.scalar(text("SELECT id FROM roles WHERE code=:code AND name=:name"), {"code": code, "name": name})
        if not role_id:
            raise RuntimeError(f"{code} 코드가 다른 용도로 사용 중입니다.")
        created = db.scalar(text("""
            INSERT INTO user_roles (user_id, role_id) VALUES (:user, :role)
            ON CONFLICT (user_id, role_id) DO NOTHING RETURNING role_id
        """), {"user": user_id, "role": role_id})
        if created:
            record_event(db, event_name="report.local_role_granted", category="audit",
                         resource_type="user", resource_id=str(user_id), detail_meta={"role": code}, commit=False)
            added += 1
    return added


def main():
    engine = create_engine(local_service_db_url(), connect_args={"connect_timeout": 3})
    try:
        with Session(engine) as db, db.begin():
            if db.scalar(text("SELECT current_database()")) != "watchnyang_service":
                raise RuntimeError("로컬 보고서 DB를 확인해 주세요.")
            db.execute(text("SELECT pg_advisory_xact_lock(202612210903)"))
            added = grant_report_roles(db)
        print(f"로컬 보고서 역할 배정 {added}건 추가")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()

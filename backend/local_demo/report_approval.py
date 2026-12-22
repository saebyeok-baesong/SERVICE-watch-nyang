"""Prepare the existing local role-preview identities without changing any accounts."""

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.features.watch_demo.home import local_service_db_url
from app.features.watch_demo.workflow import ACTORS, actor_ids
from app.users import service as user_service


def main():
    engine = create_engine(local_service_db_url(), connect_args={"connect_timeout": 3})
    try:
        with Session(engine) as db, db.begin():
            db.execute(text("SELECT pg_advisory_xact_lock(202612210903)"))
            existing = set(db.scalars(text("""
                SELECT login_id FROM users WHERE login_id=ANY(CAST(:ids AS text[]))
            """), {"ids": [login for login, _ in ACTORS.values()]}))
            for login, display in ACTORS.values():
                if login in existing:
                    continue
                user = user_service.create_user(
                    db, login_id=login, email=f"{login}@watchnyang.invalid", name=f"{display} (로컬 결재)",
                    password=None, commit=False,
                )
                user.is_active = False
            db.flush()
            actor_ids(db)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()

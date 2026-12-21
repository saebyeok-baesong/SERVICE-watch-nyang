"""Enable sign-in for the existing local approval actors and add one unrelated test reader."""

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from tempfile import mkdtemp

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.core.security import generate_token, hash_password
from app.features.watch_demo.home import local_service_db_url
from app.users import service as user_service
from app.users.models import User
from local_demo.report_approval import ACTORS

OUTSIDER = "wn_flow_demo_outsider"


def main():
    engine = create_engine(local_service_db_url(), connect_args={"connect_timeout": 3})
    credential_path = None
    try:
        with Session(engine) as db, db.begin():
            db.execute(text("SELECT pg_advisory_xact_lock(202612210903)"))
            credentials = {}
            for role, (login_id, display) in ACTORS.items():
                actor = db.scalar(select(User).where(User.login_id == login_id).with_for_update())
                if (
                    actor is None or actor.name != f"{display} (로컬 결재)" or actor.is_active
                    or actor.has_password or actor.deactivated_at is not None or actor.deleted_at is not None
                ):
                    raise SystemExit(f"기존 결재 사용자 {login_id}의 로그인 정보를 변경하지 않았습니다.")
                password = generate_token()
                actor.hashed_password = hash_password(password)
                actor.has_password = True
                actor.is_active = True
                actor.password_changed_at = datetime.now(UTC)
                credentials[role] = {"user_id": login_id, "password": password}
            password = generate_token()
            user_service.create_user(
                db, login_id=OUTSIDER, email=f"{OUTSIDER}@watchnyang.invalid",
                name="다른 담당자 (로컬 열람)", password=password, email_verified=True, commit=False,
            )
            credentials["outsider"] = {"user_id": OUTSIDER, "password": password}
            credential_path = Path(mkdtemp(prefix="watchnyang-approved-read-")) / "local-accounts.json"
            fd = os.open(credential_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as file:
                json.dump(credentials, file, ensure_ascii=False, indent=2)
        print(credential_path)
    except BaseException:
        if credential_path:
            credential_path.unlink(missing_ok=True)
        raise
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()

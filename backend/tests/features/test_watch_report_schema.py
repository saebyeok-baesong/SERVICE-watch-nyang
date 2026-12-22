"""Report migration constraints on PostgreSQL; application permissions are separate."""

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.features.watch_reports.models import (
    approval_request,
    approval_step,
    report,
    revision,
)


def add_report(db, *, kind, number, report_date=None, incident_id=None):
    report_id = uuid4()
    db.execute(
        report.insert().values(
            id=report_id,
            report_no=number,
            kind=kind,
            report_date=report_date,
            incident_id=incident_id,
            title="가상 보고서",
        )
    )
    return report_id


def add_revision(db, report_id, revision_no=0):
    revision_id = uuid4()
    db.execute(
        revision.insert().values(
            id=revision_id,
            report_id=report_id,
            revision_no=revision_no,
            title="가상 보고서",
            body_markdown="## 요약\n가상 본문",
            source_type="ai",
        )
    )
    return revision_id


def test_daily_number_and_revision_uniqueness(db):
    report_id = add_report(
        db, kind="daily", number="RPT-D-20261214", report_date=date(2026, 12, 14)
    )
    add_revision(db, report_id)
    add_revision(db, report_id, 1)
    assert db.execute(
        text(
            "SELECT document_no FROM wn_report_document WHERE report_id = :id ORDER BY revision_no"
        ),
        {"id": report_id},
    ).scalars().all() == ["RPT-D-20261214-000", "RPT-D-20261214-001"]
    with pytest.raises(IntegrityError), db.begin_nested():
        add_report(
            db, kind="daily", number="RPT-D-20261214", report_date=date(2026, 12, 14)
        )
    with pytest.raises(IntegrityError), db.begin_nested():
        add_revision(db, report_id, 1)
    with pytest.raises(IntegrityError), db.begin_nested():
        add_report(
            db, kind="daily", number="RPT-D-20261215", report_date=date(2026, 12, 14)
        )


def test_incident_number_and_single_report(db):
    report_id = add_report(
        db,
        kind="incident",
        number="RPT-I-SEC-20261215-001",
        incident_id="SEC-20261215-001",
    )
    add_revision(db, report_id)
    assert (
        db.execute(
            text("SELECT document_no FROM wn_report_document WHERE report_id = :id"),
            {"id": report_id},
        ).scalar_one()
        == "RPT-I-SEC-20261215-001-000"
    )
    with pytest.raises(IntegrityError), db.begin_nested():
        add_report(
            db,
            kind="incident",
            number="RPT-I-SEC-20261215-001",
            incident_id="SEC-20261215-001",
        )
    with pytest.raises(IntegrityError), db.begin_nested():
        add_report(
            db,
            kind="incident",
            number="RPT-I-INC-20261215-02",
            incident_id="INC-20261215-02",
        )


def test_approval_requires_reason_and_has_one_pending_step(db, make_user):
    requester = make_user("requester")
    approver = make_user("approver")
    report_id = add_report(
        db, kind="daily", number="RPT-D-20261214", report_date=date(2026, 12, 14)
    )
    revision_id = add_revision(db, report_id)
    request_id = uuid4()
    db.execute(
        approval_request.insert().values(
            id=request_id,
            revision_id=revision_id,
            requested_by=requester.id,
            status="pending",
            content_digest="test",
            hash_scope="content_only",
        )
    )
    with pytest.raises(IntegrityError), db.begin_nested():
        db.execute(
            approval_step.insert().values(
                id=uuid4(),
                request_id=request_id,
                step_no=1,
                approver_id=approver.id,
                decision="rejected",
                action="reject",
                decided_at=datetime.now(UTC),
            )
        )
    db.execute(
        approval_step.insert().values(
            id=uuid4(),
            request_id=request_id,
            step_no=1,
            approver_id=approver.id,
            decision="rejected",
            action="reject",
            reason_text="근거 확인 필요",
            decided_at=datetime.now(UTC),
        )
    )
    assert (
        db.execute(
            select(approval_step.c.reason_text).where(
                approval_step.c.request_id == request_id
            )
        ).scalar_one()
        == "근거 확인 필요"
    )


def test_only_one_pending_approval_step(db, make_user):
    requester = make_user("requester")
    first = make_user("first")
    second = make_user("second")
    report_id = add_report(
        db, kind="daily", number="RPT-D-20261214", report_date=date(2026, 12, 14)
    )
    revision_id = add_revision(db, report_id)
    request_id = uuid4()
    db.execute(
        approval_request.insert().values(
            id=request_id,
            revision_id=revision_id,
            requested_by=requester.id,
            status="pending",
            content_digest="test",
            hash_scope="content_only",
        )
    )
    db.execute(
        approval_step.insert().values(
            id=uuid4(),
            request_id=request_id,
            step_no=1,
            approver_id=first.id,
            decision="pending",
        )
    )
    with pytest.raises(IntegrityError), db.begin_nested():
        db.execute(
            approval_step.insert().values(
                id=uuid4(),
                request_id=request_id,
                step_no=2,
                approver_id=second.id,
                decision="pending",
            )
        )


def test_home3_reports_auth_scope_and_delivered_version(
    client, db, make_user, login, monkeypatch
):
    from app.core.config import settings
    from app.features.watch_reports.models import delivery_batch, delivery_recipient

    # Guard the route without connecting the application to the real local DB.
    monkeypatch.setattr(settings, "app_env", "local")
    # The route's actual local-host guard still applies; the session fixture uses its own test DB.
    monkeypatch.setattr(
        settings,
        "database_url",
        "postgresql+psycopg://example@localhost:55432/watchnyang_service",
    )
    assert client.get("/api/watch-demo/home3/reports").status_code == 401
    owner = make_user("reportowner")
    recipient = make_user("reportrecipient")
    make_user("reportoutsider")
    make_user("reportadmin", admin=True)
    report_id = add_report(
        db, kind="daily", number="RPT-D-20261214", report_date=date(2026, 12, 14)
    )
    db.execute(
        report.update().where(report.c.id == report_id).values(created_by=owner.id)
    )
    sent_revision = add_revision(db, report_id, 0)
    draft_revision = add_revision(db, report_id, 1)
    db.execute(
        revision.update()
        .where(revision.c.id == sent_revision)
        .values(status="delivered")
    )
    request_id = uuid4()
    db.execute(
        approval_request.insert().values(
            id=request_id,
            revision_id=sent_revision,
            requested_by=owner.id,
            status="approved",
            content_digest="test",
            hash_scope="content_and_recipients",
            report_hash="test",
        )
    )
    batch_id = uuid4()
    db.execute(
        delivery_batch.insert().values(
            id=batch_id,
            revision_id=sent_revision,
            approval_request_id=request_id,
            requested_by=owner.id,
            approved_package_digest="test",
            status="completed",
        )
    )
    db.execute(
        delivery_recipient.insert().values(
            id=uuid4(),
            batch_id=batch_id,
            recipient_user_id=recipient.id,
            channel="email",
            status="sent",
        )
    )
    db.flush()

    def list_reports(name):
        response = client.get("/api/watch-demo/home3/reports", headers=login(name))
        assert response.status_code == 200, response.text
        return response.json()["reports"]

    assert list_reports("reportoutsider") == []
    assert list_reports("reportrecipient")[0]["revision_no"] == 0
    assert list_reports("reportowner")[0]["revision_no"] == 1
    assert list_reports("reportadmin")[0]["revision_no"] == 1
    assert draft_revision != sent_revision


def test_home3_reports_only_local(client, make_user, login, monkeypatch):
    from app.core.config import settings

    make_user("otherhost")
    token = login("otherhost")
    monkeypatch.setattr(
        settings,
        "database_url",
        "postgresql+psycopg://example@remote.example:55432/watchnyang_service",
    )
    assert client.get("/api/watch-demo/home3/reports", headers=token).status_code == 404


def test_report_menu_matches_openable_detail(client, db, make_user, login, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "app_env", "local")
    monkeypatch.setattr(settings, "database_url", "postgresql+psycopg://example@localhost:55432/watchnyang_service")
    author = make_user("menuauthor")
    approver = make_user("menuapprover")
    make_user("menuadmin", admin=True)
    daily_no = "RPT-D-20261214"
    incident_no = "RPT-I-INC-20261214-001"
    daily = add_report(db, kind="daily", number=daily_no, report_date=date(2026, 12, 14))
    urgent = add_report(db, kind="incident", number=incident_no, incident_id="INC-20261214-001")
    db.execute(report.update().where(report.c.id.in_([daily, urgent])).values(created_by=author.id))
    approved = add_revision(db, daily, 1)
    newer = add_revision(db, daily, 2)
    add_revision(db, urgent)
    db.execute(revision.update().where(revision.c.id == approved).values(title="승인된 일일 보고서", status="approved"))
    db.execute(revision.update().where(revision.c.id == newer).values(title="아직 승인되지 않은 수정본"))
    request_id = uuid4()
    db.execute(approval_request.insert().values(
        id=request_id, revision_id=approved, requested_by=author.id, status="approved",
        content_digest="test", hash_scope="content_only",
    ))
    db.execute(approval_step.insert().values(
        id=uuid4(), request_id=request_id, approver_id=approver.id, step_no=1,
        decision="approved", action="final", decided_at=datetime.now(UTC),
    ))

    def menu(headers):
        response = client.get("/api/watch-demo/reports", headers=headers)
        assert response.status_code == 200, response.text
        return {row["report_no"]: row for row in response.json()["reports"]}

    assert client.get("/api/watch-demo/reports").status_code == 401
    author_headers = login("menuauthor")
    author_rows = menu(author_headers)
    assert set(author_rows) == {daily_no, incident_no}
    assert [author_rows[number]["kind"] for number in (daily_no, incident_no)] == ["daily", "incident"]
    for number, row in author_rows.items():
        detail = client.get(f"/api/watch-demo/reports/{number}", headers=author_headers)
        assert detail.status_code == 200
        assert "body_markdown" not in row
        assert row["title"] == detail.json()["report"]["title"]
        assert row["revision_no"] == detail.json()["report"]["revision_no"]
    assert author_rows[daily_no]["revision_no"] == 1
    assert set(menu(login("menuapprover"))) == {daily_no}
    assert set(menu(login("menuadmin"))) == {incident_no}


def test_daily_report_detail_reads_rejection_reason_for_its_revision(client, db, make_user, login, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "app_env", "local")
    monkeypatch.setattr(settings, "database_url", "postgresql+psycopg://example@localhost:55432/watchnyang_service")
    author = make_user("rejectionauthor")
    approver = make_user("rejectionapprover")
    make_user("rejectionoutsider")
    number = "RPT-D-20261214"
    report_id = add_report(db, kind="daily", number=number, report_date=date(2026, 12, 14))
    db.execute(report.update().where(report.c.id == report_id).values(created_by=author.id))

    for revision_no, reason in ((0, "이전 판의 반려 사유"), (1, "복구 근거를 보완해 주세요.")):
        revision_id = add_revision(db, report_id, revision_no)
        db.execute(revision.update().where(revision.c.id == revision_id).values(status="rejected"))
        request_id = uuid4()
        db.execute(approval_request.insert().values(
            id=request_id, revision_id=revision_id, requested_by=author.id, status="rejected",
            content_digest="test", hash_scope="content_only",
        ))
        db.execute(approval_step.insert().values(
            id=uuid4(), request_id=request_id, approver_id=approver.id, step_no=2,
            decision="rejected", action="reject", reason_text=reason, decided_at=datetime.now(UTC),
        ))

    url = f"/api/watch-demo/reports/{number}"
    assert client.get(url, headers=login("rejectionoutsider")).status_code == 404
    author_headers = login("rejectionauthor")
    rejected = client.get(url, headers=author_headers)
    assert rejected.status_code == 200
    assert rejected.json()["report"]["revision_no"] == 1
    assert rejected.json()["report"]["rejection_reason"] == "복구 근거를 보완해 주세요."
    assert rejected.json()["report"]["body_markdown"] == "## 요약\n가상 본문"

    add_revision(db, report_id, 2)
    draft = client.get(url, headers=author_headers)
    assert draft.status_code == 200
    assert draft.json()["report"]["revision_no"] == 2
    assert "rejection_reason" not in draft.json()["report"]


def test_report_detail_enforces_scope_and_delivered_version(
    client, db, make_user, login, monkeypatch
):
    from app.core.config import settings
    from app.features.watch_reports.models import delivery_batch, delivery_recipient

    monkeypatch.setattr(settings, "app_env", "local")
    monkeypatch.setattr(
        settings,
        "database_url",
        "postgresql+psycopg://example@localhost:55432/watchnyang_service",
    )
    owner = make_user("detailowner")
    recipient = make_user("detailrecipient")
    make_user("detailoutsider")
    report_id = add_report(
        db, kind="daily", number="RPT-D-20261214", report_date=date(2026, 12, 14)
    )
    db.execute(
        report.update().where(report.c.id == report_id).values(created_by=owner.id)
    )
    old_id = add_revision(db, report_id, 0)
    new_id = add_revision(db, report_id, 1)
    db.execute(
        revision.update()
        .where(revision.c.id == old_id)
        .values(status="delivered", body_markdown="전달된 본문")
    )
    db.execute(
        revision.update()
        .where(revision.c.id == new_id)
        .values(body_markdown="아직 승인 전 본문")
    )
    request_id, batch_id = uuid4(), uuid4()
    db.execute(
        approval_request.insert().values(
            id=request_id,
            revision_id=old_id,
            requested_by=owner.id,
            status="approved",
            content_digest="test",
            hash_scope="content_and_recipients",
            report_hash="test",
        )
    )
    db.execute(
        delivery_batch.insert().values(
            id=batch_id,
            revision_id=old_id,
            approval_request_id=request_id,
            requested_by=owner.id,
            approved_package_digest="test",
            status="completed",
        )
    )
    db.execute(
        delivery_recipient.insert().values(
            id=uuid4(),
            batch_id=batch_id,
            recipient_user_id=recipient.id,
            channel="email",
            status="sent",
        )
    )
    db.flush()
    path = "/api/watch-demo/reports/RPT-D-20261214"
    assert client.get(path).status_code == 401
    assert client.get(path, headers=login("detailoutsider")).status_code == 404
    delivered = client.get(path, headers=login("detailrecipient"))
    assert delivered.status_code == 200
    assert delivered.headers["cache-control"] == "private, no-store"
    assert delivered.json()["report"]["revision_no"] == 0
    assert delivered.json()["report"]["body_markdown"] == "전달된 본문"
    owner_response = client.get(path, headers=login("detailowner"))
    assert owner_response.status_code == 200
    assert owner_response.json()["report"]["revision_no"] == 1
    assert owner_response.json()["report"]["body_markdown"] == "아직 승인 전 본문"

"""Offline round trips through the real PostgreSQL schema. All changes roll back."""

import json
from hashlib import sha256

import pytest
from sqlalchemy import text
from test_incident_detail import _case, _event
from test_report_management import _draft

from app.audit.service import record_event
from app.core.config import settings
from app.features.watch_reports.report_evidence import enrich
from app.features.watch_reports.snapshot import approval_citations, approval_digest
from local_demo.reset_trial import reset_trial
from local_demo.transfer_demo import (
    ACTOR_FIELDS,
    TABLES,
    TransferError,
    capture,
    main,
    read_archive,
    verify_links,
    write_archive,
)
from local_demo.transfer_demo import (
    restore as restore_to,
)
from local_demo.trial_target import IMPORTED, RESET, identity, target_engine

AUTHOR = "wn_flow_demo_author"
FIRST = "wn_flow_demo_first"
SECOND = "wn_flow_demo_second"
CASE = "INF-20261217-021"


@pytest.fixture(autouse=True)
def demo(monkeypatch):
    monkeypatch.setattr(settings, "watch_log_dataset", "demo")


def _fixture(db, owner):
    case = _case(db, CASE, dataset="demo")
    event = _event(db, case, "infrastructure", "recovery", dataset="demo")
    report = _draft(db, "RPT-I-" + CASE, owner=owner, source=event)
    db.execute(text("UPDATE wn_report_evidence SET source_system='local_demo'"))
    return report


def _request(db, version, author, first, second, status):
    refs = approval_citations(db, version["id"])
    digest = approval_digest(version, refs)
    request = db.scalar(text("""
        INSERT INTO wn_approval_request(id,revision_id,requested_by,status,content_digest,hash_scope)
        VALUES (gen_random_uuid(),:id,:author,:status,:digest,'content_only') RETURNING id
    """), {"id": version["id"], "author": author, "status": status, "digest": digest})
    db.execute(text("""
        INSERT INTO wn_approval_step(id,request_id,step_no,approver_id,decision,action,decided_at,reason_text)
        VALUES (gen_random_uuid(),:request,1,:first,'approved','next',now(),NULL),
               (gen_random_uuid(),:request,2,:second,:status,:action,now(),:reason)
    """), {"request": request, "first": first, "second": second, "status": status,
           "action": "reject" if status == "rejected" else "final",
           "reason": "근거 확인 요청" if status == "rejected" else None})
    return request


@pytest.fixture
def archive(db, make_user):
    author, first, second = (make_user(name).id for name in (AUTHOR, FIRST, SECOND))
    with db.begin_nested() as staged:
        report = _fixture(db, author)
        requests = []
        for number, status in enumerate(("rejected", "approved"), 1):
            version = db.execute(text("""
                INSERT INTO wn_report_revision (id,report_id,revision_no,title,body_markdown,
                                                source_type,created_by,status,report_stage)
                VALUES (gen_random_uuid(),:report,:n,'최종보',:body,'human',:author,:status,'final')
                RETURNING *
            """), {"report": report, "n": number, "body": f"검토 {number} [근거-1]",
                   "author": author, "status": status}).mappings().one()
            db.execute(text("""
                INSERT INTO wn_report_evidence (id,revision_id,ref_label,source_system,source_type,source_id,masked_excerpt)
                SELECT gen_random_uuid(),:id,e.ref_label,e.source_system,e.source_type,e.source_id,e.masked_excerpt
                FROM wn_report_evidence e JOIN wn_report_revision v ON v.id=e.revision_id
                WHERE v.revision_no=0 AND v.report_id=:report
            """), {"id": version["id"], "report": report})
            requests.append(_request(db, version, author, first, second, status))
        db.execute(text("""
            INSERT INTO wn_reporting.approval_resubmission(request_id,previous_request_id) VALUES(:new,:old)
        """), {"new": requests[1], "old": requests[0]})
        data = capture(db)
        staged.rollback()
    # Simulate transfer from a second cluster in transactional tests.
    data["source_cluster"] = str(int(data["source_cluster"]) + 1)
    return data


def restore(db, data):
    name, target_id = identity(db)
    return restore_to(db, data, target=name, target_id=target_id)


def test_transfer_excludes_and_preserves_destination_alert_receipts(db, archive):
    db.execute(text("""
        INSERT INTO public.wn_alert_receipt (event_id, event, incident_id, payload)
        VALUES ('demo-alert', 'incident.created', 'demo-incident', '{}'::jsonb)
    """))
    receipts = text("SELECT * FROM public.wn_alert_receipt ORDER BY event_id")
    before = db.execute(receipts).all()
    assert "public.wn_alert_receipt" not in capture(db)["tables"]
    assert "wn_log.daily_http_summary" not in capture(db)["tables"]
    inserted, verified = restore(db, archive)
    assert inserted["public.wn_report"] == 1 and verified["requests"] == 2
    assert db.execute(receipts).all() == before


def test_archive_portable_actor_ids_and_conflict(db, archive, tmp_path):
    path = tmp_path / "sample.gz"
    write_archive(archive, path)
    assert path.stat().st_mode & 0o077 == 0
    with pytest.raises(FileExistsError):
        write_archive(archive, path)
    data = read_archive(path)
    assert "public.users" not in data["tables"] and "hashed_password" not in str(data)
    assert set(data["actors"].values()) == {AUTHOR, FIRST, SECOND}
    # Simulate a source DB with different account IDs, without changing the target accounts.
    def old_id(uid):
        return int(uid) + 10000

    data["actors"] = {str(old_id(uid)): name for uid, name in data["actors"].items()}
    for table, fields in ACTOR_FIELDS.items():
        for index, line in enumerate(data["tables"][table]):
            row = json.loads(line)
            for key in fields:
                if row[key] is not None:
                    row[key] = old_id(row[key])
            data["tables"][table][index] = json.dumps(row)
    before = db.execute(text("SELECT * FROM user_roles ORDER BY user_id,role_id")).all()
    inserted, stats = restore(db, data)
    assert sum(inserted.values()) == sum(map(len, data["tables"].values()))
    assert stats == {"reports": 1, "revisions": 3, "evidence": 3, "requests": 2, "steps": 4, "legacy_tasks": 0}
    assert not any(restore(db, data)[0].values())
    assert db.execute(text("SELECT * FROM user_roles ORDER BY user_id,role_id")).all() == before
    assert db.scalar(text("SELECT u.login_id FROM wn_report r JOIN users u ON u.id=r.created_by")) == AUTHOR
    assert db.execute(text("""
        SELECT u.login_id, s.decision, s.reason_text FROM wn_approval_step s
        JOIN users u ON u.id=s.approver_id JOIN wn_approval_request a ON a.id=s.request_id
        JOIN wn_report_revision v ON v.id=a.revision_id ORDER BY v.revision_no,s.step_no
    """)).all() == [(FIRST, "approved", None), (SECOND, "rejected", "근거 확인 요청"),
                    (FIRST, "approved", None), (SECOND, "approved", None)]
    rows = data["tables"]["public.wn_report"]
    original = json.loads(rows[0])
    rows[0] = json.dumps({**original, "title": "changed"})
    with pytest.raises(TransferError, match="conflict"), db.begin_nested():
        restore(db, data)
    assert db.scalar(text("SELECT title FROM wn_report")) == original["title"]


@pytest.mark.parametrize(("table", "mutation", "error"), [
    ("public.wn_report_revision", {"body_markdown": "altered"}, "content mismatch"),
    ("public.wn_approval_step", {"step_no": 3}, "step or revision"),
    ("public.wn_report_evidence", {"source_id": "absent"}, "evidence"),
    ("public.wn_report", {"unrecognized": "field"}, "columns"),
])
def test_restore_refuses_broken_links_atomically(db, archive, table, mutation, error):
    rows = archive["tables"][table]
    for index, raw in enumerate(rows):
        row = json.loads(raw)
        if table == "public.wn_report_revision" and row["revision_no"] == 0:
            continue
        if table == "public.wn_report_evidence":
            original = next(json.loads(r)["id"] for r in archive["tables"]["public.wn_report_revision"]
                            if json.loads(r)["revision_no"] == 0)
            if row["revision_id"] != original:
                continue
        rows[index] = json.dumps({**row, **mutation})
        break
    with pytest.raises(TransferError, match=error), db.begin_nested():
        restore(db, archive)
    assert not db.scalar(text("SELECT count(*) FROM wn_log.inf_telemetry"))
    assert not db.scalar(text("SELECT count(*) FROM wn_report"))
    assert not db.scalar(text("SELECT count(*) FROM wn_approval_step"))


def test_reject_missing_actor_and_wrong_dataset(db, archive, monkeypatch):
    monkeypatch.setattr(settings, "watch_log_dataset", "production")
    with pytest.raises(TransferError, match="WATCH_LOG_DATASET"):
        restore(db, archive)
    monkeypatch.setattr(settings, "watch_log_dataset", "demo")
    db.execute(text("UPDATE users SET is_active=false WHERE login_id=:login"), {"login": SECOND})
    with pytest.raises(TransferError, match="accounts"):
        restore(db, archive)
    assert not db.scalar(text("SELECT count(*) FROM wn_report"))


def test_legacy_system_task_requires_its_original_body_digest(db, make_user):
    author, first = (make_user(name).id for name in (AUTHOR, FIRST))
    db.execute(text("""
        INSERT INTO wn_report(id,report_no,kind,report_date,title)
        VALUES(gen_random_uuid(),'RPT-D-20261001','daily','2026-10-01','할 일 예제')
    """))
    revision = db.scalar(text("""
        INSERT INTO wn_report_revision(id,report_id,revision_no,title,body_markdown,source_type,status)
        SELECT gen_random_uuid(),id,0,title,'예시','system','approval_pending' FROM wn_report RETURNING id
    """))
    request = db.scalar(text("""
        INSERT INTO wn_approval_request(id,revision_id,requested_by,status,content_digest,hash_scope)
        VALUES(gen_random_uuid(),:id,:author,'pending',:digest,'content_only') RETURNING id
    """), {"id": revision, "author": author, "digest": sha256("예시".encode()).hexdigest()})
    db.execute(text("""
        INSERT INTO wn_approval_step(id,request_id,step_no,approver_id)
        VALUES(gen_random_uuid(),:request,1,:first)
    """), {"request": request, "first": first})
    assert verify_links(db)["legacy_tasks"] == 1
    db.execute(text("UPDATE wn_report_revision SET body_markdown='changed'"))
    with pytest.raises(TransferError, match="content mismatch"):
        verify_links(db)


def test_cli_rejects_development_target_before_opening_file(tmp_path):
    with pytest.raises(TransferError, match="target"):
        main(["apply", str(tmp_path / "missing.gz"), "--target", "watchnyang_service"])


def test_reject_other_live_records(db):
    db.execute(text("""
        INSERT INTO wn_log.sec_event_log (event_id,occurred_at,service_id,event_name,level,payload)
        VALUES (gen_random_uuid(),now(),'watchnyang-replay','test','INFO','{"environment":"production"}')
    """))
    with pytest.raises(TransferError, match="Unknown security"):
        capture(db)


@pytest.mark.parametrize(("day", "service", "provider", "expected"), [
    ("2026-12-17", "maemusae-api", "synthetic", "available"),
    ("2026-12-16", "maemusae-api", "synthetic", "not_found"),
    ("2026-12-17", "other-service", "synthetic", "not_found"),
    ("2026-12-17", "maemusae-api", "service", "not_found"),
])
def test_incident_metric_is_scoped_by_service_dataset_and_kst_day(db, day, service, provider, expected):
    case = _case(db, CASE, dataset="demo")
    db.execute(text("""
        UPDATE wn_log.incident SET detected_at='2026-12-16 15:00:00+00' WHERE id=:id
    """), {"id": case})
    db.execute(text("""
        INSERT INTO wn_log.daily_lookup_run(report_date,status,started_at,finished_at)
        VALUES (:day,'complete',now(),now())
    """), {"day": day})
    collection = db.scalar(text("""
        INSERT INTO wn_log.daily_collection(report_date,category,service,period_start,period_end,status,provider)
        VALUES (:day,'application',:service,now()-interval '1 day',now(),'complete',:provider) RETURNING id
    """), {"day": day, "service": service, "provider": provider})
    metric = db.scalar(text("""
        INSERT INTO wn_log.daily_metric(collection_id,metric_name,value,unit,status)
        VALUES (:cid,'http_5xx_rate',2.5,'%','available') RETURNING id
    """), {"cid": collection})
    refs = [{"source_type": "metric_aggregate", "source_id": str(metric), "source_system": "local_demo"}]
    enrich(refs, incident_id=CASE, final=True, db=db)
    assert refs[0]["source_status"] == expected
    if expected == "available":
        assert refs[0]["detail"]["id"] == metric
    else:
        assert refs[0]["detail"] is None


def target_args(db):
    name, target_id = identity(db)
    return {"target": name, "target_id": target_id}


def audit_count(db, event):
    return db.scalar(text("SELECT count(*) FROM audit.sec_audit_log WHERE event_name=:name"), {"name": event})


def test_reject_original_cluster_even_if_the_url_is_aliased(db, archive):
    args = target_args(db)
    archive["source_cluster"] = args["target_id"].split(":")[0]
    with pytest.raises(TransferError, match="source PostgreSQL"):
        restore_to(db, archive, **args)
    del archive["source_cluster"]
    with pytest.raises(TransferError, match="layout"):
        restore_to(db, archive, **args)
    assert audit_count(db, IMPORTED) == 0


@pytest.mark.parametrize("mismatch", ["target", "target_id"])
def test_wrong_target_blocks_both_tools(db, archive, mismatch):
    args = target_args(db)
    args[mismatch] += "0"
    with pytest.raises(TransferError, match="approved target"):
        restore_to(db, archive, **args)
    with pytest.raises(TransferError, match="approved target"):
        reset_trial(db, **args)


def test_reject_development_endpoint_even_with_an_id(monkeypatch):
    monkeypatch.setattr(settings, "database_url", "postgresql+psycopg://localhost:55432/watchnyang_service")
    with pytest.raises(TransferError, match="development"):
        target_engine("watchnyang_service", "100:900")


def test_existing_data_must_not_be_adopted_as_a_trial(db, archive):
    _case(db, "INF-20261217-022", dataset="demo")
    with pytest.raises(TransferError, match="empty target"):
        restore(db, archive)
    with pytest.raises(TransferError, match="No verified trial"):
        reset_trial(db, **target_args(db))
    assert db.scalar(text("SELECT count(*) FROM wn_log.incident")) == 1


def test_trial_preview_and_reset_preserve_accounts_audit_roles_and_ops(db, archive):
    args = target_args(db)
    db.execute(text("""
        INSERT INTO public.wn_alert_receipt (event_id, event, incident_id, payload)
        VALUES ('fixture', 'incident.created', 'test', '{}'::jsonb)
    """))
    record_event(db, event_name="test.before", category="audit", commit=False)
    db.execute(text("INSERT INTO wn_log.daily_http_summary VALUES ('2026-12-21', '{}'::jsonb)"))
    protected = ["public.users", "public.roles", "public.user_roles", "public.wn_alert_receipt",
                 "wn_log.daily_http_summary", "public.alembic_version"]

    def snapshot():
        return [db.scalars(text(f"SELECT to_jsonb(t) FROM {table} t ORDER BY 1")).all() for table in protected]

    before = snapshot()
    inserted, _ = restore(db, archive)
    assert not any(restore(db, archive)[0].values())
    assert audit_count(db, IMPORTED) == 1
    # Additional trial activity after the initial import must be removed too.
    _case(db, "INF-20261218-023", dataset="demo")
    counts, token = reset_trial(db, **args)
    assert sum(counts.values()) == sum(inserted.values()) + 1
    assert counts["public.wn_approval_step"] == 4
    assert counts["public.wn_report_evidence"] == 3
    assert audit_count(db, RESET) == 0
    assert db.scalar(text("SELECT count(*) FROM wn_report")) == 1
    for bad in ({"apply": True}, {"confirm": token}, {"apply": True, "confirm": "wrong"}):
        with pytest.raises(TransferError, match="requires both|Confirmation"):
            reset_trial(db, **args, **bad)
    db.execute(text("UPDATE public.wn_report SET title='changed'"))
    with pytest.raises(TransferError, match="Confirmation"):
        reset_trial(db, **args, apply=True, confirm=token)
    _, new_token = reset_trial(db, **args)
    assert new_token != token
    reset_trial(db, **args, apply=True, confirm=new_token)
    assert all(not db.scalar(text(f"SELECT count(*) FROM {t}")) for t in TABLES)
    assert snapshot() == before
    assert [audit_count(db, name) for name in ("test.before", IMPORTED, RESET)] == [1, 1, 1]
    with pytest.raises(TransferError, match="already closed"):
        reset_trial(db, **args, apply=True, confirm=new_token)
    with pytest.raises(TransferError, match="already closed"):
        restore(db, archive)


def test_reset_blocks_mixed_and_in_progress_data(db, archive, monkeypatch):
    restore(db, archive)
    args = target_args(db)
    _, token = reset_trial(db, **args)
    for dataset in ("production", None):
        monkeypatch.setattr(settings, "watch_log_dataset", dataset)
        with pytest.raises(TransferError, match="WATCH_LOG_DATASET"):
            reset_trial(db, **args, apply=True, confirm=token)
    monkeypatch.setattr(settings, "watch_log_dataset", "demo")
    for sql in (
        """INSERT INTO wn_log.inf_telemetry(type,time,data) VALUES ('log',now(),'{"environment":"production"}')""",
        """INSERT INTO wn_log.daily_lookup_run(report_date,status,started_at) VALUES ('2026-12-23','running',now())""",
        """INSERT INTO wn_reporting.ai_report_input
           (report_no,kind,report_date,provider,model,system_prompt,request_text,sources)
           VALUES ('fixture','daily','2026-12-23','openai','model','prompt','{"dataset":"production"}','[]')""",
    ):
        with pytest.raises(TransferError, match="non-demo"), db.begin_nested():
            db.execute(text(sql))
            reset_trial(db, **args, apply=True, confirm=token)
    assert db.scalar(text("SELECT count(*) FROM wn_approval_step")) == 4


def test_reset_rolls_back_when_audit_fails(db, archive, monkeypatch):
    restore(db, archive)
    args = target_args(db)
    counts, token = reset_trial(db, **args)

    def audit_failure(*args, **kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr("local_demo.reset_trial.record_trial", audit_failure)
    with pytest.raises(RuntimeError, match="audit unavailable"), db.begin_nested():
        reset_trial(db, **args, apply=True, confirm=token)
    assert reset_trial(db, **args) == (counts, token)
    assert audit_count(db, RESET) == 0


def test_only_original_untagged_ai_input_is_accepted(db, archive):
    seed = text("""
        INSERT INTO wn_reporting.ai_report_input
        (report_no,kind,report_date,provider,model,system_prompt,request_text,sources)
        VALUES (:number,'daily','2026-12-23','openai','model','prompt','{"kind":"daily"}','[]')
    """)
    with db.begin_nested() as stage:
        db.execute(seed, {"number": "legacy"})
        archive["tables"]["wn_reporting.ai_report_input"] = capture(db)["tables"]["wn_reporting.ai_report_input"]
        stage.rollback()
    restore(db, archive)
    args = target_args(db)
    counts, _ = reset_trial(db, **args)
    assert counts["wn_reporting.ai_report_input"] == 1
    db.execute(seed, {"number": "unclassified"})
    with pytest.raises(TransferError, match="Unclassified"):
        reset_trial(db, **args)


def test_refuse_cascading_foreign_key_outside_reset_scope(db, archive):
    restore(db, archive)
    args = target_args(db)
    _, token = reset_trial(db, **args)
    db.execute(text("CREATE TABLE public.extra_reference (id uuid REFERENCES public.wn_report(id) ON DELETE CASCADE)"))
    with pytest.raises(TransferError, match="external cascading"):
        reset_trial(db, **args, apply=True, confirm=token)
    assert db.scalar(text("SELECT count(*) FROM wn_report")) == 1

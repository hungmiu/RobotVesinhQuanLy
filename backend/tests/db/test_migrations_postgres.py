"""Chạy migration thật trên PostgreSQL tạm (pgserver). Bỏ qua nếu không có pgserver/psycopg."""
import pytest

psycopg = pytest.importorskip("psycopg")

SCHEMAS = "('clean','contract','fleet','iam','iot','mobile','ops','org','report','stock','sys')"


def one(conn, sql):
    return conn.execute(sql).fetchone()[0]


def test_head_revision_and_table_count(conn):
    assert one(conn, "select version_num from alembic_version") == "0008"
    n = one(conn, f"select count(*) from information_schema.tables where table_type='BASE TABLE' "
                  f"and table_schema in {SCHEMAS} and table_name <> 'telemetry_default'")
    # 0006 adds stock.minimums; 0007 adds resources tables; 0008 adds ops.rule_recipients.
    assert n == 101


def test_every_check_and_column_actually_applied(conn):
    names = {r[0] for r in conn.execute("select conname from pg_constraint where conname like 'ck%'")}
    assert names == {"ck_approvals_maker_ne_reviewer", "ck_balances_nonnegative", "ck_consumptions_quantities",
                     "ck_consumptions_status", "ck_contracts_dates", "ck_counts_nonnegative", "ck_counts_state",
                     "ck_occurrences_due", "ck_settlement_accepted", "ck_sources_period",
                     "ck_transfers_quantities", "ck_transfers_receiver_confirmation",
                     "ck_transfers_sender_confirmation", "ck_zone_versions_area", "ck_minimums_nonnegative",
                     "ck_resources_assignment_window", "ck_resources_placement_window", "ck_resources_run_window",
                     "ck_resources_run_quantities", "ck_resources_binding_window",
                     "ck_resources_staff_now_times", "ck_resources_reworks_state",
                     "ck_resources_reworks_completion", "ck_resources_reworks_review",
                     "ck_ops_sources_period", "ck_ops_sources_freshness_times", "ck_ops_fresh_checks_result",
                     "ck_ops_fresh_checks_suppression", "ck_ops_alert_state", "ck_ops_incident_state",
                     "ck_ops_incident_confirmation", "ck_report_jobs_site_scope", "ck_report_jobs_snapshot_state",
                     "ck_report_exports_site_scope", "ck_report_exports_snapshot_state"}
    assert one(conn, "select count(*) from information_schema.columns where table_schema='fleet' "
                     "and table_name='models' and column_name='machine_type'") == 1
    assert one(conn, "select count(*) from information_schema.columns where table_schema='stock' "
                     "and table_name='documents' and column_name='machine_type'") == 1
    assert one(conn, "select count(*) from information_schema.columns where table_schema='fleet' "
                     "and table_name='runs' and column_name in ('needs_reconciliation','obligation_recorded')") == 2
    assert one(conn, "select count(*) from information_schema.columns where table_schema='clean' "
                     "and table_name='assignments' and column_name in ('required_skill','required_capability','obligation_id')") == 3
    assert one(conn, "select count(*) from information_schema.tables where table_schema='fleet' "
                     "and table_name in ('reworks','obligation_run_counts','resource_order')") == 3
    assert one(conn, "select count(*) from information_schema.tables where table_schema='ops' "
                     "and table_name='rule_recipients'") == 1
    assert one(conn, "select count(*) from information_schema.columns where table_schema='report' "
                     "and table_name='jobs' and column_name='site_id'") == 1
    assert one(conn, "select count(*) from information_schema.columns where table_schema='report' "
                     "and table_name='exports' and column_name in ('site_id','content','insert_seq')") == 3
    assert one(conn, "select count(*) from information_schema.columns where table_schema='ops' "
                     "and table_name='incidents' and column_name in ('requires_confirmation','confirmed_by_id','confirmed_at')") == 3
    foreign_keys = {r[0] for r in conn.execute("select conname from pg_constraint where conname like 'fk_resources_%'")}
    assert {"fk_resources_assignments_obligation", "fk_resources_obligation_counts_obligation",
            "fk_resources_obligation_counts_run", "fk_resources_staff_now_device_id"} <= foreign_keys


def test_session_token_hash_is_required_and_unique(conn):
    import uuid
    u = conn.execute("insert into iam.users(issuer,subject,display_name,state) values ('i',%s,'u','active') returning id",
                     (uuid.uuid4().hex,)).fetchone()[0]
    conn.commit()  # rollback sau lỗi không được hủy người dùng
    ins = "insert into iam.sessions(user_id,expires_at,token_hash) values (%s, now() + interval '1 hour', %s)"
    with pytest.raises(psycopg.errors.NotNullViolation):
        conn.execute(ins, (u, None))
    conn.rollback()
    conn.execute(ins, (u, "h-dup"))
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(ins, (u, "h-dup"))
    conn.rollback()


def test_db_blocks_self_approval(conn):
    import uuid
    u, s = uuid.uuid4(), uuid.uuid4()
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("insert into iam.approvals(site_id,kind,target_type,target_id,revision,maker_id,reviewer_id,"
                     "decision) values (%s,'k','t',%s,1,%s,%s,'approved')", (s, s, u, u))
    conn.rollback()


def test_resources_migration_backfills_legacy_run_flags(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path

    pgserver = pytest.importorskip("pgserver")
    server = pgserver.get_server(tmp_path / "legacy_runs", cleanup_mode="stop")
    uri = server.get_uri()
    root = Path(__file__).resolve().parents[3]
    env = {
        **os.environ,
        "VCLEAN_DATABASE_URL": uri.replace("postgresql://", "postgresql+psycopg://"),
        "VCLEAN_SKIP_EXTENSIONS": "1",
    }
    migration = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "0006"], cwd=root, env=env,
        capture_output=True, text=True,
    )
    assert migration.returncode == 0, migration.stderr[-2000:]

    import uuid
    with psycopg.connect(uri) as c:
        c.execute("set session_replication_role=replica")
        for assignment_id, external in ((None, "legacy-unmatched"), (uuid.uuid4(), "legacy-matched")):
            c.execute(
                "insert into fleet.runs(id,site_id,placement_id,assignment_id,source_id,external_run,start_at,end_at,"
                "status,area_m2,minutes,warning) values (%s,%s,%s,%s,%s,%s,now(),now()+interval '1 minute',"
                "'complete',1,1,false)",
                (uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), assignment_id, uuid.uuid4(), external),
            )
        c.execute("set session_replication_role=origin")

    upgrade = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=root, env=env,
        capture_output=True, text=True,
    )
    assert upgrade.returncode == 0, upgrade.stderr[-2000:]
    with psycopg.connect(uri) as c:
        rows = {external: (needs, recorded) for external, needs, recorded in c.execute(
            "select external_run,needs_reconciliation,obligation_recorded "
            "from fleet.runs where external_run like 'legacy-%'").fetchall()}
    assert rows == {
        "legacy-unmatched": (True, False),
        "legacy-matched": (False, False),
    }


def test_operations_migration_backfills_source_and_report_scope(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path
    import uuid

    pgserver = pytest.importorskip("pgserver")
    server = pgserver.get_server(tmp_path / "legacy_operations", cleanup_mode="stop")
    uri = server.get_uri()
    root = Path(__file__).resolve().parents[3]
    env = {
        **os.environ,
        "VCLEAN_DATABASE_URL": uri.replace("postgresql://", "postgresql+psycopg://"),
        "VCLEAN_SKIP_EXTENSIONS": "1",
    }
    migration = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "0007"], cwd=root, env=env,
        capture_output=True, text=True,
    )
    assert migration.returncode == 0, migration.stderr[-2000:]

    site_id, user_id, rule_id, alert_id = (uuid.uuid4() for _ in range(4))
    source_id, endpoint_id, notification_id, receipt_id = (uuid.uuid4() for _ in range(4))
    definition_id, job_id, job_site_id = (uuid.uuid4() for _ in range(3))
    with psycopg.connect(uri) as c:
        c.execute("set session_replication_role=replica")
        c.execute("insert into org.sites(id,group_id,code,name,timezone,active) values (%s,%s,'MIG-S','Migration','UTC',true)",
                  (site_id, uuid.uuid4()))
        c.execute("insert into iam.users(id,issuer,subject,display_name,state) values (%s,'migration',%s,'Migration user','active')",
                  (user_id, str(user_id)))
        c.execute("insert into ops.rules(id,site_id,code,source_kind,threshold,severity,ack_s,enabled) "
                  "values (%s,%s,'MIG-RULE','connection','{}','high',60,true)", (rule_id, site_id))
        c.execute("insert into ops.alerts(id,site_id,rule_id,fingerprint,first_at,last_at,count,state,ack_due) "
                  "values (%s,%s,%s,'legacy',now(),now(),1,'open',now()+interval '1 minute')",
                  (alert_id, site_id, rule_id))
        c.execute("insert into ops.notifications(id,site_id,alert_id,purpose,channel,message) "
                  "values (%s,%s,%s,'alert','in_app','legacy')", (notification_id, site_id, alert_id))
        c.execute("insert into ops.receipts(id,site_id,notification_id,recipient_id,state) "
                  "values (%s,%s,%s,%s,'pending')", (receipt_id, site_id, notification_id, user_id))
        c.execute("insert into sys.endpoints(id,site_id,code,kind,secret_ref,storage_location,approval_id,state) "
                  "values (%s,%s,'MIG-ENDPOINT','iot','migration-ref','internal',%s,'active')",
                  (endpoint_id, site_id, uuid.uuid4()))
        c.execute("insert into iot.sources(id,site_id,endpoint_id,code,kind,period_s,grace_s,state) "
                  "values (%s,%s,%s,'legacy-feed','connection',60,10,'active')",
                  (source_id, site_id, endpoint_id))
        c.execute("insert into report.definitions(id,code,revision,title,formula,unit) "
                  "values (%s,'legacy-report',1,'Legacy','{}','items')", (definition_id,))
        c.execute("insert into report.jobs(id,definition_id,creator_id,filters,as_of,state,expires_at) "
                  "values (%s,%s,%s,%s::jsonb,now(),'ready',now()+interval '1 day')",
                  (job_id, definition_id, user_id, '{"from_day":"2026-01-01","to_day":"2026-01-31"}'))
        c.execute("insert into report.job_sites(id,site_id,job_id,policy_ver,coverage) values (%s,%s,%s,1,'complete')",
                  (job_site_id, site_id, job_id))
        c.execute("set session_replication_role=origin")

    upgrade = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=root, env=env,
        capture_output=True, text=True,
    )
    assert upgrade.returncode == 0, upgrade.stderr[-2000:]
    with psycopg.connect(uri) as c:
        source = c.execute("select name, insert_seq from iot.sources where id=%s", (source_id,)).fetchone()
        recipients = c.execute("select recipient_id from ops.rule_recipients where site_id=%s and rule_id=%s",
                               (site_id, rule_id)).fetchall()
        job = c.execute("select site_id, state, insert_seq from report.jobs where id=%s", (job_id,)).fetchone()
    assert source[0] == "legacy-feed"
    assert source[1] > 0
    assert recipients == [(user_id,)]
    assert job[0] == site_id
    assert job[1] == "legacy_unavailable"
    assert job[2] > 0


def test_operations_migration_reports_legacy_alert_check_violation(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path
    import uuid

    pgserver = pytest.importorskip("pgserver")
    server = pgserver.get_server(tmp_path / "legacy_bad_operations", cleanup_mode="stop")
    uri = server.get_uri()
    root = Path(__file__).resolve().parents[3]
    env = {
        **os.environ,
        "VCLEAN_DATABASE_URL": uri.replace("postgresql://", "postgresql+psycopg://"),
        "VCLEAN_SKIP_EXTENSIONS": "1",
    }
    migration = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "0007"], cwd=root, env=env,
        capture_output=True, text=True,
    )
    assert migration.returncode == 0, migration.stderr[-2000:]

    with psycopg.connect(uri) as c:
        c.execute("set session_replication_role=replica")
        c.execute("insert into ops.alerts(site_id,rule_id,fingerprint,first_at,last_at,count,state,ack_due) "
                  "values (%s,%s,'bad-count',now(),now(),0,'open',now()+interval '1 minute')",
                  (uuid.uuid4(), uuid.uuid4()))
        c.execute("set session_replication_role=origin")

    upgrade = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=root, env=env,
        capture_output=True, text=True,
    )
    assert upgrade.returncode != 0
    assert "0008 operations migration: existing ops.alerts violate ck_ops_alert_state" in upgrade.stderr

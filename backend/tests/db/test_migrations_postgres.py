"""Chạy migration thật trên PostgreSQL tạm (pgserver). Bỏ qua nếu không có pgserver/psycopg."""
import pytest

psycopg = pytest.importorskip("psycopg")

SCHEMAS = "('clean','contract','fleet','iam','iot','mobile','ops','org','report','stock','sys')"


def one(conn, sql):
    return conn.execute(sql).fetchone()[0]


def test_head_revision_and_table_count(conn):
    assert one(conn, "select version_num from alembic_version") == "0007"
    n = one(conn, f"select count(*) from information_schema.tables where table_type='BASE TABLE' "
                  f"and table_schema in {SCHEMAS} and table_name <> 'telemetry_default'")
    # 0006 adds stock.minimums; 0007 adds resources reworks, obligation counts, and order tracking.
    assert n == 100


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
                     "ck_resources_reworks_completion", "ck_resources_reworks_review"}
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

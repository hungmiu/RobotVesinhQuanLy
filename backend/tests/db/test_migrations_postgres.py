"""Chạy migration thật trên PostgreSQL tạm (pgserver). Bỏ qua nếu không có pgserver/psycopg."""
import pytest

psycopg = pytest.importorskip("psycopg")

SCHEMAS = "('clean','contract','fleet','iam','iot','mobile','ops','org','report','stock','sys')"


def one(conn, sql):
    return conn.execute(sql).fetchone()[0]


def test_head_revision_and_table_count(conn):
    assert one(conn, "select version_num from alembic_version") == "0006"
    n = one(conn, f"select count(*) from information_schema.tables where table_type='BASE TABLE' "
                  f"and table_schema in {SCHEMAS} and table_name <> 'telemetry_default'")
    # 0006_inventory_repository adds stock.minimums to preserve one minimum per warehouse/material.
    assert n == 97


def test_every_check_and_column_actually_applied(conn):
    names = {r[0] for r in conn.execute("select conname from pg_constraint where conname like 'ck%'")}
    assert names == {"ck_approvals_maker_ne_reviewer", "ck_balances_nonnegative", "ck_consumptions_quantities",
                     "ck_consumptions_status", "ck_contracts_dates", "ck_counts_nonnegative", "ck_counts_state",
                     "ck_occurrences_due", "ck_settlement_accepted", "ck_sources_period",
                     "ck_transfers_quantities", "ck_transfers_receiver_confirmation",
                     "ck_transfers_sender_confirmation", "ck_zone_versions_area", "ck_minimums_nonnegative"}
    assert one(conn, "select count(*) from information_schema.columns where table_schema='fleet' "
                     "and table_name='models' and column_name='machine_type'") == 1
    assert one(conn, "select count(*) from information_schema.columns where table_schema='stock' "
                     "and table_name='documents' and column_name='machine_type'") == 1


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

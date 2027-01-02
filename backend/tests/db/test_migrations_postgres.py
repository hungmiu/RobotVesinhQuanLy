"""Chạy migration thật trên PostgreSQL tạm (pgserver). Bỏ qua nếu không có pgserver/psycopg."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from uuid import uuid4

import pytest

psycopg = pytest.importorskip("psycopg")

SCHEMAS = "('clean','contract','fleet','iam','iot','mobile','ops','org','report','stock','sys')"


def one(conn, sql):
    return conn.execute(sql).fetchone()[0]


def test_head_revision_and_table_count(conn):
    assert one(conn, "select version_num from alembic_version") == "0012"
    n = one(conn, f"select count(*) from information_schema.tables where table_type='BASE TABLE' "
                  f"and table_schema in {SCHEMAS} and table_name <> 'telemetry_default'")
    # 0006 stock.minimums; 0007 resources tables; 0008 ops.rule_recipients;
    # 0009 mobile repository tables; 0010 contract.term_sites; 0011 clean.order_people.
    assert n == 105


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
                     "ck_report_exports_site_scope", "ck_report_exports_snapshot_state",
                     "ck_field_checkpoint_window", "ck_field_checkins_scope", "ck_field_evidence_metadata", "ck_field_sync_result_object",
                     "ck_field_downloaded_assignments_values", "ck_field_assignment_activity_values",
                     "ck_contract_customers_values", "ck_contract_contracts_state", "ck_contract_terms_values",
                     "ck_contract_obligations_values", "ck_contract_occurrences_values",
                     "ck_contract_settlements_values", "ck_contract_settlement_lines_values",
                     "ck_contract_confirmations_values", "ck_clean_plans_values",
                     "ck_clean_orders_domain_values", "ck_clean_items_domain_values",
                     "ck_clean_order_people_role"}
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
    assert one(conn, "select count(*) from information_schema.columns where table_schema='clean' "
                     "and table_name='orders' and column_name in ('start_at','plan_id','pending_receiver_id',"
                     "'required_evidence','inspection_id','inspected_by','insert_seq')") == 7
    start_at_default = one(conn, "select column_default from information_schema.columns where table_schema='clean' "
                                "and table_name='orders' and column_name='start_at'")
    assert "now()" in start_at_default.lower()
    assert one(conn, "select count(*) from information_schema.tables where table_schema='ops' "
                     "and table_name='rule_recipients'") == 1
    assert one(conn, "select count(*) from information_schema.columns where table_schema='report' "
                     "and table_name='jobs' and column_name='site_id'") == 1
    assert one(conn, "select count(*) from information_schema.columns where table_schema='report' "
                     "and table_name='exports' and column_name in ('site_id','content','insert_seq')") == 3
    assert one(conn, "select count(*) from information_schema.columns where table_schema='ops' "
                     "and table_name='incidents' and column_name in ('requires_confirmation','confirmed_by_id','confirmed_at')") == 3
    assert one(conn, "select count(*) from information_schema.tables where table_schema='mobile' "
                     "and table_name in ('downloaded_assignments','assignment_activity')") == 2
    assert one(conn, "select count(*) from information_schema.columns where table_schema='mobile' "
                     "and table_name='checkins' and column_name in ('actor_user_id','device_id','received_at','insert_seq')") == 4
    assert one(conn, "select count(*) from information_schema.columns where table_schema='mobile' "
                     "and table_name='checkins' and column_name='decision' and column_default like '%approved%' ") == 1
    assert one(conn, "select count(*) from information_schema.columns where table_schema='mobile' "
                     "and table_name='evidence' and column_name in ('zone_id','digest','size_bytes','mime','idempotency_key','insert_seq')") == 6
    assert one(conn, "select count(*) from information_schema.columns where table_schema='mobile' "
                     "and table_name='sync_ops' and column_name in ('result','insert_seq')") == 2
    foreign_keys = {r[0] for r in conn.execute("select conname from pg_constraint where conname like 'fk_resources_%'")}
    assert {"fk_resources_assignments_obligation", "fk_resources_obligation_counts_obligation",
            "fk_resources_obligation_counts_run", "fk_resources_staff_now_device_id"} <= foreign_keys
    assert one(conn, "select count(*) from information_schema.tables where table_schema='contract' "
                     "and table_name='term_sites'") == 1
    assert one(conn, "select count(*) from information_schema.columns where table_schema='contract' "
                     "and table_name='settlements' and column_name in "
                     "('maker_id','submitted_by_id','reopened_by_id','reopen_reason','last_edited_by_id','insert_seq')") == 6
    assert one(conn, "select count(*) from information_schema.columns where table_schema='contract' "
                     "and table_name='obligations' and column_name in ('maker_id','approved_by_id','state','insert_seq')") == 4


def test_contract_migration_backfills_scope_approval_and_insert_order(tmp_path):
    import os
    import subprocess
    import sys
    import uuid
    from pathlib import Path

    pgserver = pytest.importorskip("pgserver")
    server = pgserver.get_server(tmp_path / "contract_backfill", cleanup_mode="stop")
    uri = server.get_uri()
    root = Path(__file__).resolve().parents[3]
    env = {
        **os.environ,
        "VCLEAN_DATABASE_URL": uri.replace("postgresql://", "postgresql+psycopg://"),
        "VCLEAN_SKIP_EXTENSIONS": "1",
    }
    before = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "0009"], cwd=root, env=env,
        capture_output=True, text=True,
    )
    assert before.returncode == 0, before.stderr[-2000:]

    org_id, group_id, site_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    maker_id, reviewer_id = uuid.uuid4(), uuid.uuid4()
    file_id, building_id, floor_id, zone_id, zone_ver_id = (uuid.uuid4() for _ in range(5))
    service_id, customer_old_id, customer_new_id = (uuid.uuid4() for _ in range(3))
    contract_id, term_id, approval_id, obligation_id = (uuid.uuid4() for _ in range(4))
    with psycopg.connect(uri) as c:
        c.execute(
            "insert into org.organizations(id,code,name) values (%s,'CONTRACT-MIG','Contract migration')",
            (org_id,),
        )
        c.execute("insert into org.site_groups(id,org_id,code,name) values (%s,%s,'MIG-G','Migration')",
                  (group_id, org_id))
        c.execute("insert into org.sites(id,group_id,code,name,timezone,active) "
                  "values (%s,%s,'CONTRACT-MIG-S','Migration site','UTC',true)", (site_id, group_id))
        for user_id, subject in ((maker_id, "maker"), (reviewer_id, "reviewer")):
            c.execute("insert into iam.users(id,issuer,subject,display_name,state) "
                      "values (%s,'contract-migration',%s,%s,'active')", (user_id, subject, subject))
        c.execute("insert into sys.files(id,org_id,site_id,object_key,mime,size_bytes,digest,state,purpose) "
                  "values (%s,%s,%s,'contract-migration-file','application/pdf',12,%s,'ready','contract')",
                  (file_id, org_id, site_id, "b" * 64))
        c.execute("insert into org.buildings(id,site_id,code,name) values (%s,%s,'MIG-B','Migration')",
                  (building_id, site_id))
        c.execute("insert into org.floors(id,site_id,building_id,code,level) "
                  "values (%s,%s,%s,'MIG-F',1)", (floor_id, site_id, building_id))
        c.execute("insert into org.zones(id,site_id,building_id,floor_id,code) "
                  "values (%s,%s,%s,%s,'MIG-Z')", (zone_id, site_id, building_id, floor_id))
        c.execute("insert into org.zone_versions(id,site_id,zone_id,name,area_m2,surface,hours,valid) "
                  "values (%s,%s,%s,'Migration zone',10,'tile','{}','[2026-01-01,infinity)'::tstzrange)",
                  (zone_ver_id, site_id, zone_id))
        c.execute("insert into clean.services(id,org_id,code,name,method,evidence_rule) "
                  "values (%s,%s,'MIG-SERVICE','Migration service','manual','{}')", (service_id, org_id))
        c.execute("insert into contract.customers(id,org_id,code,name,created_at) "
                  "values (%s,%s,'MIG-OLD','Old customer','2026-01-01'),(%s,%s,'MIG-NEW','New customer','2026-02-01')",
                  (customer_old_id, org_id, customer_new_id, org_id))
        c.execute("insert into contract.contracts(id,customer_id,code,start,\"end\",state) "
                  "values (%s,%s,'MIG-CONTRACT','2026-01-01','2026-12-31','active')",
                  (contract_id, customer_old_id))
        c.execute("insert into contract.contract_sites(site_id,contract_id) values (%s,%s)", (site_id, contract_id))
        c.execute("insert into contract.terms(id,contract_id,revision,valid,file_id,state) "
                  "values (%s,%s,1,'[2026-01-01,2027-01-01)'::tstzrange,%s,'approved')",
                  (term_id, contract_id, file_id))
        c.execute("insert into iam.approvals(id,site_id,kind,target_type,target_id,revision,maker_id,reviewer_id,decision,decided_at) "
                  "values (%s,%s,'contract_obligation','obligation',%s,1,%s,%s,'approved',now())",
                  (approval_id, site_id, obligation_id, maker_id, reviewer_id))
        c.execute("insert into contract.obligations(id,site_id,term_id,zone_ver_id,service_id,code,unit,qty,cadence,criteria,approval_id) "
                  "values (%s,%s,%s,%s,%s,'MIG-OBLIGATION','m2',10,'{}','{}',%s)",
                  (obligation_id, site_id, term_id, zone_ver_id, service_id, approval_id))

    upgraded = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=root, env=env,
        capture_output=True, text=True,
    )
    assert upgraded.returncode == 0, upgraded.stderr[-2000:]
    with psycopg.connect(uri) as c:
        customer_order = c.execute("select code from contract.customers order by insert_seq").fetchall()
        contract_row = c.execute("select org_id from contract.contracts where id=%s", (contract_id,)).fetchone()
        site_org = c.execute("select org_id from contract.contract_sites where site_id=%s and contract_id=%s",
                             (site_id, contract_id)).fetchone()
        obligation_row = c.execute("select maker_id,approved_by_id,state from contract.obligations where id=%s",
                                   (obligation_id,)).fetchone()
        term_site = c.execute("select site_id from contract.term_sites where term_id=%s", (term_id,)).fetchone()
    assert customer_order == [("MIG-OLD",), ("MIG-NEW",)]
    assert contract_row == (org_id,)
    assert site_org == (org_id,)
    assert obligation_row == (maker_id, reviewer_id, "approved")
    assert term_site == (site_id,)

    downgraded = subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "0009"], cwd=root, env=env,
        capture_output=True, text=True,
    )
    assert downgraded.returncode == 0, downgraded.stderr[-2000:]
    with psycopg.connect(uri) as c:
        assert c.execute("select to_regclass('contract.term_sites')").fetchone() == (None,)
        assert c.execute("select id,code,name from contract.customers where id=%s", (customer_old_id,)).fetchone() == (
            customer_old_id, "MIG-OLD", "Old customer",
        )
        assert c.execute("select id,contract_id from contract.terms where id=%s", (term_id,)).fetchone() == (
            term_id, contract_id,
        )
        assert c.execute("select id,term_id from contract.obligations where id=%s", (obligation_id,)).fetchone() == (
            obligation_id, term_id,
        )

    upgraded_again = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=root, env=env,
        capture_output=True, text=True,
    )
    assert upgraded_again.returncode == 0, upgraded_again.stderr[-2000:]
    with psycopg.connect(uri) as c:
        assert c.execute("select site_id from contract.term_sites where term_id=%s", (term_id,)).fetchone() == (
            site_id,
        )
        assert c.execute("select id,code,name from contract.customers where id=%s", (customer_old_id,)).fetchone() == (
            customer_old_id, "MIG-OLD", "Old customer",
        )


@pytest.mark.parametrize(
    ("case", "marker", "message"),
    [
        (
            "customer",
            "existing contract.customers have blank code/name",
            "existing contract.customers have blank code/name",
        ),
        (
            "term_actor",
            "existing contract.terms contain invalid maker_id/approved_by_id values",
            "existing contract.terms contain invalid maker_id/approved_by_id values",
        ),
        (
            "obligation_scope",
            "existing obligations have a site/term pair missing from backfilled contract.term_sites",
            "existing obligations have a site/term pair missing from backfilled contract.term_sites",
        ),
    ],
)
def test_contract_migration_prechecks_explain_legacy_data_violations(conn, case, marker, message):
    migration_path = Path(__file__).resolve().parents[3] / "db" / "migrations" / "versions" / "0010_contracts_repository.py"
    spec = spec_from_file_location("contracts_0010_precheck_test", migration_path)
    migration = module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(migration)
    precheck = next(statement for statement in migration.statements() if marker in statement)

    with pytest.raises(RuntimeError, match="rollback precheck fixture"):
        with conn.transaction():
            conn.execute("SET LOCAL session_replication_role = 'replica'")
            if case == "customer":
                conn.execute("ALTER TABLE contract.customers DROP CONSTRAINT ck_contract_customers_values")
                conn.execute(
                    "INSERT INTO contract.customers(id,org_id,code,name) VALUES (%s,%s,'','   ')",
                    (uuid4(), uuid4()),
                )
            elif case == "term_actor":
                conn.execute("ALTER TABLE contract.terms DROP CONSTRAINT fk_contract_terms_maker")
                conn.execute("ALTER TABLE contract.terms DROP CONSTRAINT fk_contract_terms_approver")
                conn.execute("ALTER TABLE contract.terms DROP CONSTRAINT ck_contract_terms_values")
                conn.execute(
                    "INSERT INTO contract.terms(id,contract_id,revision,valid,file_id,state,maker_id,approved_by_id) "
                    "VALUES (%s,%s,1,'[2026-01-01,2027-01-01)'::tstzrange,%s,'approved',%s,%s)",
                    (uuid4(), uuid4(), uuid4(), uuid4(), uuid4()),
                )
            else:
                site_id, term_id, approval_id, maker_id = uuid4(), uuid4(), uuid4(), uuid4()
                conn.execute(
                    "INSERT INTO iam.approvals(id,site_id,kind,target_type,target_id,revision,maker_id,decision) "
                    "VALUES (%s,%s,'precheck-test','obligation',%s,1,%s,'pending')",
                    (approval_id, site_id, uuid4(), maker_id),
                )
                conn.execute(
                    "INSERT INTO contract.obligations(id,site_id,term_id,zone_ver_id,service_id,code,unit,qty,"
                    "cadence,criteria,approval_id,maker_id,state) "
                    "VALUES (%s,%s,%s,%s,%s,'PRECHECK','m2',1,'{}','{}',%s,%s,'draft')",
                    (uuid4(), site_id, term_id, uuid4(), uuid4(), approval_id, maker_id),
                )

            try:
                with conn.transaction():
                    conn.execute(precheck)
            except psycopg.Error as error:
                assert message in str(error)
            else:
                pytest.fail(f"migration precheck accepted invalid {case} data")
            raise RuntimeError("rollback precheck fixture")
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


def test_field_migration_backfills_legacy_evidence_metadata(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path
    import uuid

    pgserver = pytest.importorskip("pgserver")
    server = pgserver.get_server(tmp_path / "legacy_field", cleanup_mode="stop")
    uri = server.get_uri()
    root = Path(__file__).resolve().parents[3]
    env = {
        **os.environ,
        "VCLEAN_DATABASE_URL": uri.replace("postgresql://", "postgresql+psycopg://"),
        "VCLEAN_SKIP_EXTENSIONS": "1",
    }
    migration = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "0008"], cwd=root, env=env,
        capture_output=True, text=True,
    )
    assert migration.returncode == 0, migration.stderr[-2000:]

    site_id, group_id, user_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    building_id, floor_id, zone_id, zone_ver_id = (uuid.uuid4() for _ in range(4))
    order_id, item_id, assignment_id, file_id, evidence_id = (uuid.uuid4() for _ in range(5))
    digest = "a" * 64
    with psycopg.connect(uri) as c:
        c.execute("set session_replication_role=replica")
        c.execute("insert into org.sites(id,group_id,code,name,timezone,active) values (%s,%s,'FIELD-MIG-S','Field migration','UTC',true)",
                  (site_id, group_id))
        c.execute("insert into iam.users(id,issuer,subject,display_name,state) values (%s,'field-migration',%s,'Field migration user','active')",
                  (user_id, str(user_id)))
        c.execute("insert into org.buildings(id,site_id,code,name) values (%s,%s,'FIELD-MIG-B','Field migration building')",
                  (building_id, site_id))
        c.execute("insert into org.floors(id,site_id,building_id,code,level) values (%s,%s,%s,'FIELD-MIG-F',1)",
                  (floor_id, site_id, building_id))
        c.execute("insert into org.zones(id,site_id,building_id,floor_id,code) values (%s,%s,%s,%s,'FIELD-MIG-Z')",
                  (zone_id, site_id, building_id, floor_id))
        c.execute("insert into org.zone_versions(id,site_id,zone_id,name,area_m2,surface,hours,valid) "
                  "values (%s,%s,%s,'Field migration zone',1,'tile','{}','[2020-01-01, infinity)'::tstzrange)",
                  (zone_ver_id, site_id, zone_id))
        c.execute("insert into clean.orders(id,site_id,code,zone_ver_id,source,priority,due_at,state,maker_id) "
                  "values (%s,%s,'FIELD-MIG-O',%s,'manual',1,now(),'open',%s)",
                  (order_id, site_id, zone_ver_id, user_id))
        c.execute("insert into clean.items(id,site_id,order_id,service_id,mandatory,qty,unit,state,progress) "
                  "values (%s,%s,%s,%s,true,1,'item','open',0)", (item_id, site_id, order_id, uuid.uuid4()))
        c.execute('insert into clean.assignments(id,site_id,item_id,owner_id,shift_id,"window",state,assigned_by_id) '
                  "values (%s,%s,%s,%s,%s,'[2020-01-01, infinity)'::tstzrange,'assigned',%s)",
                  (assignment_id, site_id, item_id, uuid.uuid4(), uuid.uuid4(), user_id))
        c.execute("insert into sys.files(id,org_id,site_id,object_key,mime,size_bytes,digest,state,purpose) "
                  "values (%s,%s,%s,'field-migration-file','image/jpeg',123,%s,'ready','mobile_evidence')",
                  (file_id, uuid.uuid4(), site_id, digest))
        c.execute("insert into mobile.evidence(id,site_id,assignment_id,file_id,kind,captured_at,uploaded_by_id,state) "
                  "values (%s,%s,%s,%s,'after',now(),%s,'ready')",
                  (evidence_id, site_id, assignment_id, file_id, user_id))
        c.execute("set session_replication_role=origin")

    upgrade = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=root, env=env,
        capture_output=True, text=True,
    )
    assert upgrade.returncode == 0, upgrade.stderr[-2000:]
    with psycopg.connect(uri) as c:
        row = c.execute(
            "select zone_id,digest,size_bytes,mime,idempotency_key,insert_seq "
            "from mobile.evidence where id=%s", (evidence_id,),
        ).fetchone()
    assert row == (zone_id, digest, 123, "image/jpeg", evidence_id, 1)


def test_field_migration_explains_unattributable_checkins(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path
    import uuid

    pgserver = pytest.importorskip("pgserver")
    server = pgserver.get_server(tmp_path / "legacy_field_checkin", cleanup_mode="stop")
    uri = server.get_uri()
    root = Path(__file__).resolve().parents[3]
    env = {
        **os.environ,
        "VCLEAN_DATABASE_URL": uri.replace("postgresql://", "postgresql+psycopg://"),
        "VCLEAN_SKIP_EXTENSIONS": "1",
    }
    migration = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "0008"], cwd=root, env=env,
        capture_output=True, text=True,
    )
    assert migration.returncode == 0, migration.stderr[-2000:]
    with psycopg.connect(uri) as c:
        c.execute("set session_replication_role=replica")
        c.execute("insert into mobile.checkins(site_id,assignment_id,method,at,decision) "
                  "values (%s,%s,'qr',now(),'pending')", (uuid.uuid4(), uuid.uuid4()))
        c.execute("set session_replication_role=origin")

    upgrade = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=root, env=env,
        capture_output=True, text=True,
    )
    assert upgrade.returncode != 0
    assert "0009 field migration: mobile.checkins contains legacy rows without verified actor/device attribution" in upgrade.stderr


def test_field_migration_explains_non_object_sync_results(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path
    import uuid

    pgserver = pytest.importorskip("pgserver")
    server = pgserver.get_server(tmp_path / "legacy_field_result", cleanup_mode="stop")
    uri = server.get_uri()
    root = Path(__file__).resolve().parents[3]
    env = {
        **os.environ,
        "VCLEAN_DATABASE_URL": uri.replace("postgresql://", "postgresql+psycopg://"),
        "VCLEAN_SKIP_EXTENSIONS": "1",
    }
    migration = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "0008"], cwd=root, env=env,
        capture_output=True, text=True,
    )
    assert migration.returncode == 0, migration.stderr[-2000:]
    with psycopg.connect(uri) as c:
        c.execute("set session_replication_role=replica")
        c.execute(
            "insert into mobile.sync_ops(site_id,actor_id,client_id,op_id,assignment_id,base_ver,kind,body_hash,"
            "happened_at,received_at,state,result) values (%s,%s,%s,%s,%s,1,'accept',%s,now(),now(),'accepted','[]'::jsonb)",
            (uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), "a" * 64),
        )
        c.execute("set session_replication_role=origin")

    upgrade = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=root, env=env,
        capture_output=True, text=True,
    )
    assert upgrade.returncode != 0
    assert "0009 field migration: existing mobile.sync_ops contain invalid versions, hashes, states, or non-object results" in upgrade.stderr


def test_cleaning_migration_downgrade_and_upgrade_round_trip(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path

    pgserver = pytest.importorskip("pgserver")
    server = pgserver.get_server(tmp_path / "cleaning_round_trip", cleanup_mode="stop")
    uri = server.get_uri()
    root = Path(__file__).resolve().parents[3]
    env = {
        **os.environ,
        "VCLEAN_DATABASE_URL": uri.replace("postgresql://", "postgresql+psycopg://"),
        "VCLEAN_SKIP_EXTENSIONS": "1",
    }
    base = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "0010"], cwd=root, env=env,
        capture_output=True, text=True,
    )
    assert base.returncode == 0, base.stderr[-2000:]
    upgraded = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=root, env=env,
        capture_output=True, text=True,
    )
    assert upgraded.returncode == 0, upgraded.stderr[-2000:]
    downgraded = subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "0010"], cwd=root, env=env,
        capture_output=True, text=True,
    )
    assert downgraded.returncode == 0, downgraded.stderr[-2000:]
    redone = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=root, env=env,
        capture_output=True, text=True,
    )
    assert redone.returncode == 0, redone.stderr[-2000:]

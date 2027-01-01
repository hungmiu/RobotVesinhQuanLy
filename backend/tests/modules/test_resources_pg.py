"""PostgreSQL contract and race tests for the resources repository."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import importlib.util
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest

psycopg = pytest.importorskip("psycopg")
from psycopg.errors import DeadlockDetected, ExclusionViolation, IntegrityError, LockNotAvailable, RaiseException
from psycopg.types.json import Jsonb

from app.core.pg import connect_from_dsn
from app.modules.resources.domain import (
    Assignment,
    Binding,
    BindingState,
    Employee,
    Maintenance,
    Placement,
    Position,
    Rework,
    ReworkState,
    ResourcesConflictError,
    ResourcesRuleError,
    Robot,
    RobotCommand,
    RobotModel,
    Roster,
    Run,
    Shift,
    WearableDevice,
)
from app.modules.resources.repository_pg import PgResourcesRepository
from app.modules.resources.service import ResourcesService, ResourcesUnavailableError


def _seed(pg_uri):
    ids = {name: uuid4() for name in (
        "org_a", "group_a", "site_a", "team_a", "user_a", "employee_a", "vendor_a", "model_a", "robot_a",
        "source_a", "device_a", "floor_a", "building_a", "item_a", "org_b", "group_b", "site_b", "team_b",
        "user_b", "employee_b", "vendor_b", "model_b", "robot_b", "source_b", "device_b", "floor_b",
        "building_b", "item_b", "obligation_a", "obligation_b", "role_a", "role_b", "approval_a", "approval_b", "grant_a", "grant_b",
    )}
    now = datetime.now(timezone.utc)
    with psycopg.connect(pg_uri) as conn:
        conn.execute("set session_replication_role = replica")
        for suffix in ("a", "b"):
            conn.execute("insert into org.organizations(id,code,name) values (%s,%s,%s)",
                         (ids[f"org_{suffix}"], f"org-{uuid4()}", f"Org {suffix}"))
            conn.execute("insert into org.site_groups(id,org_id,code,name) values (%s,%s,%s,%s)",
                         (ids[f"group_{suffix}"], ids[f"org_{suffix}"], f"group-{uuid4()}", f"Group {suffix}"))
            conn.execute("insert into org.sites(id,group_id,code,name,timezone,active) values (%s,%s,%s,%s,'UTC',true)",
                         (ids[f"site_{suffix}"], ids[f"group_{suffix}"], f"site-{uuid4()}", f"Site {suffix}"))
            conn.execute("insert into org.teams(id,site_id,code,name) values (%s,%s,%s,%s)",
                         (ids[f"team_{suffix}"], ids[f"site_{suffix}"], f"team-{uuid4()}", f"Team {suffix}"))
            conn.execute("insert into iam.users(id,issuer,subject,display_name,state) values (%s,'test',%s,%s,'active')",
                         (ids[f"user_{suffix}"], str(uuid4()), f"User {suffix}"))
            conn.execute("insert into fleet.employees(id,org_id,user_id,code,name,skills,state) values (%s,%s,%s,%s,%s,%s,'active')",
                         (ids[f"employee_{suffix}"], ids[f"org_{suffix}"], ids[f"user_{suffix}"], f"employee-{ids[f'employee_{suffix}']}",
                          f"Employee {suffix}", Jsonb(["cleaning"])))
            conn.execute("insert into fleet.vendors(id,code,name) values (%s,%s,%s)",
                         (ids[f"vendor_{suffix}"], f"vendor-{uuid4()}", f"Vendor {suffix}"))
            conn.execute("insert into fleet.models(id,vendor_id,code,machine_type,capabilities) values (%s,%s,%s,'scrubber',%s)",
                         (ids[f"model_{suffix}"], ids[f"vendor_{suffix}"], f"model-{ids[f'model_{suffix}']}", Jsonb(["wet_scrub"])))
            conn.execute("insert into fleet.robots(id,model_id,serial,asset_code,state) values (%s,%s,%s,%s,'ready')",
                         (ids[f"robot_{suffix}"], ids[f"model_{suffix}"], f"serial-{ids[f'robot_{suffix}']}", f"asset-{ids[f'robot_{suffix}']}"))
            conn.execute("insert into org.buildings(id,site_id,code,name) values (%s,%s,%s,%s)",
                         (ids[f"building_{suffix}"], ids[f"site_{suffix}"], f"building-{uuid4()}", f"Building {suffix}"))
            conn.execute("insert into org.floors(id,site_id,building_id,code,level) values (%s,%s,%s,%s,1)",
                         (ids[f"floor_{suffix}"], ids[f"site_{suffix}"], ids[f"building_{suffix}"], f"floor-{uuid4()}"))
            conn.execute("insert into sys.endpoints(id,site_id,code,kind,secret_ref,storage_location,approval_id,state) "
                         "values (%s,%s,%s,'wearable','secret-ref','local',%s,'active')",
                         (uuid4(), ids[f"site_{suffix}"], f"endpoint-{uuid4()}", ids[f"approval_{suffix}"]))
            endpoint_id = conn.execute("select id from sys.endpoints where site_id=%s order by created_at desc limit 1",
                                        (ids[f"site_{suffix}"],)).fetchone()[0]
            conn.execute("insert into iot.sources(id,site_id,endpoint_id,code,kind,period_s,grace_s,state) "
                         "values (%s,%s,%s,%s,'wearable',10,30,'active')",
                         (ids[f"source_{suffix}"], ids[f"site_{suffix}"], endpoint_id, f"source-{uuid4()}"))
            conn.execute("insert into iot.devices(id,org_id,serial,kind,state) values (%s,%s,%s,'wristband','ready')",
                         (ids[f"device_{suffix}"], ids[f"org_{suffix}"], f"device-{suffix}"))
            conn.execute("insert into clean.items(id,site_id,order_id,service_id,mandatory,qty,unit,state,progress) "
                         "values (%s,%s,%s,%s,true,1,'task','assigned',0)",
                         (ids[f"item_{suffix}"], ids[f"site_{suffix}"], uuid4(), uuid4()))
            conn.execute("insert into contract.obligations(id,site_id,term_id,zone_ver_id,service_id,code,unit,qty,cadence,criteria,approval_id) "
                         "values (%s,%s,%s,%s,%s,%s,'m2',1,%s,%s,%s)",
                         (ids[f"obligation_{suffix}"], ids[f"site_{suffix}"], uuid4(), uuid4(), uuid4(),
                          f"obligation-{suffix}", Jsonb({"frequency": "daily"}), Jsonb({"threshold": 1}), ids[f"approval_{suffix}"]))
            conn.execute("insert into iam.grants(id,site_id,user_id,role_id,valid,approval_id,state,policy_ver) "
                         "values (%s,%s,%s,%s,tstzrange(%s,%s,'[)'),%s,'active',1)",
                         (ids[f"grant_{suffix}"], ids[f"site_{suffix}"], ids[f"user_{suffix}"], ids[f"role_{suffix}"],
                          now - timedelta(days=1), now + timedelta(days=1), ids[f"approval_{suffix}"]))
        conn.execute("set session_replication_role = origin")
    return ids, now


@pytest.fixture
def resources_pg(pg_uri):
    ids, now = _seed(pg_uri)
    repo = PgResourcesRepository(connect_from_dsn(pg_uri))
    employees = {
        suffix: Employee(ids[f"employee_{suffix}"], ids[f"org_{suffix}"], f"employee-{ids[f'employee_{suffix}']}", f"Employee {suffix}",
                         frozenset({"cleaning"}), user_id=ids[f"user_{suffix}"])
        for suffix in ("a", "b")
    }
    models = {
        suffix: RobotModel(ids[f"model_{suffix}"], ids[f"vendor_{suffix}"], f"model-{ids[f'model_{suffix}']}", "scrubber", frozenset({"wet_scrub"}))
        for suffix in ("a", "b")
    }
    robots = {suffix: Robot(ids[f"robot_{suffix}"], ids[f"model_{suffix}"], f"serial-{ids[f'robot_{suffix}']}", f"asset-{ids[f'robot_{suffix}']}")
              for suffix in ("a", "b")}
    placements = {}
    shifts = {}
    for suffix in ("a", "b"):
        placements[suffix] = Placement(uuid4(), ids[f"site_{suffix}"], ids[f"robot_{suffix}"], f"local-{suffix}",
                                       f"vendor-ref-{suffix}", now - timedelta(days=1))
        shifts[suffix] = Shift(uuid4(), ids[f"site_{suffix}"], now - timedelta(minutes=20), now + timedelta(hours=3))
        repo.put_placement(placements[suffix])
        repo.put_shift(shifts[suffix])
        repo.put_roster(Roster(uuid4(), ids[f"site_{suffix}"], ids[f"employee_{suffix}"], shifts[suffix].id,
                               shifts[suffix].start_at, shifts[suffix].end_at))
    assignments = {}
    for suffix in ("a", "b"):
        assignments[suffix] = Assignment(uuid4(), ids[f"site_{suffix}"], ids[f"item_{suffix}"],
                                          ids[f"employee_{suffix}"], ids[f"robot_{suffix}"], shifts[suffix].id,
                                          shifts[suffix].start_at, shifts[suffix].end_at, "cleaning", "wet_scrub",
                                          ids[f"user_{suffix}"], ids[f"obligation_{suffix}"])
        repo.put_assignment(assignments[suffix])
        repo.put_device(WearableDevice(ids[f"device_{suffix}"], ids[f"org_{suffix}"], f"device-{suffix}"))
    return repo, ids, now, employees, models, robots, placements, shifts, assignments


def _capture(call):
    try:
        call()
    except Exception as exc:  # return concurrent outcomes without hiding exceptions from assertions
        return exc
    return None


def _migration_precheck_sql():
    migration_path = Path(__file__).resolve().parents[3] / "db" / "migrations" / "versions" / "0007_resources_repository.py"
    spec = importlib.util.spec_from_file_location("resources_0007_precheck", migration_path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return next(statement for statement in migration.statements() if statement.startswith("DO $$"))


@pytest.mark.parametrize(("database_error", "business_error"), [
    (ExclusionViolation("excluded range"), ResourcesConflictError),
    (IntegrityError("integrity failure"), ResourcesRuleError),
    (RaiseException("raised constraint"), ResourcesRuleError),
])
def test_pg_resources_maps_integrity_errors_to_business_errors(database_error, business_error):
    with pytest.raises(business_error):
        PgResourcesRepository._raise_business_error(database_error)


def test_pg_resources_maps_lock_not_available_to_retryable_unavailable():
    with pytest.raises(ResourcesUnavailableError) as error:
        PgResourcesRepository._raise_business_error(LockNotAvailable("locked"))
    assert error.value.retryable is True


def test_pg_resources_maps_deadlock_to_retryable_unavailable():
    with pytest.raises(ResourcesUnavailableError) as error:
        PgResourcesRepository._raise_business_error(DeadlockDetected("deadlock"))
    assert error.value.retryable is True


def test_pg_resources_site_scoped_reads_and_insert_order(resources_pg):
    repo, ids, now, employees, models, robots, placements, shifts, assignments = resources_pg
    site_a, site_b = ids["site_a"], ids["site_b"]
    assert repo.list_employees(ids["org_a"]) == [employees["a"]]
    assert repo.get_employee_by_code(ids["org_b"], employees["a"].code) is None
    assert repo.get_employee_by_code(ids["org_a"], employees["a"].code) == employees["a"]
    assert repo.get_employee(employees["a"].id, ids["org_b"]) is None
    assert repo.get_employee(employees["a"].id, ids["org_a"]) == employees["a"]
    assert repo.get_model(models["a"].id) == models["a"]
    assert repo.get_robot(robots["a"].id, site_b) is None
    assert repo.get_robot(robots["a"].id, site_a) == robots["a"]
    unplaced_model = RobotModel(uuid4(), models["a"].vendor_id, f"unplaced-{uuid4()}", "scrubber", frozenset())
    repo.put_model(unplaced_model)
    model_ids = {row.id for row in repo.list_models()}
    assert {models["a"].id, models["b"].id, unplaced_model.id} <= model_ids
    assert repo.get_model(unplaced_model.id) == unplaced_model
    assert [row.id for row in repo.list_robots(site_a)] == [robots["a"].id]
    assert repo.get_robot_by_serial(robots["a"].serial, site_b) is None
    assert repo.get_robot_by_asset_code(robots["a"].asset_code, site_b) is None
    assert repo.get_shift(shifts["a"].id, site_b) is None
    assert [row.id for row in repo.list_shifts(site_a)] == [shifts["a"].id]
    assert repo.get_device(ids["device_a"], ids["org_b"]) is None
    assert [row.id for row in repo.list_devices(ids["org_a"])] == [ids["device_a"]]
    assert repo.get_placement(placements["a"].id, site_b) is None
    assert repo.get_assignment(site_b, assignments["a"].id) is None
    assert repo.get_assignment(site_a, assignments["a"].id) == assignments["a"]
    assert repo.list_assignments(site_a) == [assignments["a"]]
    assert repo.list_all_assignments(site_b) == [assignments["b"]]
    assert [row.id for row in repo.list_placements(site_a)] == [placements["a"].id]
    assert repo.list_all_placements(site_b) == [placements["b"]]
    assert len(repo.list_rosters(site_a)) == 1
    assert len(repo.list_rosters(site_b)) == 1
    assert repo.list_runs(site_b) == []
    assert repo.get_rework(site_b, uuid4()) is None
    assert repo.get_maintenance(site_b, uuid4()) is None
    assert repo.get_binding(site_b, uuid4()) is None
    assert repo.get_command(site_b, uuid4()) is None

    binding = Binding(uuid4(), site_a, ids["device_a"], ids["employee_a"], shifts["a"].id,
                      now - timedelta(minutes=2), now + timedelta(hours=1), ids["user_a"])
    repo.put_binding(binding)
    assert repo.get_binding(site_a, binding.id) == binding
    assert [row.id for row in repo.list_bindings(site_a)] == [binding.id]
    position = Position(uuid4(), site_a, binding.id, ids["employee_a"], ids["device_a"], ids["floor_a"], None,
                        None, True, "floor", now, now, now + timedelta(minutes=1))
    repo.put_position(position)
    with repo._connect() as conn:
        original_order = conn.execute(
            "select insert_seq from fleet.resource_order where table_name='staff_now' and row_id=%s", (position.id,),
        ).fetchone()[0]
    updated_position = replace(
        position, id=uuid4(), measured_at=now + timedelta(seconds=1), received_at=now + timedelta(seconds=1),
        expires_at=now + timedelta(minutes=2),
    )
    repo.put_position(updated_position)
    with repo._connect() as conn:
        updated_order = conn.execute(
            "select insert_seq from fleet.resource_order where table_name='staff_now' and row_id=%s", (updated_position.id,),
        ).fetchone()[0]
        order_rows = conn.execute(
            "select count(*) from fleet.resource_order where table_name='staff_now' and row_id in (%s,%s)",
            (position.id, updated_position.id),
        ).fetchone()[0]
    assert updated_order == original_order
    assert order_rows == 1
    assert repo.get_position(ids["employee_a"], site_b) is None
    assert repo.list_positions(site_b) == []
    assert repo.list_positions(site_a) == [updated_position]
    repo.delete_position(ids["employee_a"], site_b)
    assert repo.get_position(ids["employee_a"], site_a) == updated_position
    repo.delete_position(ids["employee_a"], site_a)
    with repo._connect() as conn:
        assert conn.execute(
            "select count(*) from fleet.resource_order where table_name='staff_now' and row_id=%s", (updated_position.id,),
        ).fetchone()[0] == 0
    assert repo.get_binding(site_b, binding.id) is None

    command = RobotCommand(uuid4(), site_a, assignments["a"].id, placements["a"].id, ids["user_a"],
                           uuid4(), "start", "queued")
    repo.put_command(command)
    with pytest.raises(RuntimeError, match="active repository transaction"):
        repo.get_command_for_update(site_b, command.request_id)
    with repo.transaction():
        assert repo.get_command_for_update(site_b, command.request_id) is None
    assert repo.get_command(site_a, command.request_id) == command

    first = Maintenance(uuid4(), site_a, placements["a"].id, employees["a"].id, "first", state="closed")
    second = Maintenance(uuid4(), site_a, placements["a"].id, employees["a"].id, "second", state="closed")
    repo.put_maintenance(first)
    repo.put_maintenance(second)
    assert [row.id for row in repo.list_maintenance(site_a)][-2:] == [first.id, second.id]

    rework = Rework(uuid4(), site_a, assignments["a"].id, "corner", "missed", ids["user_a"])
    repo.put_rework(rework)
    assert repo.get_rework(site_a, rework.id) == rework
    assert repo.get_rework(site_b, rework.id) is None
    assert repo.list_reworks(site_b) == []


@pytest.mark.parametrize("method_name", [
    "employee", "robot", "robots", "robot_serial", "robot_asset", "shift", "shifts",
    "device", "devices", "position", "positions", "placement", "run",
])
def test_pg_resources_reads_fail_closed_for_wrong_scope(method_name, resources_pg):
    repo, ids, now, employees, _, robots, placements, shifts, _ = resources_pg
    unknown_site = uuid4()
    unknown_org = uuid4()
    binding = Binding(uuid4(), ids["site_a"], ids["device_a"], ids["employee_a"], shifts["a"].id,
                      now - timedelta(minutes=1), now + timedelta(minutes=10), ids["user_a"])
    repo.put_binding(binding)
    position = Position(uuid4(), ids["site_a"], binding.id, ids["employee_a"], ids["device_a"], ids["floor_a"],
                        None, None, True, "floor", now, now, now + timedelta(minutes=1))
    repo.put_position(position)
    run = Run(uuid4(), ids["site_a"], placements["a"].id, ids["source_a"], f"scope-{uuid4()}", now,
              now + timedelta(minutes=1), "complete", Decimal("1"), Decimal("1"), False)
    repo.put_run(run)
    calls = {
        "employee": lambda: repo.get_employee(employees["a"].id, unknown_org),
        "robot": lambda: repo.get_robot(robots["a"].id, unknown_site),
        "robots": lambda: repo.list_robots(unknown_site),
        "robot_serial": lambda: repo.get_robot_by_serial(robots["a"].serial, unknown_site),
        "robot_asset": lambda: repo.get_robot_by_asset_code(robots["a"].asset_code, unknown_site),
        "shift": lambda: repo.get_shift(shifts["a"].id, unknown_site),
        "shifts": lambda: repo.list_shifts(unknown_site),
        "device": lambda: repo.get_device(ids["device_a"], unknown_org),
        "devices": lambda: repo.list_devices(unknown_org),
        "position": lambda: repo.get_position(ids["employee_a"], unknown_site),
        "positions": lambda: repo.list_positions(unknown_site),
        "placement": lambda: repo.get_placement(placements["a"].id, unknown_site),
        "run": lambda: repo.find_run(placements["a"].id, ids["source_a"], run.external_run, ids["site_b"]),
    }
    expected = [] if method_name in {"robots", "shifts", "devices", "positions"} else None
    assert calls[method_name]() == expected


def test_pg_resources_scope_arguments_are_required(resources_pg):
    repo, ids, _, employees, _, robots, _, _, _ = resources_pg
    with pytest.raises(TypeError):
        repo.get_employee(employees["a"].id)
    with pytest.raises(TypeError):
        repo.get_robot(robots["a"].id)
    with pytest.raises(TypeError):
        repo.get_robot_by_serial(robots["a"].serial)
    with pytest.raises(TypeError):
        repo.get_device(ids["device_a"])


def test_pg_resources_site_scoped_upserts_reject_foreign_site_ids(resources_pg):
    repo, ids, now, employees, _, _, placements, shifts, assignments = resources_pg
    site_a, site_b = ids["site_a"], ids["site_b"]
    roster = repo.list_rosters(site_a)[0]
    run = Run(uuid4(), site_a, placements["a"].id, ids["source_a"], f"scope-{uuid4()}", now,
              now + timedelta(minutes=1), "complete", Decimal("1"), Decimal("1"), False, assignments["a"].id)
    rework = Rework(uuid4(), site_a, assignments["a"].id, "edge", "missed", ids["user_a"])
    maintenance = Maintenance(uuid4(), site_a, placements["a"].id, employees["a"].id, "check")
    binding = Binding(uuid4(), site_a, ids["device_a"], employees["a"].id, shifts["a"].id,
                      now, now + timedelta(hours=1), ids["user_a"])
    position = Position(uuid4(), site_a, uuid4(), employees["a"].id, ids["device_a"], ids["floor_a"], None,
                        None, False, "floor", now, now, now + timedelta(minutes=1))
    command = RobotCommand(uuid4(), site_a, assignments["a"].id, placements["a"].id, ids["user_a"],
                           uuid4(), "pause", "queued")
    foreign_site_writes = (
        lambda: repo.put_placement(replace(placements["a"], site_id=site_b)),
        lambda: repo.put_shift(replace(shifts["a"], site_id=site_b)),
        lambda: repo.put_roster(replace(roster, site_id=site_b)),
        lambda: repo.put_assignment(replace(assignments["a"], site_id=site_b)),
        lambda: repo.put_run(replace(run, site_id=site_b)),
        lambda: repo.put_rework(replace(rework, site_id=site_b)),
        lambda: repo.put_maintenance(replace(maintenance, site_id=site_b)),
        lambda: repo.put_binding(replace(binding, site_id=site_b)),
        lambda: repo.put_position(replace(position, site_id=site_b)),
        lambda: repo.put_command(replace(command, site_id=site_b)),
        lambda: repo.put_device(WearableDevice(ids["device_a"], ids["org_b"], "moved-device")),
        lambda: repo.put_employee(replace(employees["a"], org_id=ids["org_b"])),
        lambda: repo.put_assignment(replace(assignments["a"], robot_id=ids["robot_b"])),
        lambda: repo.put_assignment(replace(assignments["a"], item_id=ids["item_b"])),
        lambda: repo.put_roster(replace(roster, shift_id=shifts["b"].id)),
    )
    for write in foreign_site_writes:
        error = _capture(write)
        assert isinstance(error, ResourcesRuleError)
        assert "insert into" not in str(error).lower()
    assert repo.get_placement(placements["a"].id, site_a) == placements["a"]
    assert repo.get_assignment(site_a, assignments["a"].id) == assignments["a"]


def test_pg_resources_run_idempotency_numeric_and_obligation_race(resources_pg):
    repo, ids, now, employees, _, _, placements, shifts, assignments = resources_pg
    service = ResourcesService(repo)
    assignment = assignments["a"]
    barrier = Barrier(2)

    def record(external_id):
        barrier.wait(timeout=5)
        return service.record_run(
            ids["site_a"], placements["a"].id, ids["source_a"], external_id,
            now, now + timedelta(minutes=10), "complete", Decimal("12.5000"), Decimal("10"), False,
            actor_id=employees["a"].user_id, assignment_id=assignment.id,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = list(pool.map(record, (f"race-{uuid4()}", f"race-{uuid4()}")))
    assert sum(row.obligation_recorded for row in rows) == 1
    assert sum(row.obligation_recorded for row in repo.list_runs(ids["site_a"])) == 1

    duplicate = service.record_run(
        ids["site_a"], placements["a"].id, rows[0].source_id, rows[0].external_run,
        now, now + timedelta(minutes=11), "complete", Decimal("13.0000"), Decimal("11"), False,
        actor_id=employees["a"].user_id, assignment_id=assignment.id,
    )
    assert duplicate.id == rows[0].id
    assert duplicate.minutes == Decimal("11.0000")
    assert repo.find_run(placements["a"].id, rows[0].source_id, rows[0].external_run, ids["site_b"]) is None
    assert repo.list_runs(ids["site_b"]) == []
    assert repo.get_counted_obligation(ids["site_b"], assignments["a"].obligation_id) is None

    with pytest.raises(ResourcesRuleError, match=r"numeric\(18,4\)"):
        repo.put_run(Run(uuid4(), ids["site_a"], placements["a"].id, ids["source_a"], "bad-scale", now,
                         None, "running", Decimal("1.00001"), None, False))
    counted_id = repo.get_counted_obligation(ids["site_a"], assignment.obligation_id)
    counted = next(row for row in repo.list_runs(ids["site_a"]) if row.id == counted_id)
    demoted = service.record_run(
        ids["site_a"], counted.placement_id, counted.source_id, counted.external_run, counted.start_at,
        counted.end_at, "failed", counted.area_m2, counted.minutes, counted.warning,
        actor_id=employees["a"].user_id, assignment_id=assignment.id,
    )
    assert demoted.obligation_recorded is False
    assert repo.get_counted_obligation(ids["site_a"], assignment.obligation_id) is None


def test_pg_resources_same_run_key_race_returns_existing_or_conflict(resources_pg):
    repo, ids, now, employees, _, _, placements, _, assignments = resources_pg
    service = ResourcesService(repo)
    external_run = f"same-key-{uuid4()}"
    barrier = Barrier(2)

    def record(area):
        barrier.wait(timeout=5)
        try:
            return service.record_run(
                ids["site_a"], placements["a"].id, ids["source_a"], external_run,
                now, now + timedelta(minutes=2), "complete", Decimal(area), Decimal("2"), False,
                actor_id=employees["a"].user_id, assignment_id=assignments["a"].id,
            )
        except Exception as error:
            return error

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(record, ("2", "3")))
    rows = [outcome for outcome in outcomes if isinstance(outcome, Run)]
    errors = [outcome for outcome in outcomes if isinstance(outcome, Exception)]
    assert len(rows) + len(errors) == 2
    assert all(isinstance(error, ResourcesConflictError) for error in errors)
    assert len(rows) >= 1
    assert len(errors) <= 1
    assert all(row.id == rows[0].id for row in rows)
    stored = [row for row in repo.list_runs(ids["site_a"]) if row.external_run == external_run]
    assert len(stored) == 1


def test_pg_resources_binding_return_race_is_serialized(resources_pg):
    repo, ids, now, _, _, _, _, shifts, _ = resources_pg
    site_id = ids["site_a"]
    binding = Binding(uuid4(), site_id, ids["device_a"], ids["employee_a"], shifts["a"].id,
                      now - timedelta(minutes=2), now + timedelta(hours=1), ids["user_a"])
    repo.put_binding(binding)
    barrier = Barrier(2)

    def update(state):
        barrier.wait(timeout=5)
        candidate = Binding(binding.id, binding.site_id, binding.device_id, binding.employee_id, binding.shift_id,
                            binding.start_at, binding.end_at, binding.issued_by, state, now)
        return _capture(lambda: repo.put_binding(candidate))

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(update, (BindingState.RETURNED, BindingState.LOST)))
    assert sum(outcome is None for outcome in outcomes) == 1
    assert isinstance(next(outcome for outcome in outcomes if outcome is not None), ResourcesConflictError)
    assert repo.get_binding(site_id, binding.id).state in {BindingState.RETURNED, BindingState.LOST}


def test_pg_resources_binding_creation_race_requires_resource_lock(resources_pg, pg_uri):
    repo, ids, now, _, _, _, _, shifts, _ = resources_pg
    with psycopg.connect(pg_uri) as conn:
        conn.execute("drop trigger if exists t3_resources_binding_pause on iot.bindings")
        conn.execute("drop function if exists public.t3_resources_binding_pause()")
        conn.execute(
            "create function public.t3_resources_binding_pause() returns trigger language plpgsql as $$ "
            "begin perform pg_sleep(0.2); return new; end $$"
        )
        conn.execute(
            "create trigger t3_resources_binding_pause before insert on iot.bindings "
            "for each row execute function public.t3_resources_binding_pause()"
        )
        conn.commit()
    barrier = Barrier(2)

    def bind(binding_id):
        value = Binding(binding_id, ids["site_a"], ids["device_a"], ids["employee_a"], shifts["a"].id,
                        now, now + timedelta(hours=1), ids["user_a"])
        barrier.wait(timeout=5)
        return _capture(lambda: repo.put_binding(value))

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(bind, (uuid4(), uuid4())))
        assert sum(outcome is None for outcome in outcomes) == 1
        assert isinstance(next(outcome for outcome in outcomes if outcome is not None), ResourcesConflictError)
        assert len(repo.list_bindings(ids["site_a"])) == 1
    finally:
        with psycopg.connect(pg_uri) as conn:
            conn.execute("drop trigger if exists t3_resources_binding_pause on iot.bindings")
            conn.execute("drop function if exists public.t3_resources_binding_pause()")


def test_pg_resources_placement_race_allows_only_one_open_site(resources_pg):
    repo, ids, now, *_ = resources_pg
    robot_id = uuid4()
    # Seed the robot through the owner repository using an existing model and an
    # asset code not used by the other fixture robot.
    robot = Robot(robot_id, ids["model_a"], f"serial-{robot_id}", f"asset-{robot_id}")
    repo.put_robot(robot)
    barrier = Barrier(2)

    def place(site_id):
        barrier.wait(timeout=5)
        placement = Placement(uuid4(), site_id, robot_id, f"local-{uuid4()}", f"vendor-{uuid4()}", now)
        return _capture(lambda: repo.put_placement(placement))

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(place, (ids["site_a"], ids["site_b"])))
    assert sum(outcome is None for outcome in outcomes) == 1
    assert isinstance(next(outcome for outcome in outcomes if outcome is not None), ResourcesConflictError)


def test_pg_resources_migration_precheck_rejects_overlapping_legacy_placements(resources_pg):
    repo, ids, now, *_ = resources_pg
    precheck = _migration_precheck_sql()
    first_id, second_id = uuid4(), uuid4()
    with repo._connect.transaction() as conn:
        with pytest.raises(RaiseException, match="overlapping validity ranges"):
            with conn.transaction():
                conn.execute(
                    "insert into fleet.placements(id,site_id,robot_id,local_code,vendor_ref,valid) "
                    "values (%s,%s,%s,%s,%s,tstzrange(%s,%s,'[)'))",
                    (first_id, ids["site_a"], ids["robot_a"], str(first_id), str(first_id),
                     now - timedelta(days=40), now - timedelta(days=39)),
                )
                conn.execute(
                    "insert into fleet.placements(id,site_id,robot_id,local_code,vendor_ref,valid) "
                    "values (%s,%s,%s,%s,%s,tstzrange(%s,%s,'[)'))",
                    (second_id, ids["site_a"], ids["robot_a"], str(second_id), str(second_id),
                     now - timedelta(days=39, hours=1), now - timedelta(days=38)),
                )
                conn.execute(precheck)


def test_pg_resources_migration_precheck_rejects_binding_with_bad_bounds(resources_pg):
    repo, ids, now, _, _, _, _, shifts, _ = resources_pg
    binding = Binding(uuid4(), ids["site_a"], ids["device_a"], ids["employee_a"], shifts["a"].id,
                      now - timedelta(minutes=2), now + timedelta(hours=1), ids["user_a"])
    repo.put_binding(binding)
    precheck = _migration_precheck_sql()
    with repo._connect.transaction() as conn:
        with pytest.raises(RaiseException, match="required \\[\\) bounds"):
            with conn.transaction():
                conn.execute("alter table iot.bindings drop constraint ck_resources_binding_window")
                conn.execute(
                    "update iot.bindings set \"window\"=tstzrange(lower(\"window\"),upper(\"window\"),'(]') "
                    "where site_id=%s and id=%s",
                    (ids["site_a"], binding.id),
                )
                conn.execute(precheck)
    assert repo.get_binding(ids["site_a"], binding.id) == binding


def test_pg_resources_placement_blocks_overlap_with_closed_history(resources_pg):
    repo, ids, now, _, models, _, *_ = resources_pg
    robot = Robot(uuid4(), models["a"].id, f"history-serial-{uuid4()}", f"history-asset-{uuid4()}")
    repo.put_robot(robot)
    old = Placement(uuid4(), ids["site_a"], robot.id, "old", "old-vendor",
                    now - timedelta(days=5), now - timedelta(days=4))
    repo.put_placement(old)
    overlapping = Placement(uuid4(), ids["site_b"], robot.id, "overlap", "new-vendor",
                            now - timedelta(days=6), now - timedelta(days=4, hours=12))
    with pytest.raises(ResourcesConflictError, match="chồng"):
        repo.put_placement(overlapping)


def test_pg_resources_placement_update_can_extend_without_overlap_and_rejects_overlap(resources_pg):
    repo, ids, now, _, models, _, _, *_ = resources_pg
    robot = Robot(uuid4(), models["a"].id, f"extend-serial-{uuid4()}", f"extend-asset-{uuid4()}")
    repo.put_robot(robot)
    first = Placement(uuid4(), ids["site_a"], robot.id, "first", "first-vendor", now - timedelta(days=1))
    repo.put_placement(first)

    repo.put_placement(replace(first, removed_at=now + timedelta(minutes=30)))
    later = Placement(uuid4(), ids["site_a"], robot.id, "later", "later-vendor",
                      now + timedelta(hours=2))
    repo.put_placement(later)

    extended = replace(first, removed_at=now + timedelta(hours=1))
    repo.put_placement(extended)
    assert repo.get_placement(first.id, ids["site_a"]) == extended

    with pytest.raises(ResourcesConflictError, match="chồng"):
        repo.put_placement(replace(first, removed_at=now + timedelta(hours=3)))


def test_pg_resources_robot_command_race_serializes_one_robot(resources_pg):
    repo, ids, now, _, _, _, placements, _, assignments = resources_pg
    barrier = Barrier(2)
    request_ids = (uuid4(), uuid4())

    def send(request_id):
        barrier.wait(timeout=5)
        command = RobotCommand(uuid4(), ids["site_a"], assignments["a"].id, placements["a"].id,
                               ids["user_a"], request_id, "start", "queued")
        return _capture(lambda: repo.put_command(command))

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(send, request_ids))
    assert sum(outcome is None for outcome in outcomes) == 1
    assert isinstance(next(outcome for outcome in outcomes if outcome is not None), ResourcesConflictError)
    stored = [repo.get_command(ids["site_a"], request_id) for request_id in request_ids]
    assert sum(command is not None for command in stored) == 1


def test_pg_resources_same_command_request_is_idempotent(resources_pg):
    repo, ids, _, _, _, _, placements, _, assignments = resources_pg
    request_id = uuid4()
    barrier = Barrier(2)

    def send():
        barrier.wait(timeout=5)
        command = RobotCommand(uuid4(), ids["site_a"], assignments["a"].id, placements["a"].id,
                               ids["user_a"], request_id, "pause", "queued")
        return _capture(lambda: repo.put_command(command))

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: send(), range(2)))
    assert outcomes == [None, None]
    stored = repo.get_command(ids["site_a"], request_id)
    assert stored is not None and stored.request_id == request_id and stored.action == "pause"


def test_pg_resources_command_replay_keeps_stored_id_and_lease_duration(resources_pg):
    repo, ids, _, _, _, _, placements, _, assignments = resources_pg
    request_id = uuid4()
    original = RobotCommand(uuid4(), ids["site_a"], assignments["a"].id, placements["a"].id,
                            ids["user_a"], request_id, "pause", "queued")
    repo.put_command(original)
    replay = replace(original, id=uuid4())
    repo.put_command(replay)
    stored = repo.get_command(ids["site_a"], request_id)
    assert stored == original
    with repo._connect() as conn:
        duration = conn.execute(
            "select upper(l.\"window\")-lower(l.\"window\") from fleet.commands c "
            "join fleet.leases l on l.id=c.lease_id where c.site_id=%s and c.request_id=%s",
            (ids["site_a"], request_id),
        ).fetchone()[0]
    assert duration == timedelta(seconds=5)


def test_pg_resources_command_rejects_placement_from_another_robot(resources_pg):
    repo, ids, _, _, _, _, placements, _, assignments = resources_pg
    command = RobotCommand(uuid4(), ids["site_a"], assignments["a"].id, placements["b"].id,
                           ids["user_a"], uuid4(), "pause", "queued")
    with pytest.raises(ResourcesRuleError, match="placement"):
        repo.put_command(command)


def test_pg_resources_savepoint_failure_leaves_outer_transaction_usable(resources_pg):
    repo, ids, *_ = resources_pg
    before_error = Employee(uuid4(), ids["org_a"], f"savepoint-before-{uuid4()}", "Before savepoint")
    after_error = Employee(uuid4(), ids["org_a"], f"savepoint-after-{uuid4()}", "After savepoint")
    invalid = Assignment(uuid4(), ids["site_a"], uuid4(), ids["employee_a"], None, uuid4(),
                         datetime.now(timezone.utc), datetime.now(timezone.utc) + timedelta(hours=1),
                         None, None, ids["user_a"])
    with repo.transaction():
        repo.put_employee(before_error)
        with pytest.raises(ResourcesRuleError):
            repo.put_assignment(invalid)
        repo.put_employee(after_error)
    assert repo.get_employee(before_error.id, ids["org_a"]) == before_error
    assert repo.get_employee(after_error.id, ids["org_a"]) == after_error


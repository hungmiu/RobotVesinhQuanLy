from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest

from app.adapters.operations_sources import (
    CleaningWorkSummaryProvider, InventorySummaryAdapter, ResourcesReadAdapter, ResourcesRobotSummaryAdapter,
)
from app.modules.cleaning.domain import Order, OrderState
from app.modules.cleaning.repository import InMemoryCleaningRepository
from app.modules.cleaning.service import CleaningService
from app.modules.inventory.domain import Balance, Lot, Material, Warehouse
from app.modules.inventory.repository import InMemoryInventoryRepository
from app.modules.inventory.service import InventoryService
from app.modules.operations.service import OperationsDependencyUnavailable, OperationsNotFoundError
from app.modules.resources.domain import (
    Assignment, Binding, Employee, Maintenance, Placement, Position, Robot, RobotModel, Shift, WearableDevice,
)
from app.modules.resources.repository import InMemoryResourcesRepository
from app.modules.resources.service import ResourcesService


NOW = datetime(2027, 1, 2, 12, tzinfo=timezone.utc)


def order(site_id, state, *, start_at=NOW - timedelta(hours=1), due_at=NOW - timedelta(minutes=1), assignees=frozenset()):
    return Order(
        uuid4(), site_id, uuid4(), "adhoc", state, start_at, due_at, uuid4(), assignees=assignees,
    )


def test_cleaning_summary_filters_site_and_maps_only_order_facts():
    site_id, other_site = uuid4(), uuid4()
    repo = InMemoryCleaningRepository()
    rows = [
        order(site_id, OrderState.NEW),
        order(site_id, OrderState.ASSIGNED, due_at=NOW + timedelta(hours=1), assignees=frozenset({uuid4()})),
        order(site_id, OrderState.CLOSED),
        order(site_id, OrderState.PENDING_VERIFICATION),
        order(site_id, OrderState.CANCELLED),
        order(other_site, OrderState.NEW),
    ]
    repo.orders.update({row.id: row for row in rows})
    provider = CleaningWorkSummaryProvider(CleaningService(repo, lambda _site: "UTC"), lambda _site: "UTC")

    result = provider.summarize(site_id, floor_id=None, day=None, shift_id=None, now=NOW)

    assert result == {"due": 3, "unassigned": 1, "overdue": 1, "closed": 1}


@pytest.mark.parametrize("filter_name", ["floor_id", "shift_id"])
def test_cleaning_summary_rejects_filters_without_owner_relationships(filter_name):
    provider = CleaningWorkSummaryProvider(CleaningService(InMemoryCleaningRepository(), lambda _site: "UTC"), lambda _site: "UTC")
    filters = {"floor_id": None, "shift_id": None}
    filters[filter_name] = uuid4()

    with pytest.raises(OperationsDependencyUnavailable, match="floor or shift"):
        provider.summarize(uuid4(), day=None, now=NOW, **filters)


def test_cleaning_summary_day_filter_uses_site_local_start_date():
    site_id = uuid4()
    repo = InMemoryCleaningRepository()
    rows = [
        order(site_id, OrderState.NEW, start_at=datetime(2027, 1, 2, 7, 30, tzinfo=timezone.utc)),
        order(site_id, OrderState.NEW, start_at=datetime(2027, 1, 2, 8, 30, tzinfo=timezone.utc)),
        order(site_id, OrderState.PENDING_VERIFICATION, start_at=datetime(2027, 1, 2, 7, 0, tzinfo=timezone.utc)),
        order(site_id, OrderState.CANCELLED, start_at=datetime(2027, 1, 2, 7, 15, tzinfo=timezone.utc)),
        order(site_id, OrderState.CLOSED, start_at=datetime(2027, 1, 2, 7, 45, tzinfo=timezone.utc)),
    ]
    repo.orders.update({row.id: row for row in rows})
    provider = CleaningWorkSummaryProvider(
        CleaningService(repo, lambda _site: "America/Los_Angeles"),
        lambda _site: "America/Los_Angeles",
    )

    result = provider.summarize(site_id, floor_id=None, day=date(2027, 1, 1), shift_id=None, now=NOW)

    # 07:30Z is Jan 1 23:30 PST; 08:30Z is Jan 2 00:30 PST. Pending/cancelled do not count.
    assert result == {"due": 2, "unassigned": 1, "overdue": 1, "closed": 1}


def test_inventory_summary_counts_only_alerts_for_requested_site():
    site_id, other_site = uuid4(), uuid4()
    org_a, org_b = uuid4(), uuid4()
    repo = InMemoryInventoryRepository()
    repo.bind_site_org(site_id, org_a)
    repo.bind_site_org(other_site, org_b)
    for site, org, suffix in ((site_id, org_a, "a"), (other_site, org_b, "b")):
        material = Material(uuid4(), org, f"M-{suffix}", "Material", "unit", frozenset())
        warehouse = Warehouse(uuid4(), site, f"W-{suffix}", "Warehouse")
        lot = Lot(uuid4(), material.id, f"L-{suffix}")
        repo.put_material(org, material)
        repo.put_warehouse(warehouse)
        repo.put_lot(site, lot)
        repo.put_balance(Balance(site, warehouse.id, lot.id, on_hand=Decimal("1")))
        repo.put_minimum(site, warehouse.id, material.id, Decimal("2"))

    assert InventorySummaryAdapter(InventoryService(repo), lambda _site: "UTC").count_low_stock(site_id) == 1


def test_inventory_summary_passes_site_local_today(monkeypatch):
    import app.adapters.operations_sources as sources

    class FrozenDateTime:
        @staticmethod
        def now(zone):
            return datetime(2027, 1, 2, 12, tzinfo=timezone.utc).astimezone(zone)

    class InventorySpy:
        today = None

        def list_low_stock_alerts(self, site_id, *, today):
            self.today = today
            return []

    monkeypatch.setattr(sources, "datetime", FrozenDateTime)
    inventory = InventorySpy()
    adapter = InventorySummaryAdapter(inventory, lambda _site: "Pacific/Kiritimati")

    assert adapter.count_low_stock(uuid4()) == 0
    assert inventory.today == date(2027, 1, 3)


def make_resources():
    site_id, other_site = uuid4(), uuid4()
    org_id, other_org = uuid4(), uuid4()
    repo = InMemoryResourcesRepository()
    service = ResourcesService(repo)
    employee = Employee(uuid4(), org_id, "E1", "Employee", user_id=uuid4())
    other_employee = Employee(uuid4(), other_org, "E2", "Other", user_id=uuid4())
    service.add_employee(employee)
    service.add_employee(other_employee)
    shift = Shift(uuid4(), site_id, NOW - timedelta(hours=4), NOW + timedelta(hours=4))
    other_shift = Shift(uuid4(), other_site, NOW - timedelta(hours=4), NOW + timedelta(hours=4))
    service.add_shift(shift)
    service.add_shift(other_shift)
    model = RobotModel(uuid4(), uuid4(), "R1", "scrubber")
    service.add_model(model)
    robot = Robot(uuid4(), model.id, "S1", "A1", "damaged")
    other_robot = Robot(uuid4(), model.id, "S2", "A2", "offline")
    service.add_robot(robot, site_id=site_id)
    service.add_robot(other_robot, site_id=other_site)
    placement = Placement(uuid4(), site_id, robot.id, "P1", "V1", NOW - timedelta(days=1))
    other_placement = Placement(uuid4(), other_site, other_robot.id, "P2", "V2", NOW - timedelta(days=1))
    repo.put_placement(placement)
    repo.put_placement(other_placement)
    assignment = Assignment(
        uuid4(), site_id, uuid4(), employee.id, robot.id, shift.id, shift.start_at, shift.end_at,
        None, None, uuid4(),
    )
    other_assignment = Assignment(
        uuid4(), other_site, uuid4(), other_employee.id, other_robot.id, other_shift.id,
        other_shift.start_at, other_shift.end_at, None, None, uuid4(),
    )
    repo.put_assignment(assignment)
    repo.put_assignment(other_assignment)
    device = WearableDevice(uuid4(), org_id, "D1")
    other_device = WearableDevice(uuid4(), other_org, "D2")
    repo.put_device(device)
    repo.put_device(other_device)
    binding = Binding(uuid4(), site_id, device.id, employee.id, shift.id, shift.start_at, shift.end_at, uuid4())
    other_binding = Binding(uuid4(), other_site, other_device.id, other_employee.id, other_shift.id,
                            other_shift.start_at, other_shift.end_at, uuid4())
    repo.put_binding(binding)
    repo.put_binding(other_binding)
    position = Position(uuid4(), site_id, binding.id, employee.id, binding.device_id, uuid4(), None,
                        None, False, "floor", NOW - timedelta(minutes=1), NOW, NOW + timedelta(minutes=2))
    other_position = Position(uuid4(), other_site, other_binding.id, other_employee.id, other_binding.device_id,
                              uuid4(), None, None, False, "floor", NOW - timedelta(minutes=1), NOW,
                              NOW + timedelta(minutes=2))
    repo.put_position(position)
    repo.put_position(other_position)
    repo.put_maintenance(Maintenance(uuid4(), other_site, other_placement.id, other_employee.id, "repair"))
    return service, site_id, other_site, org_id, other_org, employee, other_employee, robot, other_robot


def test_resources_read_adapter_filters_site_for_every_site_scoped_read():
    service, site_id, _other_site, org_id, other_org, employee, other_employee, robot, _other_robot = make_resources()
    adapter = ResourcesReadAdapter(service)

    assert len(adapter.list_bindings(site_id)) == 1
    assert all(row.site_id == site_id for row in adapter.list_bindings(site_id))
    assert len(adapter.list_assignments(site_id)) == 1
    assert all(row.site_id == site_id for row in adapter.list_assignments(site_id))
    assert len(adapter.list_shifts(site_id)) == 1
    assert all(row.site_id == site_id for row in adapter.list_shifts(site_id))
    assert len(adapter.list_placements(site_id)) == 1
    assert all(row.site_id == site_id for row in adapter.list_placements(site_id))
    assert [row.id for row in adapter.list_robots(site_id)] == [robot.id]
    assert adapter.get_position(site_id, employee.id, now=NOW).site_id == site_id
    assert adapter.get_position(site_id, other_employee.id, now=NOW) is None
    assert adapter.robot_availability(site_id, robot.id).robot_id == robot.id
    assert [row.id for row in adapter.list_employees(org_id)] == [employee.id]
    assert [row.id for row in adapter.list_employees(other_org)] == [other_employee.id]


def test_robot_summary_reads_only_requested_site_and_counts_owner_fault_state():
    service, site_id, _other_site, *_rest, robot, other_robot = make_resources()

    assert ResourcesRobotSummaryAdapter(service).count_faulty_robots(site_id, floor_id=None) == 1
    assert robot.id in {row.id for row in service.list_robots(site_id)}
    assert other_robot.id not in {row.id for row in service.list_robots(site_id)}


def test_robot_moved_from_site_is_excluded_from_all_site_reads_and_fault_counts():
    service, site_a, site_b, *_rest, robot, other_robot = make_resources()
    service.withdraw_placement(site_a, service.list_placements(site_a)[0].id, at=NOW)
    service.place_robot(site_id=site_b, robot_id=robot.id, local_code="P3", vendor_ref="V3", at=NOW + timedelta(seconds=1))
    service.update_robot_state(site_b, other_robot.id, state="retired")
    adapter = ResourcesReadAdapter(service)
    summary = ResourcesRobotSummaryAdapter(service)

    assert [row.id for row in adapter.list_robots(site_a)] == []
    assert summary.count_faulty_robots(site_a, floor_id=None) == 0
    with pytest.raises(OperationsNotFoundError, match="robot not found at site"):
        adapter.robot_availability(site_a, robot.id)
    assert {row.id for row in adapter.list_robots(site_b)} == {other_robot.id, robot.id}
    assert summary.count_faulty_robots(site_b, floor_id=None) == 1


def test_open_maintenance_fault_counts_on_its_active_site_and_retired_is_excluded():
    service, site_id, _other_site, _org_id, _other_org, employee, _other_employee, robot, _other_robot = make_resources()
    service.update_robot_state(site_id, robot.id, state="ready")
    placement = service.list_placements(site_id)[0]
    service.open_maintenance(site_id, placement.id, employee.id, "brush repair")
    summary = ResourcesRobotSummaryAdapter(service)

    assert summary.count_faulty_robots(site_id, floor_id=None) == 1

    service.update_robot_state(site_id, robot.id, state="retired")
    assert summary.count_faulty_robots(site_id, floor_id=None) == 0


def test_bootstrap_dashboard_is_available_with_real_session_and_missing_sources_stay_closed(pg_uri):
    import psycopg
    from fastapi.testclient import TestClient

    from app.bootstrap import build_app
    from tests.db.test_auth_pg import seed

    with psycopg.connect(pg_uri) as conn:
        session = seed(conn, role="QL")
    client = TestClient(build_app(pg_uri))
    headers = {"Authorization": f"Bearer {session['token']}", "X-Site-Id": str(session["site"])}

    dashboard = client.get("/api/operations/dashboard", headers=headers)
    assert dashboard.status_code == 200, dashboard.text
    assert dashboard.json()["tickets"] == {"due": 0, "unassigned": 0, "overdue": 0, "closed": 0}
    assert dashboard.json()["low_stock"] == 0
    assert dashboard.json()["faulty_robots"] == 0
    for filter_name in ("floor_id", "shift_id"):
        filtered_dashboard = client.get(
            f"/api/operations/dashboard?{filter_name}={uuid4()}", headers=headers,
        )
        assert filtered_dashboard.status_code == 503, filtered_dashboard.text

    floor_map = client.get(f"/api/operations/map/floors/{uuid4()}", headers=headers)
    assert floor_map.status_code == 503
    report = client.post(
        "/api/operations/reports/jobs", headers=headers,
        json={"from_day": "2027-01-01", "to_day": "2027-01-02"},
    )
    assert report.status_code == 503
    incident = client.post(
        "/api/operations/incidents", headers=headers,
        json={"code": "INC-T6", "kind": "device", "assignee_id": str(uuid4()),
              "due_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()},
    )
    assert incident.status_code == 503

    with psycopg.connect(pg_uri) as conn:
        field_session = seed(conn, role="VS")
    field_headers = {"Authorization": f"Bearer {field_session['token']}",
                     "X-Site-Id": str(field_session["site"])}
    field_assignments = client.get("/api/field/assignments", headers=field_headers)
    assert field_assignments.status_code == 503


def test_bootstrap_dashboard_counts_seeded_postgres_sources(pg_uri):
    import psycopg
    from fastapi.testclient import TestClient

    from app.bootstrap import build_app
    from app.core.pg import connect_from_dsn
    from app.modules.cleaning.domain import SlotSpec, ZoneVersion
    from app.modules.cleaning.repository_pg import PgCleaningRepository
    from app.modules.cleaning.service import CleaningService
    from app.modules.inventory.domain import Balance, Lot, Material, Warehouse
    from app.modules.inventory.repository_pg import PgInventoryRepository
    from app.modules.resources.domain import Robot, RobotModel
    from app.modules.resources.repository_pg import PgResourcesRepository
    from app.modules.resources.service import ResourcesService
    from tests.db.test_auth_pg import seed
    from tests.conftest import CleaningBackend, CleaningTestRepository
    from tests.modules.conftest import (
        InventoryBackend, InventoryTestRepository, ResourcesBackend, ResourcesTestRepository,
    )

    now = datetime.now(timezone.utc)
    with psycopg.connect(pg_uri) as conn:
        session = seed(conn, role="QL")

    connect = connect_from_dsn(pg_uri)
    site_id, org_id = session["site"], session["org"]

    cleaning_backend = CleaningBackend(PgCleaningRepository(connect), connect)
    cleaning = CleaningService(CleaningTestRepository(cleaning_backend), lambda _site: "UTC")
    zone_id = uuid4()
    cleaning.add_zone_version(ZoneVersion(
        uuid4(), site_id, zone_id, "Operations test zone", Decimal("16"), "tile",
        datetime(2020, 1, 1, tzinfo=timezone.utc),
    ))
    cleaning.create_order(
        site_id, zone_id, "adhoc", SlotSpec(now - timedelta(hours=2), now - timedelta(hours=1)), session["user"],
    )

    inventory_backend = InventoryBackend(PgInventoryRepository(connect), connect, default_org_id=org_id)
    inventory_backend.prepare_context(site_id, org_id, session["user"])
    inventory_repo = InventoryTestRepository(inventory_backend)
    warehouse = Warehouse(uuid4(), site_id, f"OPS-WH-{uuid4().hex}", "Operations test warehouse")
    material = Material(uuid4(), org_id, f"OPS-MAT-{uuid4().hex}", "Operations test material", "unit", frozenset())
    lot = Lot(uuid4(), material.id, f"OPS-LOT-{uuid4().hex}")
    inventory_repo.put_warehouse(warehouse)
    inventory_repo.put_material(org_id, material)
    inventory_repo.put_lot(site_id, lot)
    inventory_repo.put_balance(Balance(site_id, warehouse.id, lot.id, on_hand=Decimal("1"), minimum=Decimal("2")))

    resources_backend = ResourcesBackend(PgResourcesRepository(connect), connect, default_org_id=org_id)
    resources_backend.prepare_context(site_id, org_id, session["user"])
    resources = ResourcesService(ResourcesTestRepository(resources_backend))
    model = RobotModel(uuid4(), uuid4(), f"OPS-{uuid4().hex}", "scrubber")
    resources.add_model(model)
    robot = Robot(uuid4(), model.id, f"OPS-{uuid4().hex}", f"OPS-{uuid4().hex}", "damaged")
    resources.add_robot(robot, site_id=site_id)
    placement = resources.place_robot(
        site_id=site_id, robot_id=robot.id, local_code="OPS-R1", vendor_ref="OPS-R1", at=now - timedelta(days=1),
    )
    resources.open_maintenance(site_id, placement.id, uuid4(), "operations test repair")

    client = TestClient(build_app(pg_uri))
    headers = {"Authorization": f"Bearer {session['token']}", "X-Site-Id": str(site_id)}
    dashboard = client.get("/api/operations/dashboard", headers=headers)

    assert dashboard.status_code == 200, dashboard.text
    assert dashboard.json()["tickets"] == {"due": 1, "unassigned": 1, "overdue": 1, "closed": 0}
    assert dashboard.json()["low_stock"] == 1
    assert dashboard.json()["faulty_robots"] == 1

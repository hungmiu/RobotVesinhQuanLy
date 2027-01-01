"""Shared in-memory/PostgreSQL inventory contract fixtures."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from app.core.pg import connect_from_dsn
from app.modules.inventory.domain import Balance, Lot, Material, Warehouse
from app.modules.inventory.repository import InMemoryInventoryRepository
from app.modules.inventory.repository_pg import PgInventoryRepository
from app.modules.inventory.service import InventoryService
from app.modules.resources.domain import (
    Assignment, Binding, Employee, Maintenance, Placement, Position, Rework, Robot,
    RobotCommand, RobotModel, Roster, Run, Shift, WearableDevice,
)
from app.modules.resources.repository import InMemoryResourcesRepository
from app.modules.resources.repository_pg import PgResourcesRepository
from app.modules.operations.repository import InMemoryOperationsRepository
from app.modules.operations.repository_pg import PgOperationsRepository
from app.modules.field.domain import Checkpoint, FieldCheckin, FieldEvidence, FieldInspection, SyncReceipt
from app.modules.field.repository import InMemoryFieldRepository
from app.modules.field.repository_pg import PgFieldRepository


@dataclass
class InventoryBackend:
    repository: object
    connect: object | None = None
    default_org_id: UUID | None = None
    site_orgs: dict[UUID, UUID] = field(default_factory=dict)
    org_groups: dict[UUID, UUID] = field(default_factory=dict)

    @property
    def is_postgres(self) -> bool:
        return self.connect is not None

    def prepare_context(self, site_id: UUID, org_id: UUID, user_id: UUID) -> None:
        self.default_org_id = org_id
        self.ensure_org(org_id)
        self.ensure_site(site_id, org_id)
        self.ensure_user(user_id)

    def _run(self, sql: str, params=()):
        if self.connect is None:
            return None
        with self.connect() as conn:
            cursor = conn.execute(sql, params)
            return cursor.fetchone() if cursor.description is not None else None

    def ensure_org(self, org_id: UUID) -> None:
        if self.connect is None:
            return
        self._run(
            "insert into org.organizations(id,code,name) values (%s,%s,%s) on conflict (id) do nothing",
            (org_id, f"TEST-{org_id.hex}", "Inventory test org"),
        )
        group_id = self.org_groups.setdefault(org_id, UUID(int=org_id.int ^ 0x7A6F1B4E2C9D830A))
        self._run(
            "insert into org.site_groups(id,org_id,code,name) values (%s,%s,%s,%s) on conflict (org_id,code) do nothing",
            (group_id, org_id, "INVENTORY-TEST", "Inventory test group"),
        )

    def ensure_site(self, site_id: UUID, org_id: UUID | None = None) -> None:
        org_id = org_id or self.site_orgs.get(site_id) or self.default_org_id or uuid4()
        self.site_orgs[site_id] = org_id
        if self.connect is None:
            self.repository.bind_site_org(site_id, org_id)
            return
        self.ensure_org(org_id)
        group_id = self.org_groups[org_id]
        self._run(
            "insert into org.sites(id,group_id,code,name,timezone,active) values (%s,%s,%s,%s,'UTC',true) "
            "on conflict (id) do nothing",
            (site_id, group_id, f"TS-{site_id.hex}", "Inventory test site"),
        )

    def ensure_user(self, user_id: UUID) -> None:
        if self.connect is None:
            return
        self._run(
            "insert into iam.users(id,issuer,subject,display_name,state) values (%s,'inventory-test',%s,'Inventory test user','active') "
            "on conflict (id) do nothing",
            (user_id, str(user_id)),
        )

    def ensure_employee(self, employee_id: UUID, org_id: UUID) -> None:
        if self.connect is None:
            return
        self.ensure_org(org_id)
        self._run(
            "insert into fleet.employees(id,org_id,code,name,skills,state) values (%s,%s,%s,'Inventory employee','[]'::jsonb,'active') "
            "on conflict (id) do nothing",
            (employee_id, org_id, f"TE-{employee_id.hex}"),
        )

    def ensure_team(self, team_id: UUID, site_id: UUID) -> None:
        if self.connect is None:
            return
        self.ensure_site(site_id)
        self._run(
            "insert into org.teams(id,site_id,code,name) values (%s,%s,%s,'Inventory test team') on conflict (id) do nothing",
            (team_id, site_id, f"TT-{team_id.hex}"),
        )

    def ensure_robot(self, robot_id: UUID) -> None:
        if self.connect is None:
            return
        vendor_id = UUID("0012ef70-fc50-47d8-a0c4-8cc48a40f682")
        model_id = UUID("e6476e5e-cb9d-4ad6-8844-6bc35d996be2")
        self._run(
            "insert into fleet.vendors(id,code,name) values (%s,'INVENTORY-TEST','Inventory test vendor') "
            "on conflict (id) do nothing", (vendor_id,),
        )
        self._run(
            "insert into fleet.models(id,vendor_id,code,capabilities) values (%s,%s,'INVENTORY-TEST','{}'::jsonb) "
            "on conflict (id) do nothing", (model_id, vendor_id),
        )
        self._run(
            "insert into fleet.robots(id,model_id,serial,asset_code,state) values (%s,%s,%s,%s,'active') "
            "on conflict (id) do nothing", (robot_id, model_id, str(robot_id), f"IR-{robot_id.hex}"),
        )

    def snapshot_balances(self, site_id: UUID) -> dict[tuple, object]:
        rows = self.repository.list_balances(site_id)
        return {(b.site_id, b.warehouse_id, b.lot_id): b for b in rows}


class InventoryTestRepository:
    """Adds the owner-module rows real stock foreign keys require in tests."""

    def __init__(self, backend: InventoryBackend):
        self._backend = backend
        self._repository = backend.repository

    def __getattr__(self, name):
        return getattr(self._repository, name)

    def transaction(self):
        return self._repository.transaction()

    def put_warehouse(self, warehouse):
        self._backend.ensure_site(warehouse.site_id)
        return self._repository.put_warehouse(warehouse)

    def put_material(self, org_id, material):
        self._backend.ensure_org(material.org_id)
        return self._repository.put_material(org_id, material)

    def put_lot(self, site_id, lot):
        self._backend.ensure_site(site_id)
        return self._repository.put_lot(site_id, lot)

    def put_conversion(self, site_id, conversion):
        self._backend.ensure_site(site_id)
        return self._repository.put_conversion(site_id, conversion)

    def put_document(self, document):
        self._backend.ensure_site(document.site_id)
        self._backend.ensure_user(document.actor_id)
        if document.recipient_id is not None:
            self._backend.ensure_employee(document.recipient_id, self._backend.site_orgs[document.site_id])
        if document.team_id is not None:
            self._backend.ensure_team(document.team_id, document.site_id)
        if document.robot_id is not None:
            self._backend.ensure_robot(document.robot_id)
        return self._repository.put_document(document)

    def put_transfer(self, site_id, transfer):
        for user_id in (transfer.sender_id, transfer.sender_confirmed_by_id, transfer.receiver_confirmed_by_id):
            if user_id is not None:
                self._backend.ensure_user(user_id)
        return self._repository.put_transfer(site_id, transfer)

    def put_count(self, site_id, count):
        self._backend.ensure_user(count.counted_by)
        if count.approved_by is not None:
            self._backend.ensure_user(count.approved_by)
        return self._repository.put_count(site_id, count)

    def put_consumption(self, site_id, consumption):
        self._backend.ensure_user(consumption.recorded_by)
        return self._repository.put_consumption(site_id, consumption)

    def put_replenishment(self, replenishment):
        self._backend.ensure_user(replenishment.maker_id)
        return self._repository.put_replenishment(replenishment)


@pytest.fixture(params=("memory", "postgres"), ids=("memory", "postgres"))
def inventory_backend(request) -> InventoryBackend:
    if request.param == "memory":
        return InventoryBackend(InMemoryInventoryRepository())
    connect = connect_from_dsn(request.getfixturevalue("pg_uri"))
    return InventoryBackend(PgInventoryRepository(connect), connect)


@pytest.fixture
def inventory_repo(inventory_backend) -> InventoryTestRepository:
    return InventoryTestRepository(inventory_backend)


@pytest.fixture
def pg_inventory_context(pg_uri):
    connect = connect_from_dsn(pg_uri)
    backend = InventoryBackend(PgInventoryRepository(connect), connect)
    repo = InventoryTestRepository(backend)
    site_id, org_id, actor_id = uuid4(), uuid4(), uuid4()
    backend.prepare_context(site_id, org_id, actor_id)
    warehouse = Warehouse(uuid4(), site_id, f"WH-{uuid4().hex}", "Main test warehouse")
    destination = Warehouse(uuid4(), site_id, f"WH-{uuid4().hex}", "Destination test warehouse")
    material = Material(uuid4(), org_id, f"MAT-{uuid4().hex}", "Test material", "unit", frozenset())
    lot = Lot(uuid4(), material.id, f"LOT-{uuid4().hex}")
    repo.put_warehouse(warehouse)
    repo.put_warehouse(destination)
    repo.put_material(org_id, material)
    repo.put_lot(site_id, lot)
    repo.put_balance(Balance(site_id, warehouse.id, lot.id, Decimal("10")))
    return backend, repo, InventoryService(repo), site_id, actor_id, warehouse, destination, material, lot


@dataclass
class ResourcesBackend:
    repository: object
    connect: object | None = None
    default_org_id: UUID | None = None
    site_orgs: dict[UUID, UUID] = field(default_factory=dict)
    group_ids: dict[UUID, UUID] = field(default_factory=dict)

    @property
    def is_postgres(self) -> bool:
        return self.connect is not None

    def _run(self, sql: str, params=(), *, seed: bool = False):
        if self.connect is None:
            return None
        if seed:
            with self.connect.transaction() as conn:
                conn.execute("set session_replication_role = replica")
                cursor = conn.execute(sql, params)
                result = cursor.fetchone() if cursor.description is not None else None
                conn.execute("set session_replication_role = origin")
                return result
        with self.connect() as conn:
            cursor = conn.execute(sql, params)
            return cursor.fetchone() if cursor.description is not None else None

    def prepare_context(self, site_id: UUID, org_id: UUID, user_id: UUID) -> None:
        self.default_org_id = org_id
        self.ensure_site(site_id, org_id)
        self.ensure_user(user_id)

    def ensure_org(self, org_id: UUID) -> None:
        if self.connect is None:
            return
        self._run(
            "insert into org.organizations(id,code,name) values (%s,%s,%s) on conflict (id) do nothing",
            (org_id, f"RES-{org_id.hex}", "Resources test organization"),
        )
        group_id = self.group_ids.setdefault(org_id, uuid4())
        self._run(
            "insert into org.site_groups(id,org_id,code,name) values (%s,%s,%s,%s) on conflict (id) do nothing",
            (group_id, org_id, f"RES-{group_id.hex}", "Resources test group"),
        )

    def ensure_site(self, site_id: UUID, org_id: UUID | None = None) -> None:
        org_id = org_id or self.site_orgs.get(site_id) or self.default_org_id or uuid4()
        self.site_orgs[site_id] = org_id
        if self.connect is None:
            self.repository.site_orgs[site_id] = org_id
            return
        self.ensure_org(org_id)
        group_id = self.group_ids[org_id]
        self._run(
            "insert into org.sites(id,group_id,code,name,timezone,active) values (%s,%s,%s,%s,'UTC',true) "
            "on conflict (id) do nothing",
            (site_id, group_id, f"RS-{site_id.hex}", "Resources test site"),
        )
        self._run(
            "insert into org.teams(id,site_id,code,name) values (%s,%s,%s,%s) on conflict (id) do nothing",
            (uuid4(), site_id, f"RT-{uuid4().hex}", "Resources test team"),
        )

    def ensure_user(self, user_id: UUID | None) -> None:
        if self.connect is None or user_id is None:
            return
        self._run(
            "insert into iam.users(id,issuer,subject,display_name,state) values (%s,'resources-test',%s,'Resources test user','active') "
            "on conflict (id) do nothing",
            (user_id, str(user_id)),
        )

    def ensure_employee(self, employee_id: UUID, org_id: UUID, user_id: UUID | None = None) -> None:
        self.ensure_user(user_id)
        if self.connect is None:
            return
        self.ensure_org(org_id)
        self._run(
            "insert into fleet.employees(id,org_id,user_id,code,name,skills,state) "
            "values (%s,%s,%s,%s,'Resources test employee','[]'::jsonb,'active') on conflict (id) do nothing",
            (employee_id, org_id, user_id, f"RE-{employee_id.hex}"),
        )

    def org_for_site(self, site_id: UUID) -> UUID:
        return self.site_orgs.get(site_id, self.default_org_id or uuid4())

    def ensure_source(self, site_id: UUID, source_id: UUID) -> None:
        if self.connect is None:
            return
        self.ensure_site(site_id)
        approval_id, endpoint_id = uuid4(), uuid4()
        self._run(
            "insert into sys.endpoints(id,site_id,code,kind,secret_ref,storage_location,approval_id,state) "
            "values (%s,%s,%s,'wearable','resources-test','local',%s,'active')",
            (endpoint_id, site_id, f"RE-{endpoint_id.hex}", approval_id), seed=True,
        )
        self._run(
            "insert into iot.sources(id,site_id,endpoint_id,code,kind,period_s,grace_s,state) "
            "values (%s,%s,%s,%s,'wearable',10,30,'active') on conflict (site_id,id) do nothing",
            (source_id, site_id, endpoint_id, f"RS-{source_id.hex}"), seed=True,
        )

    def ensure_item(self, site_id: UUID, item_id: UUID) -> None:
        if self.connect is None:
            return
        self.ensure_site(site_id)
        self._run(
            "insert into clean.items(id,site_id,order_id,service_id,mandatory,qty,unit,state,progress) "
            "values (%s,%s,%s,%s,true,1,'task','assigned',0) on conflict (id) do nothing",
            (item_id, site_id, uuid4(), uuid4()), seed=True,
        )

    def ensure_obligation(self, site_id: UUID, obligation_id: UUID) -> None:
        if self.connect is None or obligation_id is None:
            return
        self.ensure_site(site_id)
        self._run(
            "insert into contract.obligations(id,site_id,term_id,zone_ver_id,service_id,code,unit,qty,cadence,criteria,approval_id) "
            "values (%s,%s,%s,%s,%s,%s,'m2',1,'{}'::jsonb,'{}'::jsonb,%s) on conflict (id) do nothing",
            (obligation_id, site_id, uuid4(), uuid4(), uuid4(), f"RO-{obligation_id.hex}", uuid4()), seed=True,
        )

    def ensure_floor(self, site_id: UUID, floor_id: UUID) -> None:
        if self.connect is None:
            return
        self.ensure_site(site_id)
        building_id = uuid4()
        self._run(
            "insert into org.buildings(id,site_id,code,name) values (%s,%s,%s,'Resources test building') "
            "on conflict (id) do nothing",
            (building_id, site_id, f"RB-{building_id.hex}"), seed=True,
        )
        self._run(
            "insert into org.floors(id,site_id,building_id,code,level) values (%s,%s,%s,%s,1) "
            "on conflict (id) do nothing",
            (floor_id, site_id, building_id, f"RF-{floor_id.hex}"), seed=True,
        )

    def ensure_grant(self, site_id: UUID, user_id: UUID) -> None:
        if self.connect is None:
            return
        self.ensure_site(site_id)
        self.ensure_user(user_id)
        now = datetime.now(timezone.utc)
        self._run(
            "insert into iam.grants(id,site_id,user_id,role_id,valid,approval_id,state,policy_ver) "
            "values (%s,%s,%s,%s,tstzrange(%s,%s,'[)'),%s,'active',1) on conflict (id) do nothing",
            (uuid4(), site_id, user_id, uuid4(), now - timedelta(days=1), now + timedelta(days=1), uuid4()), seed=True,
        )


class ResourcesTestRepository:
    """Seeds required parent rows while keeping calls on the real resources adapter."""

    def __init__(self, backend: ResourcesBackend):
        self._backend = backend
        self._repository = backend.repository

    def __getattr__(self, name):
        return getattr(self._repository, name)

    def transaction(self):
        return self._repository.transaction()

    def put_employee(self, value: Employee):
        self._backend.ensure_org(value.org_id)
        self._backend.ensure_user(value.user_id)
        return self._repository.put_employee(value)

    def put_model(self, value: RobotModel):
        if self._backend.connect is not None:
            self._backend.ensure_org(self._backend.default_org_id or uuid4())
            vendor_id = value.vendor_id
            self._backend._run(
                "insert into fleet.vendors(id,code,name) values (%s,%s,'Resources test vendor') on conflict (id) do nothing",
                (vendor_id, f"RV-{vendor_id.hex}"), seed=True,
            )
        return self._repository.put_model(value)

    def put_robot(self, value: Robot):
        return self._repository.put_robot(value)

    def put_placement(self, value: Placement):
        self._backend.ensure_site(value.site_id)
        return self._repository.put_placement(value)

    def put_shift(self, value: Shift):
        self._backend.ensure_site(value.site_id)
        return self._repository.put_shift(value)

    def put_roster(self, value: Roster):
        self._backend.ensure_site(value.site_id)
        self._backend.ensure_employee(value.employee_id, self._backend.org_for_site(value.site_id))
        return self._repository.put_roster(value)

    def put_assignment(self, value: Assignment):
        self._backend.ensure_site(value.site_id)
        self._backend.ensure_employee(value.employee_id, self._backend.org_for_site(value.site_id))
        self._backend.ensure_user(value.assigned_by)
        self._backend.ensure_item(value.site_id, value.item_id)
        self._backend.ensure_obligation(value.site_id, value.obligation_id)
        return self._repository.put_assignment(value)

    def put_run(self, value: Run):
        self._backend.ensure_site(value.site_id)
        self._backend.ensure_source(value.site_id, value.source_id)
        return self._repository.put_run(value)

    def put_rework(self, value: Rework):
        self._backend.ensure_site(value.site_id)
        self._backend.ensure_user(value.created_by)
        org_id = self._backend.org_for_site(value.site_id)
        for employee_id in (value.handler_id, value.completed_by, value.reviewer_id):
            if employee_id is not None:
                self._backend.ensure_employee(employee_id, org_id)
        return self._repository.put_rework(value)

    def put_maintenance(self, value: Maintenance):
        self._backend.ensure_site(value.site_id)
        org_id = self._backend.org_for_site(value.site_id)
        self._backend.ensure_employee(value.technician_id, org_id)
        if value.accepted_by is not None:
            self._backend.ensure_user(value.accepted_by)
        return self._repository.put_maintenance(value)

    def put_device(self, value: WearableDevice):
        self._backend.ensure_org(value.org_id)
        return self._repository.put_device(value)

    def put_binding(self, value: Binding):
        self._backend.ensure_site(value.site_id)
        self._backend.ensure_employee(value.employee_id, self._backend.org_for_site(value.site_id))
        self._backend.ensure_user(value.issued_by)
        return self._repository.put_binding(value)

    def put_position(self, value: Position):
        self._backend.ensure_floor(value.site_id, value.floor_id)
        return self._repository.put_position(value)

    def put_command(self, value: RobotCommand):
        self._backend.ensure_grant(value.site_id, value.actor_id)
        return self._repository.put_command(value)


@pytest.fixture(params=("memory", "postgres"), ids=("memory", "postgres"))
def resources_backend(request) -> ResourcesBackend:
    if request.param == "memory":
        return ResourcesBackend(InMemoryResourcesRepository())
    connect = connect_from_dsn(request.getfixturevalue("pg_uri"))
    return ResourcesBackend(PgResourcesRepository(connect), connect)


@pytest.fixture
def resources_repo(resources_backend) -> ResourcesTestRepository:
    return ResourcesTestRepository(resources_backend)


@dataclass
class OperationsBackend:
    repository: object
    connect: object | None = None
    org_groups: dict[UUID, UUID] = field(default_factory=dict)

    @property
    def is_postgres(self) -> bool:
        return self.connect is not None

    def _run(self, sql: str, params=()):
        if self.connect is None:
            return None
        with self.connect() as conn:
            cursor = conn.execute(sql, params)
            return cursor.fetchone() if cursor.description is not None else None

    def ensure_site(self, site_id: UUID) -> None:
        if self.connect is None:
            return
        org_id = UUID(int=site_id.int ^ 0x4E80DA390B27C1F5)
        self._run(
            "insert into org.organizations(id,code,name) values (%s,%s,'Operations test organization') "
            "on conflict (id) do nothing", (org_id, f"OPSORG-{org_id.hex}"),
        )
        group_id = self.org_groups.setdefault(org_id, UUID(int=org_id.int ^ 0x10C934F2A67D81B3))
        self._run(
            "insert into org.site_groups(id,org_id,code,name) values (%s,%s,%s,'Operations test group') "
            "on conflict (id) do nothing", (group_id, org_id, f"OPSG-{group_id.hex}"),
        )
        self._run(
            "insert into org.sites(id,group_id,code,name,timezone,active) values (%s,%s,%s,'Operations test site','UTC',true) "
            "on conflict (id) do nothing", (site_id, group_id, f"OPSS-{site_id.hex}"),
        )

    def ensure_user(self, user_id: UUID) -> None:
        if self.connect is None:
            return
        self._run(
            "insert into iam.users(id,issuer,subject,display_name,state) values (%s,'operations-test',%s,'Operations test user','active') "
            "on conflict (id) do nothing", (user_id, str(user_id)),
        )


class OperationsTestRepository:
    """Seeds only owner rows needed to run operations contracts on PostgreSQL."""

    def __init__(self, backend: OperationsBackend):
        self._backend = backend
        self._repository = backend.repository

    def __getattr__(self, name):
        return getattr(self._repository, name)

    def transaction(self):
        return self._repository.transaction()

    def put_rule(self, rule):
        self._backend.ensure_site(rule.site_id)
        for user_id in rule.recipients:
            self._backend.ensure_user(user_id)
        return self._repository.put_rule(rule)

    def put_fresh_source(self, source):
        self._backend.ensure_site(source.site_id)
        return self._repository.put_fresh_source(source)

    def add_fresh_check(self, check):
        self._backend.ensure_site(check.site_id)
        return self._repository.add_fresh_check(check)

    def put_alert(self, alert):
        self._backend.ensure_site(alert.site_id)
        if alert.owner_id is not None:
            self._backend.ensure_user(alert.owner_id)
        return self._repository.put_alert(alert)

    def put_signal(self, signal):
        self._backend.ensure_site(signal.site_id)
        return self._repository.put_signal(signal)

    def put_receipt(self, receipt):
        self._backend.ensure_site(receipt.site_id)
        self._backend.ensure_user(receipt.recipient_id)
        return self._repository.put_receipt(receipt)

    def put_incident(self, incident):
        self._backend.ensure_site(incident.site_id)
        for user_id in (incident.assignee_id, incident.confirmed_by_id, incident.closed_by_id):
            if user_id is not None:
                self._backend.ensure_user(user_id)
        return self._repository.put_incident(incident)

    def add_incident_action(self, action):
        self._backend.ensure_site(action.site_id)
        self._backend.ensure_user(action.actor_id)
        return self._repository.add_incident_action(action)

    def put_report(self, report):
        self._backend.ensure_site(report.site_id)
        self._backend.ensure_user(report.creator_id)
        return self._repository.put_report(report)

    def add_report_export(self, site_id, export):
        self._backend.ensure_site(site_id)
        self._backend.ensure_user(export.requester_id)
        return self._repository.add_report_export(site_id, export)

    def remove_rule_for_test(self, site_id: UUID, rule_id: UUID) -> None:
        if self._backend.connect is None:
            del self._repository.rules[(site_id, rule_id)]
            return
        with self._backend.connect() as conn:
            conn.execute("set session_replication_role=replica")
            conn.execute("delete from ops.rule_recipients where site_id=%s and rule_id=%s", (site_id, rule_id))
            conn.execute("delete from ops.rules where site_id=%s and id=%s", (site_id, rule_id))
            conn.execute("set session_replication_role=origin")


@pytest.fixture(params=("memory", "postgres"), ids=("memory", "postgres"))
def operations_repository_contract(request, monkeypatch):
    if request.param == "memory":
        backend = OperationsBackend(InMemoryOperationsRepository())
    else:
        connect = connect_from_dsn(request.getfixturevalue("pg_uri"))
        backend = OperationsBackend(PgOperationsRepository(connect), connect)
    repository = OperationsTestRepository(backend)
    monkeypatch.setattr(request.module, "InMemoryOperationsRepository", lambda: repository, raising=False)
    return backend, repository


@dataclass
class FieldBackend:
    repository: object
    connect: object | None = None
    site_orgs: dict[UUID, UUID] = field(default_factory=dict)
    groups: dict[UUID, UUID] = field(default_factory=dict)
    zones: set[tuple[UUID, UUID]] = field(default_factory=set)
    assignments: set[tuple[UUID, UUID]] = field(default_factory=set)
    users: set[UUID] = field(default_factory=set)
    orders: set[tuple[UUID, UUID]] = field(default_factory=set)

    @property
    def is_postgres(self) -> bool:
        return self.connect is not None

    def _run(self, sql: str, params=()):
        if self.connect is None:
            return None
        with self.connect() as conn:
            cursor = conn.execute(sql, params)
            return cursor.fetchone() if cursor.description is not None else None

    def ensure_site(self, site_id: UUID) -> UUID:
        org_id = self.site_orgs.setdefault(site_id, UUID(int=site_id.int ^ 0x31FA092E87C44E01))
        if self.connect is None:
            return org_id
        self._run(
            "insert into org.organizations(id,code,name) values (%s,%s,'Field test organization') on conflict (id) do nothing",
            (org_id, f"FIELD-ORG-{org_id.hex}"),
        )
        group_id = self.groups.setdefault(org_id, UUID(int=org_id.int ^ 0x2D47B31E6914C802))
        self._run(
            "insert into org.site_groups(id,org_id,code,name) values (%s,%s,%s,'Field test group') on conflict (id) do nothing",
            (group_id, org_id, f"FIELD-GROUP-{group_id.hex}"),
        )
        self._run(
            "insert into org.sites(id,group_id,code,name,timezone,active) values (%s,%s,%s,'Field test site','UTC',true) "
            "on conflict (id) do nothing", (site_id, group_id, f"FIELD-SITE-{site_id.hex}"),
        )
        return org_id

    def ensure_user(self, user_id: UUID) -> None:
        if self.connect is None or user_id in self.users:
            return
        self._run(
            "insert into iam.users(id,issuer,subject,display_name,state) "
            "values (%s,'field-test',%s,'Field test user','active') on conflict (id) do nothing",
            (user_id, str(user_id)),
        )
        self.users.add(user_id)

    def ensure_zone(self, site_id: UUID, zone_id: UUID) -> None:
        key = (site_id, zone_id)
        if self.connect is None or key in self.zones:
            return
        self.ensure_site(site_id)
        building_id = UUID(int=zone_id.int ^ 0x5561C73A0F2DE9B4)
        floor_id = UUID(int=zone_id.int ^ 0x84C9102A6E377A59)
        self._run(
            "insert into org.buildings(id,site_id,code,name) values (%s,%s,%s,'Field test building') on conflict (id) do nothing",
            (building_id, site_id, f"FIELD-B-{building_id.hex}"),
        )
        self._run(
            "insert into org.floors(id,site_id,building_id,code,level) values (%s,%s,%s,%s,1) on conflict (id) do nothing",
            (floor_id, site_id, building_id, f"FIELD-F-{floor_id.hex}"),
        )
        self._run(
            "insert into org.zones(id,site_id,building_id,floor_id,code) values (%s,%s,%s,%s,%s) on conflict (id) do nothing",
            (zone_id, site_id, building_id, floor_id, f"FIELD-Z-{zone_id.hex}"),
        )
        self.zones.add(key)

    def ensure_assignment(self, site_id: UUID, assignment_id: UUID, actor_id: UUID) -> None:
        key = (site_id, assignment_id)
        if self.connect is None or key in self.assignments:
            return
        self.ensure_site(site_id)
        self.ensure_user(actor_id)
        order_id = UUID(int=assignment_id.int ^ 0x4156A0D9C77E310B)
        item_id = UUID(int=assignment_id.int ^ 0x7E01C348A52FDB69)
        # The field contract uses the real cleaning service for assignments. Test
        # rows only satisfy mobile's composite foreign key and remain test-owned.
        with self.connect() as conn:
            conn.execute("set session_replication_role=replica")
            conn.execute(
                "insert into clean.orders(id,site_id,code,zone_ver_id,source,priority,due_at,state,maker_id) "
                "values (%s,%s,%s,%s,'manual',1,now(),'open',%s) on conflict (id) do nothing",
                (order_id, site_id, f"FIELD-O-{order_id.hex}", uuid4(), actor_id),
            )
            conn.execute(
                "insert into clean.items(id,site_id,order_id,service_id,mandatory,qty,unit,state,progress) "
                "values (%s,%s,%s,%s,true,1,'item','open',0) on conflict (id) do nothing",
                (item_id, site_id, order_id, uuid4()),
            )
            conn.execute(
                'insert into clean.assignments(id,site_id,item_id,owner_id,shift_id,"window",state,assigned_by_id) '
                "values (%s,%s,%s,%s,%s,'[2020-01-01,infinity)'::tstzrange,'assigned',%s) on conflict (id) do nothing",
                (assignment_id, site_id, item_id, uuid4(), uuid4(), actor_id),
            )
            conn.execute("set session_replication_role=origin")
        self.assignments.add(key)

    def ensure_order(self, site_id: UUID, order_id: UUID, actor_id: UUID) -> None:
        key = (site_id, order_id)
        if self.connect is None or key in self.orders:
            return
        self.ensure_site(site_id)
        self.ensure_user(actor_id)
        with self.connect() as conn:
            conn.execute("set session_replication_role=replica")
            conn.execute(
                "insert into clean.orders(id,site_id,code,zone_ver_id,source,priority,due_at,state,maker_id) "
                "values (%s,%s,%s,%s,'manual',1,now(),'open',%s) on conflict (id) do nothing",
                (order_id, site_id, f"FIELD-O-{order_id.hex}", uuid4(), actor_id),
            )
            conn.execute("set session_replication_role=origin")
        self.orders.add(key)

    def ensure_file(self, evidence: FieldEvidence) -> None:
        if self.connect is None:
            return
        org_id = self.ensure_site(evidence.site_id)
        self._run(
            "insert into sys.files(id,org_id,site_id,object_key,mime,size_bytes,digest,state,purpose) "
            "values (%s,%s,%s,%s,%s,%s,%s,'ready','mobile_evidence') on conflict (id) do nothing",
            (evidence.file_id, org_id, evidence.site_id, f"field-test-{evidence.file_id.hex}", evidence.mime,
             evidence.size_bytes, evidence.digest),
        )


class FieldTestRepository:
    """Seeds only the owning-module rows needed by mobile foreign keys in tests."""

    def __init__(self, backend: FieldBackend):
        self._backend = backend
        self._repository = backend.repository

    def __getattr__(self, name):
        return getattr(self._repository, name)

    def transaction(self):
        return self._repository.transaction()

    def put_checkpoint(self, checkpoint: Checkpoint):
        self._backend.ensure_zone(checkpoint.site_id, checkpoint.zone_id)
        return self._repository.put_checkpoint(checkpoint)

    def put_checkin(self, checkin: FieldCheckin):
        self._backend.ensure_assignment(checkin.site_id, checkin.assignment_id, checkin.actor_user_id)
        self._backend.ensure_user(checkin.actor_user_id)
        return self._repository.put_checkin(checkin)

    def put_evidence(self, evidence: FieldEvidence):
        self._backend.ensure_assignment(evidence.site_id, evidence.assignment_id, evidence.uploaded_by_id)
        self._backend.ensure_zone(evidence.site_id, evidence.zone_id)
        self._backend.ensure_user(evidence.uploaded_by_id)
        self._backend.ensure_file(evidence)
        return self._repository.put_evidence(evidence)

    def put_inspection(self, inspection: FieldInspection):
        self._backend.ensure_order(inspection.site_id, inspection.order_id, inspection.inspector_id)
        return self._repository.put_inspection(inspection)

    def put_sync_receipt(self, key, receipt: SyncReceipt):
        self._backend.ensure_assignment(receipt.site_id, receipt.assignment_id, receipt.actor_id)
        self._backend.ensure_user(receipt.actor_id)
        return self._repository.put_sync_receipt(key, receipt)

    def put_downloaded_assignment(self, site_id, actor_id, client_id, assignment_id, ver, generated_at=None):
        self._backend.ensure_assignment(site_id, assignment_id, actor_id)
        self._backend.ensure_user(actor_id)
        return self._repository.put_downloaded_assignment(
            site_id, actor_id, client_id, assignment_id, ver, generated_at,
        )

    def set_last_happened_at(self, site_id, assignment_id, actor_id, kind, happened_at):
        self._backend.ensure_assignment(site_id, assignment_id, actor_id)
        self._backend.ensure_user(actor_id)
        return self._repository.set_last_happened_at(site_id, assignment_id, actor_id, kind, happened_at)


@pytest.fixture(params=("memory", "postgres"), ids=("memory", "postgres"))
def field_repo_backend(request, monkeypatch):
    if request.param == "memory":
        backend = FieldBackend(InMemoryFieldRepository())
    else:
        connect = connect_from_dsn(request.getfixturevalue("pg_uri"))
        backend = FieldBackend(PgFieldRepository(connect), connect)
    repository = FieldTestRepository(backend)
    monkeypatch.setattr(request.module, "InMemoryFieldRepository", lambda: repository, raising=False)
    return backend, repository

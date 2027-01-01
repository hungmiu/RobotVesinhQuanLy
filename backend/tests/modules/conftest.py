"""Shared in-memory/PostgreSQL inventory contract fixtures."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from app.core.pg import connect_from_dsn
from app.modules.inventory.domain import Balance, Lot, Material, Warehouse
from app.modules.inventory.repository import InMemoryInventoryRepository
from app.modules.inventory.repository_pg import PgInventoryRepository
from app.modules.inventory.service import InventoryService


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

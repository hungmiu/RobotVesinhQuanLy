"""Lazy PostgreSQL test server and shared contracts repository fixtures."""

import os
import subprocess
import sys
import threading
from pathlib import Path
from dataclasses import dataclass, field
from uuid import UUID, NAMESPACE_URL, uuid4, uuid5

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session")
def pg_uri(tmp_path_factory):
    pgserver = pytest.importorskip("pgserver")
    pytest.importorskip("psycopg")
    server = pgserver.get_server(tmp_path_factory.mktemp("pg"), cleanup_mode="stop")
    uri = server.get_uri()
    env = {
        **os.environ,
        "VCLEAN_DATABASE_URL": uri.replace("postgresql://", "postgresql+psycopg://"),
        "VCLEAN_SKIP_EXTENSIONS": "1",
    }
    out = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert out.returncode == 0, out.stderr[-2000:]
    return uri


@dataclass
class ContractsBackend:
    repository: object
    connect: object | None = None
    org_groups: dict[UUID, UUID] = field(default_factory=dict)
    customer_orgs: dict[UUID, UUID] = field(default_factory=dict)
    contract_orgs: dict[UUID, UUID] = field(default_factory=dict)
    zone_versions: dict[UUID, object] = field(default_factory=dict)

    @property
    def is_postgres(self) -> bool:
        return self.connect is not None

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
            "insert into org.organizations(id,code,name) values (%s,%s,'Contracts test organization') "
            "on conflict(id) do nothing", (org_id, f"CONTRACT-ORG-{org_id.hex}"),
        )
        group_id = self.org_groups.setdefault(org_id, uuid5(NAMESPACE_URL, f"contracts-test-group:{org_id}"))
        self._run(
            "insert into org.site_groups(id,org_id,code,name) values (%s,%s,%s,'Contracts test group') "
            "on conflict(id) do nothing", (group_id, org_id, f"CONTRACT-GROUP-{group_id.hex}"),
        )

    def ensure_site(self, site_id: UUID, org_id: UUID) -> None:
        if self.connect is None:
            self.repository.bind_site_org(site_id, org_id)
            return
        self.ensure_org(org_id)
        group_id = self.org_groups[org_id]
        self._run(
            "insert into org.sites(id,group_id,code,name,timezone,active) values (%s,%s,%s,'Contracts test site','UTC',true) "
            "on conflict(id) do nothing", (site_id, group_id, f"CONTRACT-SITE-{site_id.hex}"),
        )

    def ensure_user(self, user_id: UUID) -> None:
        if self.connect is None:
            return
        self._run(
            "insert into iam.users(id,issuer,subject,display_name,state) "
            "values (%s,'contracts-test',%s,'Contracts test user','active') on conflict(id) do nothing",
            (user_id, str(user_id)),
        )

    def ensure_zone_version(self, value) -> None:
        self.zone_versions[value.id] = value
        if self.connect is None:
            return
        org_id = uuid5(NAMESPACE_URL, f"contracts-test-site-org:{value.site_id}")
        self.ensure_site(value.site_id, org_id)
        building_id = uuid5(NAMESPACE_URL, f"contracts-test-building:{value.site_id}:{value.id}")
        floor_id = uuid5(NAMESPACE_URL, f"contracts-test-floor:{value.site_id}:{value.id}")
        zone_id = uuid5(NAMESPACE_URL, f"contracts-test-zone:{value.site_id}:{value.id}")
        self._run(
            "insert into org.buildings(id,site_id,code,name) values (%s,%s,%s,'Contracts test building') "
            "on conflict(id) do nothing", (building_id, value.site_id, f"CT-B-{building_id.hex}"),
        )
        self._run(
            "insert into org.floors(id,site_id,building_id,code,level) values (%s,%s,%s,%s,1) "
            "on conflict(id) do nothing", (floor_id, value.site_id, building_id, f"CT-F-{floor_id.hex}"),
        )
        self._run(
            "insert into org.zones(id,site_id,building_id,floor_id,code) values (%s,%s,%s,%s,%s) "
            "on conflict(id) do nothing", (zone_id, value.site_id, building_id, floor_id, f"CT-Z-{zone_id.hex}"),
        )
        self._run(
            "insert into org.zone_versions(id,site_id,zone_id,name,area_m2,surface,hours,valid) "
            "values (%s,%s,%s,'Contracts test zone',1,'tile','{}'::jsonb,tstzrange(%s,%s,'[)')) "
            "on conflict(id) do nothing",
            (value.id, value.site_id, zone_id, value.valid_from, value.valid_to),
        )

    def ensure_file(self, org_id: UUID, site_id: UUID, file_id: UUID) -> None:
        if self.connect is None:
            return
        self.ensure_site(site_id, org_id)
        self._run(
            "insert into sys.files(id,org_id,site_id,object_key,mime,size_bytes,digest,state,purpose) "
            "values (%s,%s,%s,%s,'application/pdf',32,%s,'ready','contract') on conflict(id) do nothing",
            (file_id, org_id, site_id, f"contracts-test-{file_id.hex}", "b" * 64),
        )

    def ensure_service(self, org_id: UUID, service_id: UUID) -> None:
        if self.connect is None:
            return
        self.ensure_org(org_id)
        self._run(
            "insert into clean.services(id,org_id,code,name,method,evidence_rule) "
            "values (%s,%s,%s,'Contracts test service','manual','{}'::jsonb) on conflict(id) do nothing",
            (service_id, org_id, f"CT-SVC-{service_id.hex}"),
        )


class ContractsTestRepository:
    """Seeds FK owner rows while exercising the real contracts repository."""

    def __init__(self, backend: ContractsBackend):
        self._backend = backend
        self._repository = backend.repository

    def __getattr__(self, name):
        if name == "zone_versions":
            return self._backend.zone_versions
        return getattr(self._repository, name)

    def atomic(self):
        return self._repository.atomic()

    def put_customer(self, org_id, customer):
        self._backend.customer_orgs[customer.id] = org_id
        self._backend.ensure_org(org_id)
        return self._repository.put_customer(org_id, customer)

    def put_contract(self, org_id, contract):
        self._backend.contract_orgs[contract.id] = org_id
        for site_id in contract.site_ids:
            self._backend.ensure_site(site_id, org_id)
        return self._repository.put_contract(org_id, contract)

    def put_term(self, site_id, term):
        org_id = self._backend.contract_orgs[term.contract_id]
        self._backend.ensure_user(term.maker_id) if term.maker_id is not None else None
        self._backend.ensure_user(term.approved_by_id) if term.approved_by_id is not None else None
        self._backend.ensure_file(org_id, site_id, term.file_id)
        return self._repository.put_term(site_id, term)

    def put_zone_version(self, site_id, value):
        self._backend.ensure_zone_version(value)
        return self._repository.put_zone_version(site_id, value) if not self._backend.is_postgres else None

    def get_zone_version(self, site_id, zone_version_id):
        if not self._backend.is_postgres:
            return self._repository.get_zone_version(site_id, zone_version_id)
        return self._repository.get_zone_version(site_id, zone_version_id)

    def put_obligation(self, site_id, value):
        term = self._repository.get_term(site_id, value.term_id)
        if term is not None:
            org_id = self._backend.contract_orgs[term.contract_id]
            self._backend.ensure_service(org_id, value.service_id)
            self._backend.ensure_user(value.maker_id)
            if value.approved_by_id is not None:
                self._backend.ensure_user(value.approved_by_id)
        return self._repository.put_obligation(site_id, value)

    def put_settlement(self, site_id, value, **kwargs):
        org_id = self._backend.contract_orgs.get(value.contract_id)
        if org_id is not None:
            self._backend.ensure_site(site_id, org_id)
        for user_id in (value.maker_id, value.submitted_by_id, value.reopened_by_id, value.last_edited_by_id):
            if user_id is not None:
                self._backend.ensure_user(user_id)
        return self._repository.put_settlement(site_id, value, **kwargs)

    def put_confirmation(self, site_id, value):
        self._backend.ensure_user(value.actor_id)
        return self._repository.put_confirmation(site_id, value)


@dataclass
class CleaningBackend:
    repository: object
    connect: object | None = None
    group_ids: dict[UUID, UUID] = field(default_factory=dict)
    org_ids: dict[UUID, UUID] = field(default_factory=dict)
    _seed_lock: object = field(default_factory=threading.RLock)

    @property
    def is_postgres(self) -> bool:
        return self.connect is not None

    def _run(self, sql: str, params=()):
        if self.connect is None:
            return None
        with self.connect() as conn:
            cursor = conn.execute(sql, params)
            return cursor.fetchone() if cursor.description is not None else None

    def ensure_user(self, user_id: UUID) -> None:
        if self.connect is None:
            return
        self._run(
            "insert into iam.users(id,issuer,subject,display_name,state) "
            "values (%s,'cleaning-test',%s,'Cleaning test user','active') on conflict(id) do nothing",
            (user_id, str(user_id)),
        )

    def ensure_site(self, site_id: UUID) -> UUID:
        if self.connect is None:
            return uuid5(NAMESPACE_URL, f"cleaning-test-org:{site_id}")
        org_id = self.org_ids.setdefault(site_id, uuid5(NAMESPACE_URL, f"cleaning-test-org:{site_id}"))
        group_id = self.group_ids.setdefault(site_id, uuid5(NAMESPACE_URL, f"cleaning-test-group:{site_id}"))
        self._run("insert into org.organizations(id,code,name) values (%s,%s,'Cleaning test org') on conflict(id) do nothing",
                  (org_id, f"CLEAN-ORG-{org_id.hex}"))
        self._run(
            "insert into org.site_groups(id,org_id,code,name) values (%s,%s,%s,'Cleaning test group') "
            "on conflict(id) do nothing", (group_id, org_id, f"CLEAN-GROUP-{group_id.hex}"),
        )
        self._run(
            "insert into org.sites(id,group_id,code,name,timezone,active) values (%s,%s,%s,'Cleaning test site','UTC',true) "
            "on conflict(id) do nothing", (site_id, group_id, f"CLEAN-SITE-{site_id.hex}"),
        )
        return org_id

    def ensure_zone(self, site_id: UUID, zone_id: UUID) -> None:
        if self.connect is None:
            return
        self.ensure_site(site_id)
        building_id = uuid5(NAMESPACE_URL, f"cleaning-test-building:{site_id}")
        floor_id = uuid5(NAMESPACE_URL, f"cleaning-test-floor:{site_id}")
        self._run(
            "insert into org.buildings(id,site_id,code,name) values (%s,%s,%s,'Cleaning test building') "
            "on conflict(id) do nothing", (building_id, site_id, f"CLEAN-B-{site_id.hex}"),
        )
        self._run(
            "insert into org.floors(id,site_id,building_id,code,level) values (%s,%s,%s,%s,1) "
            "on conflict(id) do nothing", (floor_id, site_id, building_id, f"CLEAN-F-{site_id.hex}"),
        )
        self._run(
            "insert into org.zones(id,site_id,building_id,floor_id,code) values (%s,%s,%s,%s,%s) "
            "on conflict(id) do nothing", (zone_id, site_id, building_id, floor_id, f"CLEAN-Z-{zone_id.hex}"),
        )

    def ensure_occurrence(self, site_id: UUID, occurrence_id: UUID, zone_id: UUID,
                          start_at, due_at, actor_id: UUID) -> None:
        if self.connect is None:
            return
        with self._seed_lock:
            org_id = self.ensure_site(site_id)
            self.ensure_user(actor_id)
            service_id = uuid5(NAMESPACE_URL, f"cleaning-test-service:{site_id}")
            customer_id = uuid5(NAMESPACE_URL, f"cleaning-test-customer:{site_id}")
            contract_id = uuid5(NAMESPACE_URL, f"cleaning-test-contract:{site_id}")
            contract_site_id = uuid5(NAMESPACE_URL, f"cleaning-test-contract-site:{site_id}")
            term_id = uuid5(NAMESPACE_URL, f"cleaning-test-term:{site_id}")
            file_id = uuid5(NAMESPACE_URL, f"cleaning-test-file:{site_id}")
            maker_id = uuid5(NAMESPACE_URL, f"cleaning-test-maker:{site_id}")
            reviewer_id = uuid5(NAMESPACE_URL, f"cleaning-test-reviewer:{site_id}")
            obligation_id = uuid5(NAMESPACE_URL, f"cleaning-test-obligation:{site_id}:{occurrence_id}")
            approval_id = uuid5(NAMESPACE_URL, f"cleaning-test-approval:{site_id}:{occurrence_id}")
            self.ensure_user(maker_id)
            self.ensure_user(reviewer_id)
            self.ensure_zone(site_id, zone_id)
            zone_version_id = self._run(
                "select id from org.zone_versions where site_id=%s and zone_id=%s and valid @> %s "
                "order by insert_seq limit 1", (site_id, zone_id, start_at),
            )
            if zone_version_id is None:
                raise AssertionError("cleaning test occurrence needs a seeded zone version")
            self._run(
                "insert into clean.services(id,org_id,code,name,method,evidence_rule) "
                "values (%s,%s,%s,'Cleaning test service','manual','{}'::jsonb) on conflict(id) do nothing",
                (service_id, org_id, f"CLEAN-SVC-{site_id.hex}"),
            )
            self._run(
                "insert into contract.customers(id,org_id,code,name) values (%s,%s,%s,'Cleaning test customer') "
                "on conflict(id) do nothing", (customer_id, org_id, f"CLEAN-CUST-{site_id.hex}"),
            )
            self._run(
                "insert into contract.contracts(id,customer_id,code,\"start\",\"end\",state,org_id) "
                "values (%s,%s,%s,'2020-01-01','2035-12-31','active',%s) on conflict(id) do nothing",
                (contract_id, customer_id, f"CLEAN-CONTRACT-{site_id.hex}", org_id),
            )
            self._run(
                "insert into contract.contract_sites(id,site_id,contract_id,org_id) values (%s,%s,%s,%s) "
                "on conflict(id) do nothing", (contract_site_id, site_id, contract_id, org_id),
            )
            self._run(
                "insert into sys.files(id,org_id,site_id,object_key,mime,size_bytes,digest,state,purpose) "
                "values (%s,%s,%s,%s,'application/pdf',32,%s,'ready','contract') on conflict(id) do nothing",
                (file_id, org_id, site_id, f"cleaning-test-file-{site_id.hex}", "c" * 64),
            )
            self._run(
                "insert into contract.terms(id,contract_id,revision,valid,file_id,state,maker_id,approved_by_id) "
                "values (%s,%s,1,tstzrange('2020-01-01','2036-01-01','[)'),%s,'approved',%s,%s) "
                "on conflict(id) do nothing", (term_id, contract_id, file_id, maker_id, reviewer_id),
            )
            self._run(
                "insert into contract.term_sites(site_id,contract_id,term_id) values (%s,%s,%s) "
                "on conflict(site_id,term_id) do nothing", (site_id, contract_id, term_id),
            )
            self._run(
                "insert into iam.approvals(id,site_id,kind,target_type,target_id,revision,maker_id,reviewer_id,decision,decided_at) "
                "values (%s,%s,'cleaning-test','obligation',%s,1,%s,%s,'approved',now()) on conflict(id) do nothing",
                (approval_id, site_id, obligation_id, maker_id, reviewer_id),
            )
            self._run(
                "insert into contract.obligations(id,site_id,term_id,zone_ver_id,service_id,code,unit,qty,cadence,criteria,"
                "approval_id,maker_id,approved_by_id,state) values (%s,%s,%s,%s,%s,%s,'task',1,'{}'::jsonb,'{}'::jsonb,"
                "%s,%s,%s,'approved') on conflict(id) do nothing",
                (obligation_id, site_id, term_id, zone_version_id[0], service_id,
                 f"CLEAN-OB-{occurrence_id.hex}", approval_id, maker_id, reviewer_id),
            )
            self._run(
                "insert into contract.occurrences(id,site_id,obligation_id,slot_at,due_at,qty,state) "
                "values (%s,%s,%s,%s,%s,1,'planned') on conflict(id) do nothing",
                (occurrence_id, site_id, obligation_id, start_at, due_at),
            )


class CleaningTestRepository:
    """Explicitly seeds owner-table dependencies before calls to the real repository."""

    def __init__(self, backend: CleaningBackend):
        self._backend = backend
        self._repository = backend.repository

    def __getattr__(self, name):
        return getattr(self._repository, name)

    def transaction(self):
        return self._repository.transaction()

    def put_zone_versions(self, site_id, zone_id, versions):
        self._backend.ensure_zone(site_id, zone_id)
        return self._repository.put_zone_versions(site_id, zone_id, versions)

    def put_plan(self, site_id, plan):
        self._backend.ensure_site(site_id)
        self._backend.ensure_user(plan.owner_id)
        if plan.approver_id is not None:
            self._backend.ensure_user(plan.approver_id)
        return self._repository.put_plan(site_id, plan)

    def _seed_order(self, site_id, order):
        self._backend.ensure_site(site_id)
        self._backend.ensure_user(order.created_by)
        for user_id in order.assignees | order.workers | frozenset({order.pending_receiver, order.inspected_by}):
            if user_id is not None:
                self._backend.ensure_user(user_id)
        if order.occurrence_id is not None:
            self._backend.ensure_occurrence(site_id, order.occurrence_id, order.zone_id,
                                            order.start_at, order.due_at, order.created_by)

    def put_order(self, site_id, order):
        self._seed_order(site_id, order)
        return self._repository.put_order(site_id, order)

    def insert_order_for_slot(self, site_id, order):
        self._seed_order(site_id, order)
        return self._repository.insert_order_for_slot(site_id, order)

    def insert_order_for_occurrence(self, site_id, order):
        self._seed_order(site_id, order)
        return self._repository.insert_order_for_occurrence(site_id, order)

    def insert_order_unplanned(self, site_id, order):
        self._seed_order(site_id, order)
        return self._repository.insert_order_unplanned(site_id, order)

    def put_item(self, site_id, item):
        return self._repository.put_item(site_id, item)


@pytest.fixture(params=("memory", "postgres"), ids=("memory", "postgres"))
def cleaning_repository_backend(request, monkeypatch):
    from app.core.pg import connect_from_dsn
    from app.modules.cleaning.repository import InMemoryCleaningRepository
    from app.modules.cleaning.repository_pg import PgCleaningRepository

    if request.param == "memory":
        backend = CleaningBackend(InMemoryCleaningRepository())
    else:
        connect = connect_from_dsn(request.getfixturevalue("pg_uri"))
        backend = CleaningBackend(PgCleaningRepository(connect), connect)
    repository = CleaningTestRepository(backend)
    # These tests use module-level site IDs. Give each parametrized case a new
    # site so the shared session PostgreSQL database cannot leak prior test rows.
    if hasattr(request.module, "SITE"):
        monkeypatch.setattr(request.module, "SITE", uuid4())
    if hasattr(request.module, "ZONE"):
        monkeypatch.setattr(request.module, "ZONE", uuid4())
    if hasattr(request.module, "OTHER_ZONE"):
        monkeypatch.setattr(request.module, "OTHER_ZONE", uuid4())
    return backend, repository


@pytest.fixture
def pg_cleaning_context(pg_uri):
    from datetime import datetime, timezone
    from decimal import Decimal

    from app.core.pg import connect_from_dsn
    from app.modules.cleaning.domain import ZoneVersion
    from app.modules.cleaning.repository_pg import PgCleaningRepository
    from app.modules.cleaning.service import CleaningService

    connect = connect_from_dsn(pg_uri)
    backend = CleaningBackend(PgCleaningRepository(connect), connect)
    repository = CleaningTestRepository(backend)
    site_id, zone_id = uuid4(), uuid4()
    service = CleaningService(repository, lambda _site: "UTC")
    zone_version = ZoneVersion(uuid4(), site_id, zone_id, "Cleaning PG test zone", Decimal("16"), "tile",
                               datetime(2026, 1, 1, tzinfo=timezone.utc))
    service.add_zone_version(zone_version)
    return backend, repository, service, site_id, zone_id, zone_version


@pytest.fixture(params=("memory", "postgres"), ids=("memory", "postgres"))
def contracts_repository_backend(request, monkeypatch):
    from app.core.pg import connect_from_dsn
    from app.modules.contracts.repository import InMemoryContractsRepository
    from app.modules.contracts.repository_pg import PgContractsRepository

    if request.param == "memory":
        backend = ContractsBackend(InMemoryContractsRepository())
    else:
        connect = connect_from_dsn(request.getfixturevalue("pg_uri"))
        backend = ContractsBackend(PgContractsRepository(connect), connect)
    repository = ContractsTestRepository(backend)
    monkeypatch.setattr(request.module, "InMemoryContractsRepository", lambda: repository, raising=False)
    return backend, repository

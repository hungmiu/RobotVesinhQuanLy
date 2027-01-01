"""Lazy PostgreSQL test server and shared contracts repository fixtures."""

import os
import subprocess
import sys
from pathlib import Path
from dataclasses import dataclass, field
from uuid import UUID, NAMESPACE_URL, uuid5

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

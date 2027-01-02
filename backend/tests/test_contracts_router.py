from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.modules.admin.domain import Grant, Role, SITE_WIDE
from app.modules.cleaning.domain import Cadence
from app.modules.contracts.domain import OccurrenceOrderResult, Settlement, SettlementState, ZoneVersionRef
from app.modules.contracts.repository import InMemoryContractsRepository
from app.modules.contracts.router import ContractsAccessContext, router
from app.modules.contracts.service import ContractsService


UTC = timezone.utc
NOW = datetime(2026, 1, 1, tzinfo=UTC)
pytestmark = pytest.mark.usefixtures("contracts_repository_backend")


class SiteZoneProvider:
    def __init__(self, repository):
        self.repository = repository

    def get_zone_version(self, site_id, zone_version_id):
        return self.repository.get_zone_version(site_id, zone_version_id)


def setup_service():
    repo = InMemoryContractsRepository()
    org_id, site_id, user_id = uuid4(), uuid4(), uuid4()
    service = ContractsService(repo, site_timezone=lambda _site: "UTC", zone_version_provider=SiteZoneProvider(repo))
    customer = service.create_customer(org_id=org_id, code="ACME", name="Acme")
    contract = service.create_contract(org_id=org_id, customer_id=customer.id, code="C-01", start=date(2026, 1, 1), end=date(2026, 12, 31),
        site_ids=frozenset({site_id}),
    )
    repo.put_zone_version(site_id, ZoneVersionRef(
        uuid4(), site_id, datetime(2026, 1, 1, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC),
    ))
    term = service.add_term(site_id=site_id, contract_id=contract.id, file_id=uuid4(), valid_from=datetime(2026, 1, 1, tzinfo=UTC),
        valid_to=datetime(2027, 1, 1, tzinfo=UTC), maker_id=uuid4(),
    )
    return repo, service, org_id, site_id, user_id, customer, contract, term


class Publisher:
    def publish(self, *, site_id, occurrences):
        return None


class BrokenPublisher:
    def publish(self, *, site_id, occurrences):
        raise RuntimeError("private provider detail")


class Results:
    def __init__(self, rows=()):
        self.rows = tuple(rows)

    def results_for_occurrences(self, *, site_id, occurrence_ids):
        return [row for row in self.rows if row.occurrence_id in set(occurrence_ids)]


def make_grant(user_id, site_id, role, *, scopes=frozenset({SITE_WIDE}), explicit=frozenset()):
    return Grant(user_id, site_id, role, NOW - timedelta(days=10), None, "active", 1, scopes, explicit)


def build_client(service, contexts=None):
    app = FastAPI()
    app.include_router(router)
    app.state.contracts_service = service
    if contexts is not None:
        def provider(request):
            token = request.headers.get("authorization", "").removeprefix("Bearer ")
            context = contexts.get(token)
            if context is None:
                raise HTTPException(status_code=401, detail="invalid test session")
            return context
        app.state.contracts_access_context_provider = provider
    return TestClient(app)


def bearer(client, token, method, path, **kwargs):
    headers = kwargs.pop("headers", {})
    headers["Authorization"] = f"Bearer {token}"
    return client.request(method, f"/api/contracts{path}", headers=headers, **kwargs)


def test_routes_fail_closed_without_access_context_or_service():
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    assert client.get("/api/contracts/customers").status_code == 503

    _, service, _, site_id, user_id, *_ = setup_service()
    app2 = FastAPI()
    app2.include_router(router)
    app2.state.contracts_access_context_provider = lambda _: ContractsAccessContext(
        user_id, site_id, [make_grant(user_id, site_id, Role.HD)], NOW,
    )
    assert TestClient(app2).get("/api/contracts/customers").status_code == 503


def test_customer_and_contract_routes_enforce_org_site_and_sitewide_permission():
    repo, service, org_id, site_id, user_id, customer, contract, term = setup_service()
    contexts = {
        "hd": ContractsAccessContext(user_id, site_id, [make_grant(user_id, site_id, Role.HD)], NOW, org_id),
        "foreign": ContractsAccessContext(uuid4(), site_id, [make_grant(uuid4(), site_id, Role.HD)], NOW, org_id),
        "narrow": ContractsAccessContext(
            user_id, site_id, [make_grant(user_id, site_id, Role.HD, scopes=frozenset({("contract", contract.id)}))],
            NOW, org_id,
        ),
    }
    foreign_org_customer = service.create_customer(org_id=uuid4(), code="OTHER", name="Outside")
    site_b = uuid4()
    contract_b = service.create_contract(org_id=org_id, customer_id=customer.id, code="B-01", start=date(2026, 1, 1), end=date(2026, 12, 31),
        site_ids=frozenset({site_b}),
    )
    client = build_client(service, contexts)
    created = bearer(client, "hd", "POST", "/customers", json={"code": "NEW", "name": "New customer"})
    assert created.status_code == 201
    bad_org = bearer(client, "hd", "POST", "/contracts", json={
        "customer_id": str(foreign_org_customer.id), "code": "X", "start": "2026-01-01", "end": "2026-12-31",
        "site_ids": [str(site_id)],
    })
    assert bad_org.status_code == 404
    outsider_site = bearer(client, "hd", "GET", f"/contracts/{contract_b.id}", headers={"X-Site-Id": str(site_b)})
    assert outsider_site.status_code == 404
    no_sitewide = bearer(client, "narrow", "GET", "/contracts")
    assert no_sitewide.status_code == 404
    no_auth = client.get("/api/contracts/contracts", headers={"X-User-Id": str(user_id), "X-Site-Id": str(site_id)})
    assert no_auth.status_code == 401


def test_customer_list_requires_each_customers_contract_scope_for_kh():
    _, service, org_id, site_id, maker_id, customer_a, contract_a, _ = setup_service()
    customer_b = service.create_customer(org_id=org_id, code="BETA", name="Beta")
    contract_b = service.create_contract(org_id=org_id, customer_id=customer_b.id, code="C-02", start=date(2026, 1, 1), end=date(2026, 12, 31),
        site_ids=frozenset({site_id}),
    )
    kh_a = uuid4()
    kh_site = uuid4()
    contexts = {
        "kh-a": ContractsAccessContext(
            kh_a, site_id, [make_grant(
                kh_a, site_id, Role.KH, scopes=frozenset({("contract", contract_a.id)}),
                explicit=frozenset({"05.respond_sign"}),
            )], NOW, org_id,
        ),
        "kh-site": ContractsAccessContext(
            kh_site, site_id, [make_grant(
                kh_site, site_id, Role.KH, scopes=frozenset({SITE_WIDE}),
                explicit=frozenset({"05.respond_sign"}),
            )], NOW, org_id,
        ),
        "staff": ContractsAccessContext(
            maker_id, site_id, [make_grant(maker_id, site_id, Role.HD)], NOW, org_id,
        ),
    }
    client = build_client(service, contexts)

    customer_response = bearer(client, "kh-a", "GET", "/customers")
    assert customer_response.status_code == 200, customer_response.text
    assert [row["id"] for row in customer_response.json()] == [str(customer_a.id)]
    assert bearer(client, "kh-site", "GET", "/customers").json() == []
    staff_customers = bearer(client, "staff", "GET", "/customers")
    assert {row["id"] for row in staff_customers.json()} == {str(customer_a.id), str(customer_b.id)}


def test_term_obligation_and_occurrence_denials_use_404_before_resource_lookup():
    repo, service, org_id, site_id, creator_id, _, contract, term = setup_service()
    service.approve_term(site_id=site_id, contract_id=contract.id, term_id=term.id, approver_id=uuid4())
    obligation = service.create_obligation(
        site_id=site_id, term_id=term.id, zone_version_id=next(iter(repo.zone_versions)), service_id=uuid4(),
        code="PRIVATE", unit="m2", qty=Decimal("5"),
        cadence=Cadence("daily", (time(8),), timedelta(minutes=30)), criteria={}, maker_id=creator_id,
    )
    user_id = uuid4()
    context = ContractsAccessContext(
        user_id, site_id, [make_grant(user_id, site_id, Role.VH)], NOW, org_id,
    )
    client = build_client(service, {"vh": context})
    missing_id = uuid4()
    term_path = f"/contracts/{contract.id}/terms/{term.id}/approve"
    missing_term_path = f"/contracts/{contract.id}/terms/{missing_id}/approve"
    assert bearer(client, "vh", "POST", term_path).status_code == 404
    assert bearer(client, "vh", "POST", missing_term_path).status_code == 404
    term_create = bearer(client, "vh", "POST", f"/contracts/{contract.id}/terms", json={
        "file_id": str(uuid4()), "valid_from": "2026-02-01T00:00:00Z",
    })
    assert term_create.status_code == 404
    assert bearer(client, "vh", "POST", f"/obligations/{obligation.id}/approve").status_code == 404
    assert bearer(client, "vh", "POST", f"/obligations/{missing_id}/approve").status_code == 404
    for target_contract_id in (contract.id, missing_id):
        response = bearer(client, "vh", "POST", f"/contracts/{target_contract_id}/occurrences/preview", json={
            "first_day": "2026-01-01", "last_day": "2026-01-02",
        })
        assert response.status_code == 404


def test_customer_only_sees_approved_contract_terms_and_not_internal_obligations():
    _, service, org_id, site_id, maker_id, _, contract, term = setup_service()
    service.approve_term(site_id=site_id, contract_id=contract.id, term_id=term.id, approver_id=maker_id)
    draft = service.add_term(site_id=site_id, contract_id=contract.id, file_id=uuid4(), valid_from=datetime(2026, 6, 1, tzinfo=UTC),
        valid_to=datetime(2026, 7, 1, tzinfo=UTC), maker_id=maker_id,
    )
    kh_id = uuid4()
    contexts = {
        "kh": ContractsAccessContext(
            kh_id, site_id, [make_grant(
                kh_id, site_id, Role.KH, scopes=frozenset({("contract", contract.id)}),
                explicit=frozenset({"05.respond_sign"}),
            )], NOW, org_id,
        ),
        "kh-no-explicit": ContractsAccessContext(
            uuid4(), site_id, [make_grant(uuid4(), site_id, Role.KH)], NOW, org_id,
        ),
        "vh": ContractsAccessContext(
            uuid4(), site_id, [make_grant(uuid4(), site_id, Role.VH)], NOW, org_id,
        ),
    }
    client = build_client(service, contexts)
    terms = bearer(client, "kh", "GET", f"/contracts/{contract.id}/terms")
    assert terms.status_code == 200, terms.text
    assert [row["id"] for row in terms.json()] == [str(term.id)]
    assert draft.id not in {row["id"] for row in terms.json()}
    assert bearer(client, "kh", "GET", "/obligations").status_code == 404
    assert bearer(client, "kh-no-explicit", "GET", f"/contracts/{contract.id}/terms").status_code == 404
    assert bearer(client, "vh", "POST", "/customers", json={"code": "X", "name": "Denied"}).status_code == 403


def test_obligation_routes_require_role_and_conditional_approval_and_site_scope():
    repo, service, org_id, site_id, maker_id, _, contract, term = setup_service()
    service.approve_term(site_id=site_id, contract_id=contract.id, term_id=term.id, approver_id=maker_id)
    hd_id, ql_approve_id, qt_id, qt_no_id, ql_id, kh_id = maker_id, uuid4(), uuid4(), uuid4(), uuid4(), uuid4()
    contexts = {
        "hd": ContractsAccessContext(hd_id, site_id, [make_grant(hd_id, site_id, Role.HD)], NOW, org_id),
        "ql-approve": ContractsAccessContext(ql_approve_id, site_id, [make_grant(ql_approve_id, site_id, Role.QL, explicit=frozenset({"05.approve_obligation"}))], NOW, org_id),
        "qt": ContractsAccessContext(qt_id, site_id, [make_grant(qt_id, site_id, Role.QT, explicit=frozenset({"05.approve_obligation"}))], NOW, org_id),
        "qt-no": ContractsAccessContext(qt_no_id, site_id, [make_grant(qt_no_id, site_id, Role.QT)], NOW, org_id),
        "ql": ContractsAccessContext(ql_id, site_id, [make_grant(ql_id, site_id, Role.QL)], NOW, org_id),
        "kh": ContractsAccessContext(kh_id, site_id, [make_grant(kh_id, site_id, Role.KH, explicit=frozenset({"05.respond_sign"}))], NOW, org_id),
    }
    client = build_client(service, contexts)
    body = {
        "term_id": str(term.id), "zone_version_id": str(next(iter(repo.zone_versions))),
        "service_id": str(uuid4()), "code": "AREA", "unit": "m2", "qty": "80",
        "cadence": {"freq": "daily", "times": ["08:00"], "duration_minutes": 30},
        "criteria": {"minimum": 1},
    }
    zero = bearer(client, "hd", "POST", "/obligations", json={**body, "qty": "0"})
    assert zero.status_code == 422
    created = bearer(client, "hd", "POST", "/obligations", json=body)
    assert created.status_code == 201, created.text
    obligation_id = created.json()["id"]
    assert bearer(client, "hd", "POST", f"/obligations/{obligation_id}/approve").status_code == 404
    assert bearer(client, "qt-no", "POST", f"/obligations/{obligation_id}/approve").status_code == 404
    assert bearer(client, "qt", "POST", f"/obligations/{obligation_id}/approve").status_code == 404
    assert bearer(client, "ql-approve", "POST", f"/obligations/{obligation_id}/approve").status_code == 200
    visible = bearer(client, "ql", "GET", "/obligations")
    assert visible.status_code == 200, visible.text
    assert bearer(client, "kh", "GET", "/obligations").status_code == 404


def test_schedule_preview_permissions_and_fail_closed_publish_dependency():
    repo, service, org_id, site_id, maker_id, _, contract, term = setup_service()
    service.approve_term(site_id=site_id, contract_id=contract.id, term_id=term.id, approver_id=maker_id)
    obligation = service.create_obligation(
        site_id=site_id, term_id=term.id, zone_version_id=next(iter(repo.zone_versions)), service_id=uuid4(),
        code="DAILY", unit="luot", qty=Decimal("1"),
        cadence=Cadence("daily", (time(8),), timedelta(minutes=30)), criteria={}, maker_id=maker_id,
    )
    service.approve_obligation(site_id=site_id, obligation_id=obligation.id, reviewer_id=uuid4())
    ql_id = uuid4()
    contexts = {
        "hd": ContractsAccessContext(maker_id, site_id, [make_grant(maker_id, site_id, Role.HD)], NOW, org_id),
        "ql": ContractsAccessContext(ql_id, site_id, [make_grant(ql_id, site_id, Role.QL)], NOW, org_id),
    }
    client = build_client(service, contexts)
    path = f"/contracts/{contract.id}/occurrences"
    body = {"first_day": "2026-01-02", "last_day": "2026-01-03"}
    preview = bearer(client, "ql", "POST", f"{path}/preview", json=body)
    assert preview.status_code == 200, preview.text
    assert preview.json()["created"] == 2
    assert bearer(client, "ql", "POST", path, json=body).status_code == 404
    missing_provider = bearer(client, "hd", "POST", path, json=body)
    assert missing_provider.status_code == 503
    service.slot_publisher = BrokenPublisher()
    publisher_error = bearer(client, "hd", "POST", path, json=body)
    assert publisher_error.status_code == 503
    assert "private provider detail" not in publisher_error.text
    assert repo.list_occurrences(site_id, contract.id) == []
    service.slot_publisher = Publisher()
    published = bearer(client, "hd", "POST", path, json=body)
    assert published.status_code == 200 and published.json()["created"] == 2
    oversized = bearer(client, "hd", "POST", f"{path}/preview", json={
        "first_day": "2026-01-01", "last_day": "2027-01-02",
    })
    assert oversized.status_code == 422


def test_settlement_router_checks_conditional_party_authority_and_masks_customer_basis():
    repo, service, org_id, site_id, maker_id, _, contract, term = setup_service()
    service.slot_publisher = Publisher()
    service.order_result_provider = Results()
    service.approve_term(site_id=site_id, contract_id=contract.id, term_id=term.id, approver_id=maker_id)
    obligation = service.create_obligation(
        site_id=site_id, term_id=term.id, zone_version_id=next(iter(repo.zone_versions)), service_id=uuid4(),
        code="AREA", unit="m2", qty=Decimal("10"),
        cadence=Cadence("daily", (time(8),), timedelta(minutes=30)), criteria={}, maker_id=maker_id,
    )
    service.approve_obligation(site_id=site_id, obligation_id=obligation.id, reviewer_id=uuid4())
    service.create_occurrences(
        site_id=site_id, contract_id=contract.id, first_day=date(2026, 1, 1), last_day=date(2026, 1, 1),
        now=datetime(2025, 12, 1, tzinfo=UTC),
    )
    occurrence = repo.list_occurrences(site_id, contract.id)[0]
    order_id, inspection_id = uuid4(), uuid4()
    service.order_result_provider = Results([
        OccurrenceOrderResult(occurrence.id, order_id, inspection_id, Decimal("10")),
    ])
    same_as_maker = ContractsAccessContext(
        maker_id, site_id, [make_grant(
            maker_id, site_id, Role.KH, scopes=frozenset({("contract", contract.id)}),
            explicit=frozenset({"05.respond_sign"}),
        )], NOW, org_id,
    )
    hd = ContractsAccessContext(maker_id, site_id, [make_grant(maker_id, site_id, Role.HD)], NOW, org_id)
    kh_no = ContractsAccessContext(
        uuid4(), site_id, [make_grant(uuid4(), site_id, Role.KH)], NOW, org_id,
    )
    kh_id = uuid4()
    kh = ContractsAccessContext(
        kh_id, site_id, [make_grant(
            kh_id, site_id, Role.KH, scopes=frozenset({("contract", contract.id)}),
            explicit=frozenset({"05.respond_sign"}),
        )], NOW, org_id,
    )
    submitter_id = uuid4()
    submitter = ContractsAccessContext(
        submitter_id, site_id, [make_grant(submitter_id, site_id, Role.HD)], NOW, org_id,
    )
    submitter_as_customer = ContractsAccessContext(
        submitter_id, site_id,
            [make_grant(submitter_id, site_id, Role.KH, scopes=frozenset({("contract", contract.id)}),
                        explicit=frozenset({"05.respond_sign"}))], NOW, org_id,
    )
    ql_no_id, ql_id = uuid4(), uuid4()
    ql_no = ContractsAccessContext(ql_no_id, site_id, [make_grant(ql_no_id, site_id, Role.QL)], NOW, org_id)
    ql = ContractsAccessContext(
        ql_id, site_id, [make_grant(ql_id, site_id, Role.QL, explicit=frozenset({"05.confirm_provider"}))], NOW, org_id,
    )
    ql_approve_id, qt_id = uuid4(), uuid4()
    ql_approve = ContractsAccessContext(
        ql_approve_id, site_id,
        [make_grant(ql_approve_id, site_id, Role.QL, explicit=frozenset({"05.approve_obligation"}))], NOW, org_id,
    )
    qt = ContractsAccessContext(
        qt_id, site_id, [make_grant(qt_id, site_id, Role.QT, explicit=frozenset({"05.approve_obligation"}))], NOW, org_id,
    )
    client = build_client(service, {"hd": hd, "same": same_as_maker, "submitter": submitter,
                                    "submitter-kh": submitter_as_customer, "kh-no": kh_no, "kh": kh,
                                    "ql-no": ql_no, "ql": ql, "ql-approve": ql_approve, "qt": qt})
    created = bearer(client, "hd", "POST", "/settlements", json={
        "contract_id": str(contract.id), "period_start": "2026-01-01", "period_end": "2026-01-02",
    })
    assert created.status_code == 201, created.text
    settlement_id = created.json()["id"]
    assert created.json()["lines"][0]["basis"]["order_ids"] == [str(order_id)]
    submitted = bearer(client, "submitter", "POST", f"/settlements/{settlement_id}/submit")
    assert submitted.status_code == 200 and submitted.json()["submitted_by_id"] == str(submitter_id)
    assert bearer(client, "same", "POST", f"/settlements/{settlement_id}/confirmations", json={
        "side": "customer", "decision": "confirm",
    }).status_code == 409
    assert bearer(client, "submitter-kh", "POST", f"/settlements/{settlement_id}/confirmations", json={
        "side": "customer", "decision": "confirm",
    }).status_code == 409
    assert bearer(client, "kh-no", "POST", f"/settlements/{settlement_id}/confirmations", json={
        "side": "customer", "decision": "confirm",
    }).status_code == 404
    assert bearer(client, "ql-no", "POST", f"/settlements/{settlement_id}/confirmations", json={
        "side": "provider", "decision": "confirm",
    }).status_code == 403
    missing_reason = bearer(client, "kh", "POST", f"/settlements/{settlement_id}/confirmations", json={
        "side": "customer", "decision": "return",
    })
    assert missing_reason.status_code == 422
    customer_read = bearer(client, "kh", "GET", f"/settlements/{settlement_id}")
    assert customer_read.status_code == 200, customer_read.text
    assert "obligation_id" not in customer_read.json()["lines"][0]["basis"]
    assert bearer(client, "kh", "POST", f"/settlements/{settlement_id}/confirmations", json={
        "side": "customer", "decision": "confirm",
    }).status_code == 200
    final = bearer(client, "ql", "POST", f"/settlements/{settlement_id}/confirmations", json={
        "side": "provider", "decision": "confirm",
    })
    assert final.status_code == 200 and final.json()["state"] == "confirmed"
    assert bearer(client, "qt", "POST", f"/settlements/{settlement_id}/reopen", json={"reason": "review"}).status_code == 403
    reopened = bearer(client, "ql-approve", "POST", f"/settlements/{settlement_id}/reopen", json={"reason": "review"})
    assert reopened.status_code == 200 and reopened.json()["revision"] == 2
    assert reopened.json()["previous_id"] == settlement_id
    assert bearer(client, "submitter", "POST", f"/settlements/{settlement_id}/reopen", json={
        "reason": "not authorized",
    }).status_code == 403


def test_customer_contract_scope_is_required_for_published_docs_settlement_and_confirmation():
    repo, service, org_id, site_id, maker_id, customer_a, contract_a, term_a = setup_service()
    service.approve_term(site_id=site_id, contract_id=contract_a.id, term_id=term_a.id, approver_id=maker_id)
    customer_b = service.create_customer(org_id=org_id, code="BETA", name="Beta")
    contract_b = service.create_contract(org_id=org_id, customer_id=customer_b.id, code="C-02", start=date(2026, 1, 1), end=date(2026, 12, 31),
        site_ids=frozenset({site_id}),
    )
    term_b = service.add_term(site_id=site_id, contract_id=contract_b.id, file_id=uuid4(), valid_from=datetime(2026, 1, 1, tzinfo=UTC),
        valid_to=datetime(2027, 1, 1, tzinfo=UTC), maker_id=uuid4(),
    )
    service.approve_term(site_id=site_id, contract_id=contract_b.id, term_id=term_b.id, approver_id=maker_id)

    def published_settlement(contract_id):
        row = Settlement(
            uuid4(), site_id, contract_id, date(2026, 1, 1), date(2026, 1, 1), 1,
            SettlementState.SUBMITTED, maker_id, submitted_by_id=uuid4(),
            reopened_by_id=uuid4(), reopen_reason="internal reason", last_edited_by_id=uuid4(),
        )
        repo.put_settlement(site_id, row)
        repo.put_settlement_lines(site_id, row.id, [])
        return row

    settlement_a = published_settlement(contract_a.id)
    settlement_b = published_settlement(contract_b.id)
    sitewide_id, scoped_id, staff_id = uuid4(), uuid4(), uuid4()
    response_permission = frozenset({"05.respond_sign"})
    contexts = {
        "customer-sitewide": ContractsAccessContext(
            sitewide_id, site_id,
            [make_grant(sitewide_id, site_id, Role.KH, explicit=response_permission)], NOW, org_id,
        ),
        "customer-a": ContractsAccessContext(
            scoped_id, site_id,
            [make_grant(scoped_id, site_id, Role.KH, scopes=frozenset({("contract", contract_a.id)}),
                        explicit=response_permission)], NOW, org_id,
        ),
        "staff": ContractsAccessContext(
            staff_id, site_id, [make_grant(staff_id, site_id, Role.HD)], NOW, org_id,
        ),
    }
    client = build_client(service, contexts)

    assert bearer(client, "customer-sitewide", "GET", f"/contracts/{contract_a.id}").status_code == 404
    assert bearer(client, "customer-sitewide", "GET", f"/settlements/{settlement_a.id}").status_code == 404
    assert bearer(client, "customer-sitewide", "POST", f"/settlements/{settlement_a.id}/confirmations", json={
        "side": "customer", "decision": "confirm",
    }).status_code == 404

    visible_contract = bearer(client, "customer-a", "GET", f"/contracts/{contract_a.id}")
    assert visible_contract.status_code == 200, visible_contract.text
    visible_settlement = bearer(client, "customer-a", "GET", f"/settlements/{settlement_a.id}")
    assert visible_settlement.status_code == 200, visible_settlement.text
    assert visible_settlement.json()["maker_id"] is None
    assert visible_settlement.json()["submitted_by_id"] is None
    assert visible_settlement.json()["reopened_by_id"] is None
    assert visible_settlement.json()["reopen_reason"] is None
    assert visible_settlement.json()["last_edited_by_id"] is None
    assert bearer(client, "customer-a", "GET", f"/settlements/{settlement_b.id}").status_code == 404
    confirmed = bearer(client, "customer-a", "POST", f"/settlements/{settlement_a.id}/confirmations", json={
        "side": "customer", "decision": "confirm",
    })
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["confirmations"][0]["actor_id"] is None

    staff_read = bearer(client, "staff", "GET", f"/settlements/{settlement_b.id}")
    assert staff_read.status_code == 200, staff_read.text
    assert staff_read.json()["maker_id"] == str(maker_id)


def test_confirmation_route_hides_contracts_from_other_site_or_org():
    repo, service, org_id, site_id, maker_id, customer, contract, _ = setup_service()
    site_b = uuid4()
    contract_b = service.create_contract(org_id=org_id, customer_id=customer.id, code="OTHER-SITE", start=date(2026, 1, 1), end=date(2026, 12, 31),
        site_ids=frozenset({site_b}),
    )
    external_org_id = uuid4()
    external_site_id = uuid4()
    external_customer = service.create_customer(org_id=external_org_id, code="EXTERNAL", name="External")
    external_contract = service.create_contract(org_id=external_org_id, customer_id=external_customer.id, code="OTHER-ORG", start=date(2026, 1, 1), end=date(2026, 12, 31),
        site_ids=frozenset({external_site_id}),
    )
    external_site_settlement = Settlement(
        uuid4(), site_b, contract_b.id, date(2026, 1, 1), date(2026, 1, 1), 1,
        SettlementState.SUBMITTED, maker_id, submitted_by_id=uuid4(),
    )
    external_org_settlement = Settlement(
        uuid4(), external_site_id, external_contract.id, date(2026, 1, 1), date(2026, 1, 1), 1,
        SettlementState.SUBMITTED, maker_id, submitted_by_id=uuid4(),
    )
    repo.put_settlement(site_b, external_site_settlement)
    repo.put_settlement(external_site_id, external_org_settlement)
    reviewer_id = uuid4()
    reviewer = ContractsAccessContext(
        reviewer_id, site_id,
        [make_grant(reviewer_id, site_id, Role.QL, explicit=frozenset({"05.confirm_provider"}))], NOW, org_id,
    )
    other_org_reviewer = ContractsAccessContext(
        reviewer_id, external_site_id,
        [make_grant(reviewer_id, external_site_id, Role.QL, explicit=frozenset({"05.confirm_provider"}))], NOW, org_id,
    )
    client = build_client(service, {"reviewer": reviewer, "other-org-reviewer": other_org_reviewer})
    for row, token in ((external_site_settlement, "reviewer"), (external_org_settlement, "other-org-reviewer")):
        response = bearer(client, token, "POST", f"/settlements/{row.id}/confirmations", json={
            "side": "provider", "decision": "confirm",
        })
        assert response.status_code == 404



def test_foreign_site_zone_version_is_indistinguishable_from_an_unknown_one():
    repo, service, org_id, site_id, maker_id, _, contract, term = setup_service()
    service.approve_term(site_id=site_id, contract_id=contract.id, term_id=term.id, approver_id=uuid4())
    other_site = uuid4()
    foreign = ZoneVersionRef(uuid4(), other_site, datetime(2026, 1, 1, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC))
    repo.put_zone_version(other_site, foreign)
    contexts = {"hd": ContractsAccessContext(maker_id, site_id, [make_grant(maker_id, site_id, Role.HD)], NOW, org_id)}
    client = build_client(service, contexts)

    def post(zone_version_id):
        return bearer(client, "hd", "POST", "/obligations", json={
            "term_id": str(term.id), "zone_version_id": str(zone_version_id), "service_id": str(uuid4()), "code": "X",
            "unit": "m2", "qty": "1", "cadence": {"freq": "daily", "times": ["08:00"], "duration_minutes": 30},
            "criteria": {}})

    foreign_res, unknown_res = post(foreign.id), post(uuid4())
    assert foreign_res.status_code == unknown_res.status_code == 404
    assert foreign_res.json() == unknown_res.json()
    assert str(foreign.id) not in foreign_res.text

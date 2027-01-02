from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.modules.cleaning.domain import Cadence
from app.modules.contracts.domain import ContractsNotFoundError, ContractsRuleError, ZoneVersionRef, expiring_contracts
from app.modules.contracts.repository import InMemoryContractsRepository
from app.modules.contracts.schemas import ObligationCreate
from app.modules.contracts.service import ContractsService


UTC = timezone.utc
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


def test_customer_code_is_unique_per_org_but_independent_across_orgs():
    _, service, org_id, *_ = setup_service()
    with pytest.raises(ContractsRuleError, match="mã khách hàng"):
        service.create_customer(org_id=org_id, code="ACME", name="Duplicate")
    assert service.create_customer(org_id=uuid4(), code="ACME", name="Different org").code == "ACME"


def test_contract_end_must_not_precede_start():
    _, service, org_id, _, _, customer, *_ = setup_service()
    with pytest.raises(ContractsRuleError, match="kết thúc"):
        service.create_contract(org_id=org_id, customer_id=customer.id, code="BAD", start=date(2026, 3, 2), end=date(2026, 3, 1),
            site_ids=frozenset({uuid4()}),
        )


def test_terms_are_half_open_and_approved_terms_cannot_overlap():
    _, service, _, site_id, user_id, _, contract, first = setup_service()
    approved = service.approve_term(site_id=site_id, contract_id=contract.id, term_id=first.id, approver_id=user_id)
    assert service.term_at(site_id, contract.id, datetime(2026, 1, 1, tzinfo=UTC)) == approved
    assert service.term_at(site_id, contract.id, datetime(2027, 1, 1, tzinfo=UTC)) is None

    second = service.add_term(site_id=site_id, contract_id=contract.id, file_id=uuid4(), valid_from=datetime(2026, 6, 1, tzinfo=UTC),
        valid_to=datetime(2026, 8, 1, tzinfo=UTC), maker_id=user_id,
    )
    with pytest.raises(ContractsRuleError, match="không được giao nhau"):
        service.approve_term(site_id=site_id, contract_id=contract.id, term_id=second.id, approver_id=uuid4())


def test_adjacent_approved_terms_do_not_overlap_and_old_revision_is_unchanged():
    _, service, _, site_id, user_id, _, contract, _ = setup_service()
    first = service.add_term(site_id=site_id, contract_id=contract.id, file_id=uuid4(), valid_from=datetime(2026, 1, 1, tzinfo=UTC),
        valid_to=datetime(2026, 7, 1, tzinfo=UTC), maker_id=user_id,
    )
    reviewer_id = uuid4()
    service.approve_term(site_id=site_id, contract_id=contract.id, term_id=first.id, approver_id=reviewer_id)
    second = service.add_term(site_id=site_id, contract_id=contract.id, file_id=uuid4(), valid_from=datetime(2026, 7, 1, tzinfo=UTC),
        valid_to=datetime(2027, 1, 1, tzinfo=UTC), maker_id=user_id,
    )
    service.approve_term(site_id=site_id, contract_id=contract.id, term_id=second.id, approver_id=reviewer_id)
    assert service.term_at(site_id, contract.id, datetime(2026, 6, 30, 23, 59, tzinfo=UTC)).id == first.id
    assert service.term_at(site_id, contract.id, datetime(2026, 7, 1, tzinfo=UTC)).id == second.id
    assert service.list_terms(site_id, contract.id)[0].valid_to == datetime(2027, 1, 1, tzinfo=UTC)


def test_expiration_warning_is_pure_and_uses_configured_day_window():
    _, service, org_id, site_id, _, _, contract, _ = setup_service()
    near_end = service.create_contract(org_id=org_id, customer_id=contract.customer_id, code="C-02", start=date(2026, 1, 1), end=date(2026, 1, 8),
        site_ids=contract.site_ids,
    )
    result = expiring_contracts([contract, near_end], today=date(2026, 1, 1), warning_days=7)
    assert [row.id for row in result] == [near_end.id]
    assert service.get_contract(site_id, near_end.id).end == date(2026, 1, 8)


def test_obligation_requires_approved_term_matching_zone_site_and_validity():
    repo, service, _, site_id, user_id, _, contract, term = setup_service()
    zone_version_id = next(iter(repo.zone_versions))
    with pytest.raises(ContractsRuleError, match="phụ lục đã duyệt"):
        service.create_obligation(
            site_id=site_id, term_id=term.id, zone_version_id=zone_version_id, service_id=uuid4(),
            code="FLOOR", unit="m2", qty=Decimal("10"),
            cadence=Cadence("daily", (datetime(2026, 1, 1, 8, tzinfo=UTC).time(),), timedelta(minutes=30)),
            criteria={"clean": True}, maker_id=user_id,
        )
    service.approve_term(site_id=site_id, contract_id=contract.id, term_id=term.id, approver_id=user_id)
    with pytest.raises(ContractsNotFoundError, match="phụ lục"):
        service.create_obligation(
            site_id=uuid4(), term_id=term.id, zone_version_id=zone_version_id, service_id=uuid4(),
            code="FLOOR", unit="m2", qty=Decimal("10"),
            cadence=Cadence("daily", (datetime(2026, 1, 1, 8, tzinfo=UTC).time(),), timedelta(minutes=30)),
            criteria={"clean": True}, maker_id=user_id,
        )
    other_zone = ZoneVersionRef(uuid4(), site_id, datetime(2027, 1, 1, tzinfo=UTC), None)
    repo.put_zone_version(site_id, other_zone)
    with pytest.raises(ContractsRuleError, match="không giao thời gian"):
        service.create_obligation(
            site_id=site_id, term_id=term.id, zone_version_id=other_zone.id, service_id=uuid4(),
            code="FLOOR", unit="m2", qty=Decimal("10"),
            cadence=Cadence("daily", (datetime(2026, 1, 1, 8, tzinfo=UTC).time(),), timedelta(minutes=30)),
            criteria={"clean": True}, maker_id=user_id,
        )


def test_shared_term_zone_version_lookup_is_scoped_to_each_obligation_site():
    repo, _original_service, org_id, site_a, user_id, customer, _old_contract, _old_term = setup_service()
    site_b = uuid4()
    service = ContractsService(repo, site_timezone=lambda _site: "UTC", zone_version_provider=SiteZoneProvider(repo))
    contract = service.create_contract(
        org_id=org_id, customer_id=customer.id, code="C-MULTI", start=date(2026, 1, 1), end=date(2026, 12, 31),
        site_ids=frozenset({site_a, site_b}),
    )
    term = service.add_term(
        site_id=site_a, contract_id=contract.id, file_id=uuid4(), valid_from=datetime(2026, 1, 1, tzinfo=UTC),
        valid_to=datetime(2027, 1, 1, tzinfo=UTC), maker_id=user_id,
    )
    service.approve_term(site_id=site_a, contract_id=contract.id, term_id=term.id, approver_id=uuid4())
    zone_version_a = next(version for version in repo.zone_versions.values() if version.site_id == site_a)
    cadence = Cadence("daily", (datetime(2026, 1, 1, 8, tzinfo=UTC).time(),), timedelta(minutes=30))

    same_site = service.create_obligation(
        site_id=site_a, term_id=term.id, zone_version_id=zone_version_a.id, service_id=uuid4(), code="A",
        unit="m2", qty=Decimal("10"), cadence=cadence, criteria={}, maker_id=user_id,
    )
    assert same_site.site_id == site_a

    with pytest.raises(ContractsNotFoundError, match="phiên bản vùng tại cơ sở"):
        service.create_obligation(
            site_id=site_b, term_id=term.id, zone_version_id=zone_version_a.id, service_id=uuid4(), code="B",
            unit="m2", qty=Decimal("10"), cadence=cadence, criteria={}, maker_id=user_id,
        )

    zone_version_b = ZoneVersionRef(uuid4(), site_b, datetime(2026, 1, 1, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC))
    repo.put_zone_version(site_b, zone_version_b)
    with pytest.raises(ContractsNotFoundError, match="phiên bản vùng tại cơ sở"):
        service.create_obligation(
            site_id=site_a, term_id=term.id, zone_version_id=zone_version_b.id, service_id=uuid4(), code="A2",
            unit="m2", qty=Decimal("10"), cadence=cadence, criteria={}, maker_id=user_id,
        )


def test_obligation_quantity_must_be_positive_in_domain_and_api():
    repo, service, _, site_id, user_id, _, contract, term = setup_service()
    service.approve_term(site_id=site_id, contract_id=contract.id, term_id=term.id, approver_id=user_id)
    zone_version_id = next(iter(repo.zone_versions))
    cadence = Cadence("daily", (datetime(2026, 1, 1, 8, tzinfo=UTC).time(),), timedelta(minutes=30))
    with pytest.raises(ContractsRuleError, match="định mức"):
        service.create_obligation(
            site_id=site_id, term_id=term.id, zone_version_id=zone_version_id, service_id=uuid4(),
            code="FLOOR", unit="m2", qty=Decimal("0"), cadence=cadence,
            criteria={}, maker_id=user_id,
        )
    with pytest.raises(ValidationError):
        ObligationCreate(
            term_id=term.id, zone_version_id=zone_version_id, service_id=uuid4(), code="FLOOR", unit="m2",
            qty=Decimal("0"), cadence={"freq": "daily", "times": ["08:00"], "duration_minutes": 30},
        )


def test_obligation_maker_cannot_approve_and_units_remain_separate():
    repo, service, _, site_id, user_id, _, contract, term = setup_service()
    service.approve_term(site_id=site_id, contract_id=contract.id, term_id=term.id, approver_id=user_id)
    zone_version_id = next(iter(repo.zone_versions))
    cadence = Cadence("daily", (datetime(2026, 1, 1, 8, tzinfo=UTC).time(),), timedelta(minutes=30))
    first = service.create_obligation(
        site_id=site_id, term_id=term.id, zone_version_id=zone_version_id, service_id=uuid4(), code="AREA",
        unit="m2", qty=Decimal("80"), cadence=cadence, criteria={}, maker_id=user_id,
    )
    with pytest.raises(ContractsRuleError, match="người lập"):
        service.approve_obligation(site_id=site_id, obligation_id=first.id, reviewer_id=user_id)
    approved = service.approve_obligation(site_id=site_id, obligation_id=first.id, reviewer_id=uuid4())
    second = service.create_obligation(
        site_id=site_id, term_id=term.id, zone_version_id=zone_version_id, service_id=uuid4(), code="RUNS",
        unit="luot", qty=Decimal("2"), cadence=cadence, criteria={}, maker_id=user_id,
    )
    assert approved.unit == "m2" and second.unit == "luot"


def test_term_maker_cannot_approve_own_appendix():
    _, service, _, site_id, user_id, _, contract, term = setup_service()
    with pytest.raises(ContractsRuleError, match="người lập phụ lục"):
        service.approve_term(site_id=site_id, contract_id=contract.id, term_id=term.id, approver_id=term.maker_id)
    approved = service.approve_term(site_id=site_id, contract_id=contract.id, term_id=term.id, approver_id=user_id)
    assert approved.approved_by_id == user_id


@pytest.mark.parametrize("qty", [Decimal("NaN"), Decimal("sNaN"), Decimal("Infinity"), Decimal("-Infinity")])
def test_obligation_rejects_non_finite_quantity_as_contract_rule_error(qty):
    repo, service, _, site_id, user_id, _, contract, term = setup_service()
    service.approve_term(site_id=site_id, contract_id=contract.id, term_id=term.id, approver_id=user_id)
    with pytest.raises(ContractsRuleError, match="hữu hạn"):
        service.create_obligation(
            site_id=site_id, term_id=term.id, zone_version_id=next(iter(repo.zone_versions)),
            service_id=uuid4(), code="BAD", unit="m2", qty=qty,
            cadence=Cadence("daily", (datetime(2026, 1, 1, 8, tzinfo=UTC).time(),), timedelta(minutes=30)),
            criteria={}, maker_id=user_id,
        )


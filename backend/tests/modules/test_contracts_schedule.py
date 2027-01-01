from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from threading import Barrier, Thread
from uuid import uuid4

import pytest

from app.modules.cleaning.domain import Cadence
from app.modules.contracts.domain import ContractsDependencyUnavailable, ContractsRuleError, Occurrence, OccurrenceState
from app.modules.contracts.repository import InMemoryContractsRepository
from app.modules.contracts.service import ContractsService
from app.modules.contracts.domain import ZoneVersionRef


UTC = timezone.utc
pytestmark = pytest.mark.usefixtures("contracts_repository_backend")


class SiteZoneProvider:
    def __init__(self, repository, site_id):
        self.repository, self.site_id = repository, site_id

    def get_zone_version(self, zone_version_id):
        return self.repository.get_zone_version(self.site_id, zone_version_id)


def setup_service():
    repo = InMemoryContractsRepository()
    org_id, site_id, user_id = uuid4(), uuid4(), uuid4()
    service = ContractsService(repo, site_timezone=lambda _site: "UTC", zone_version_provider=SiteZoneProvider(repo, site_id))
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


class RecordingPublisher:
    def __init__(self):
        self.published = []

    def publish(self, *, site_id, occurrences):
        self.published.append((site_id, tuple(occurrences)))


class BrokenPublisher:
    def publish(self, *, site_id, occurrences):
        raise RuntimeError("private provider detail")


def approved_obligation(service, repo, site_id, user_id, contract, term, *, code="FLOOR", at=time(8, 0), unit="m2"):
    service.approve_term(site_id=site_id, contract_id=contract.id, term_id=term.id, approver_id=user_id)
    zone_version_id = next(iter(repo.zone_versions))
    row = service.create_obligation(
        site_id=site_id, term_id=term.id, zone_version_id=zone_version_id, service_id=uuid4(),
        code=code, unit=unit, qty=Decimal("20"),
        cadence=Cadence("daily", (at,), timedelta(minutes=30)), criteria={}, maker_id=user_id,
    )
    return service.approve_obligation(site_id=site_id, obligation_id=row.id, reviewer_id=uuid4())


def test_schedule_preview_does_not_generate_unapproved_obligations():
    repo, service, _, site_id, user_id, _, contract, term = setup_service()
    service.approve_term(site_id=site_id, contract_id=contract.id, term_id=term.id, approver_id=user_id)
    row = service.create_obligation(
        site_id=site_id, term_id=term.id, zone_version_id=next(iter(repo.zone_versions)), service_id=uuid4(),
        code="DRAFT", unit="luot", qty=Decimal("1"),
        cadence=Cadence("daily", (time(8),), timedelta(minutes=30)), criteria={}, maker_id=user_id,
    )
    preview = service.preview_occurrences(
        site_id=site_id, contract_id=contract.id, first_day=date(2026, 1, 1),
        last_day=date(2026, 1, 2), now=datetime(2025, 12, 1, tzinfo=UTC),
    )
    assert row.state == "draft"
    assert preview.created == preview.existing == preview.needs_change == 0


def test_occurrence_creation_is_idempotent_and_publishes_only_new_slots():
    repo, service, _, site_id, user_id, _, contract, term = setup_service()
    publisher = RecordingPublisher()
    service.slot_publisher = publisher
    approved_obligation(service, repo, site_id, user_id, contract, term)
    args = dict(
        site_id=site_id, contract_id=contract.id, first_day=date(2026, 1, 1), last_day=date(2026, 1, 2),
        now=datetime(2025, 12, 1, tzinfo=UTC),
    )
    preview = service.preview_occurrences(**args)
    assert (preview.created, preview.existing, preview.needs_change, preview.conflicts) == (2, 0, 0, ())
    created = service.create_occurrences(**args)
    repeated = service.create_occurrences(**args)
    assert created.created == 2
    assert repeated.created == 0 and repeated.existing == 2
    assert len(publisher.published) == 1
    assert len(repo.list_occurrences(site_id, contract.id)) == 2


def test_schedule_creation_fails_closed_without_slot_publisher():
    repo, service, _, site_id, user_id, _, contract, term = setup_service()
    approved_obligation(service, repo, site_id, user_id, contract, term)
    with pytest.raises(ContractsDependencyUnavailable, match="slot publisher"):
        service.create_occurrences(
            site_id=site_id, contract_id=contract.id, first_day=date(2026, 1, 1),
            last_day=date(2026, 1, 1), now=datetime(2025, 12, 1, tzinfo=UTC),
        )


def test_schedule_publisher_errors_are_dependency_failures_and_roll_back_new_rows():
    repo, service, _, site_id, user_id, _, contract, term = setup_service()
    approved_obligation(service, repo, site_id, user_id, contract, term)
    service.slot_publisher = BrokenPublisher()
    with pytest.raises(ContractsDependencyUnavailable, match="slot publisher failed"):
        service.create_occurrences(
            site_id=site_id, contract_id=contract.id, first_day=date(2026, 1, 1),
            last_day=date(2026, 1, 2), now=datetime(2025, 12, 1, tzinfo=UTC),
        )
    assert repo.list_occurrences(site_id, contract.id) == []


def test_occurrence_repository_enforces_unique_obligation_slot_under_concurrency():
    repo, service, _, site_id, user_id, _, contract, term = setup_service()
    obligation = approved_obligation(service, repo, site_id, user_id, contract, term)
    slot_at = datetime(2026, 1, 1, 8, tzinfo=UTC)
    candidates = [
        Occurrence(uuid4(), site_id, obligation.id, slot_at, slot_at + timedelta(minutes=30), Decimal("20"),
                   OccurrenceState.PLANNED)
        for _ in range(2)
    ]
    barrier = Barrier(3)
    results = []

    def insert(row):
        barrier.wait()
        results.append(repo.put_occurrence(site_id, row))

    threads = [Thread(target=insert, args=(row,)) for row in candidates]
    for thread in threads:
        thread.start()
    barrier.wait()
    for thread in threads:
        thread.join(timeout=3)
        assert not thread.is_alive()
    assert results.count(True) == 1 and results.count(False) == 1
    assert len(repo.list_occurrences(site_id, contract.id)) == 1


def test_schedule_preview_rejects_more_than_366_days():
    _, service, _, site_id, _, _, contract, _ = setup_service()
    with pytest.raises(ContractsRuleError, match="366 ngày"):
        service.preview_occurrences(
            site_id=site_id, contract_id=contract.id, first_day=date(2026, 1, 1),
            last_day=date(2027, 1, 2), now=datetime(2025, 12, 1, tzinfo=UTC),
        )


def test_schedule_conflicts_are_reported_before_create_and_block_publishing():
    repo, service, _, site_id, user_id, _, contract, term = setup_service()
    publisher = RecordingPublisher()
    service.slot_publisher = publisher
    approved_obligation(service, repo, site_id, user_id, contract, term, code="FLOOR-A")
    # The second obligation uses the same physical zone and time, so preview surfaces overlap.
    second = service.create_obligation(
        site_id=site_id, term_id=term.id, zone_version_id=next(iter(repo.zone_versions)), service_id=uuid4(),
        code="FLOOR-B", unit="m2", qty=Decimal("10"),
        cadence=Cadence("daily", (time(8),), timedelta(minutes=30)), criteria={}, maker_id=user_id,
    )
    service.approve_obligation(site_id=site_id, obligation_id=second.id, reviewer_id=uuid4())
    args = dict(
        site_id=site_id, contract_id=contract.id, first_day=date(2026, 1, 1), last_day=date(2026, 1, 1),
        now=datetime(2025, 12, 1, tzinfo=UTC),
    )
    preview = service.preview_occurrences(**args)
    assert preview.created == 2 and preview.conflicts
    with pytest.raises(ContractsRuleError, match="xung đột"):
        service.create_occurrences(**args)
    assert publisher.published == []


def test_new_schedule_conflicts_with_existing_occurrence_in_same_zone():
    repo, service, _, site_id, user_id, _, contract, term = setup_service()
    publisher = RecordingPublisher()
    service.slot_publisher = publisher
    approved_obligation(service, repo, site_id, user_id, contract, term, code="FLOOR-A")
    args = dict(
        site_id=site_id, contract_id=contract.id, first_day=date(2026, 1, 1), last_day=date(2026, 1, 1),
        now=datetime(2025, 12, 1, tzinfo=UTC),
    )
    service.create_occurrences(**args)
    second = service.create_obligation(
        site_id=site_id, term_id=term.id, zone_version_id=next(iter(repo.zone_versions)), service_id=uuid4(),
        code="FLOOR-B", unit="m2", qty=Decimal("10"),
        cadence=Cadence("daily", (time(8),), timedelta(minutes=30)), criteria={}, maker_id=user_id,
    )
    service.approve_obligation(site_id=site_id, obligation_id=second.id, reviewer_id=uuid4())
    preview = service.preview_occurrences(**args)
    assert preview.created == 1 and preview.conflicts


def test_schedule_expands_in_site_timezone_and_skips_nonexistent_dst_time():
    repo, service, _, site_id, user_id, _, contract, term = setup_service()
    service.site_timezone = lambda _site: "America/New_York"
    approved_obligation(service, repo, site_id, user_id, contract, term, at=time(2, 30))
    preview = service.preview_occurrences(
        site_id=site_id, contract_id=contract.id, first_day=date(2026, 3, 8), last_day=date(2026, 3, 8),
        now=datetime(2026, 3, 1, tzinfo=UTC),
    )
    assert preview.created == 0


def test_preview_requires_timezone_and_valid_period():
    repo, service, _, site_id, _, _, contract, _ = setup_service()
    service.site_timezone = None
    with pytest.raises(ContractsDependencyUnavailable, match="timezone"):
        service.preview_occurrences(
            site_id=site_id, contract_id=contract.id, first_day=date(2026, 1, 1),
            last_day=date(2026, 1, 2), now=datetime(2025, 12, 1, tzinfo=UTC),
        )


def test_new_approved_appendix_reports_future_schedule_adjustment_and_keeps_old_occurrence():
    repo, service, _, site_id, user_id, _, contract, _ = setup_service()
    service.slot_publisher = RecordingPublisher()
    first_term = service.add_term(site_id=site_id, contract_id=contract.id, file_id=uuid4(), valid_from=datetime(2026, 1, 1, tzinfo=UTC),
        valid_to=datetime(2026, 7, 1, tzinfo=UTC), maker_id=uuid4(),
    )
    service.approve_term(site_id=site_id, contract_id=contract.id, term_id=first_term.id, approver_id=user_id)
    zone_version_id = next(iter(repo.zone_versions))
    service_id = uuid4()
    prior = service.create_obligation(
        site_id=site_id, term_id=first_term.id, zone_version_id=zone_version_id, service_id=service_id,
        code="SERIES", unit="m2", qty=Decimal("20"),
        cadence=Cadence("daily", (time(8),), timedelta(minutes=30)), criteria={}, maker_id=user_id,
    )
    service.approve_obligation(site_id=site_id, obligation_id=prior.id, reviewer_id=uuid4())
    service.create_occurrences(
        site_id=site_id, contract_id=contract.id, first_day=date(2026, 6, 30), last_day=date(2026, 6, 30),
        now=datetime(2026, 6, 1, tzinfo=UTC),
    )
    old_occurrence = repo.list_occurrences(site_id, contract.id)[0]
    next_term = service.add_term(site_id=site_id, contract_id=contract.id, file_id=uuid4(), valid_from=datetime(2026, 7, 1, tzinfo=UTC),
        valid_to=datetime(2027, 1, 1, tzinfo=UTC), maker_id=uuid4(),
    )
    service.approve_term(site_id=site_id, contract_id=contract.id, term_id=next_term.id, approver_id=user_id)
    replacement = service.create_obligation(
        site_id=site_id, term_id=next_term.id, zone_version_id=zone_version_id, service_id=service_id,
        code="SERIES", unit="m2", qty=Decimal("25"),
        cadence=Cadence("daily", (time(9),), timedelta(minutes=30)), criteria={}, maker_id=user_id,
    )
    service.approve_obligation(site_id=site_id, obligation_id=replacement.id, reviewer_id=uuid4())
    args = dict(
        site_id=site_id, contract_id=contract.id, first_day=date(2026, 6, 30), last_day=date(2026, 7, 1),
        now=datetime(2026, 6, 1, tzinfo=UTC),
    )
    preview = service.preview_occurrences(**args)
    assert preview.created == 1 and preview.needs_change == 1
    assert preview.obsolete_occurrence_ids == (old_occurrence.id,)
    service.create_occurrences(**args)
    rows = repo.list_occurrences(site_id, contract.id)
    assert len(rows) == 2
    assert repo.get_occurrence(site_id, old_occurrence.id).state.value == "adjustment_required"


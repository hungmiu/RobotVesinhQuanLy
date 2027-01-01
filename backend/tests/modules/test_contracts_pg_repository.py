from dataclasses import replace
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from threading import Barrier, BrokenBarrierError, Thread
from uuid import uuid4

import pytest

from app.modules.cleaning.domain import Cadence
from app.modules.contracts.domain import (
    Confirmation, ContractsRuleError, Occurrence, OccurrenceState, SettlementState, ZoneVersionRef,
)
from app.modules.contracts.service import ContractsService


UTC = timezone.utc


class NoopPublisher:
    def publish(self, *, site_id, occurrences):
        return None


class EmptyResults:
    def results_for_occurrences(self, *, site_id, occurrence_ids):
        return ()


class SiteZoneProvider:
    def __init__(self, repository, site_id):
        self.repository, self.site_id = repository, site_id

    def get_zone_version(self, zone_version_id):
        return self.repository.get_zone_version(self.site_id, zone_version_id)


def build_contracts(contracts_repository_backend):
    _, repo = contracts_repository_backend
    org_id, site_id, maker_id = uuid4(), uuid4(), uuid4()
    service = ContractsService(
        repo, site_timezone=lambda _site: "UTC", zone_version_provider=SiteZoneProvider(repo, site_id),
        slot_publisher=NoopPublisher(), order_result_provider=EmptyResults(),
    )
    customer = service.create_customer(org_id=org_id, code="PG-ACME", name="PG ACME")
    contract = service.create_contract(
        org_id=org_id, customer_id=customer.id, code="PG-C-01", start=date(2026, 1, 1),
        end=date(2026, 12, 31), site_ids=frozenset({site_id}),
    )
    zone = ZoneVersionRef(
        uuid4(), site_id, datetime(2026, 1, 1, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC),
    )
    repo.put_zone_version(site_id, zone)
    term = service.add_term(
        site_id=site_id, contract_id=contract.id, file_id=uuid4(),
        valid_from=datetime(2026, 1, 1, tzinfo=UTC), valid_to=datetime(2027, 1, 1, tzinfo=UTC), maker_id=maker_id,
    )
    service.approve_term(site_id=site_id, contract_id=contract.id, term_id=term.id, approver_id=uuid4())
    obligation = service.create_obligation(
        site_id=site_id, term_id=term.id, zone_version_id=zone.id, service_id=uuid4(),
        code="FLOOR", unit="m2", qty=Decimal("12.5000"),
        cadence=Cadence("daily", (time(8),), timedelta(minutes=30)), criteria={"evidence": True}, maker_id=maker_id,
    )
    return service, repo, org_id, site_id, maker_id, customer, contract, term, zone, obligation


def threaded(*operations):
    barrier = Barrier(len(operations) + 1)
    outcomes = []

    def run(operation):
        barrier.wait()
        try:
            outcomes.append(operation())
        except ContractsRuleError as exc:
            outcomes.append(exc)

    workers = [Thread(target=run, args=(operation,)) for operation in operations]
    for worker in workers:
        worker.start()
    barrier.wait()
    for worker in workers:
        worker.join(timeout=6)
        assert not worker.is_alive(), "contract concurrency operation did not finish"
    return outcomes


@pytest.mark.parametrize("method", [
    "get_customer", "get_customer_by_code", "list_customers", "get_contract", "get_contract_by_code",
    "list_contracts", "get_term", "get_term_for_update", "list_terms", "get_zone_version",
    "get_obligation", "get_obligation_for_update", "list_obligations", "get_occurrence", "list_occurrences",
    "get_settlement", "get_settlement_for_update", "list_settlements", "get_settlement_lines",
    "get_confirmation", "list_confirmations",
])
def test_site_and_org_scope_hides_foreign_rows_for_each_read_method(contracts_repository_backend, method):
    service, repo, org_a, site_a, maker_id, customer_a, contract_a, term_a, zone_a, obligation_a = build_contracts(
        contracts_repository_backend,
    )
    org_b, site_b = uuid4(), uuid4()
    customer_b = service.create_customer(org_id=org_b, code="PG-OTHER", name="Other")
    contract_b = service.create_contract(
        org_id=org_b, customer_id=customer_b.id, code="PG-C-02", start=date(2026, 1, 1),
        end=date(2026, 12, 31), site_ids=frozenset({site_b}),
    )
    occurrence_a = Occurrence(
        uuid4(), site_a, obligation_a.id, datetime(2026, 1, 4, 8, tzinfo=UTC),
        datetime(2026, 1, 4, 8, 30, tzinfo=UTC), Decimal("12.5000"), OccurrenceState.PLANNED,
    )
    assert repo.put_occurrence(site_a, occurrence_a)
    settlement_a = service.create_settlement(
        site_id=site_a, contract_id=contract_a.id, period_start=date(2026, 1, 4),
        period_end=date(2026, 1, 4), maker_id=maker_id,
    )
    submitted = service.submit_settlement(
        site_id=site_a, settlement_id=settlement_a.settlement.id, submitted_by_id=uuid4(),
    )
    service.confirm_settlement(
        site_id=site_a, settlement_id=submitted.settlement.id, side="customer", actor_id=uuid4(),
        decision="confirm", now=datetime(2026, 1, 5, tzinfo=UTC),
    )
    reads = {
        "get_customer": lambda: repo.get_customer(org_b, customer_a.id),
        "get_customer_by_code": lambda: repo.get_customer_by_code(org_b, customer_a.code),
        "list_customers": lambda: repo.list_customers(org_b),
        "get_contract": lambda: repo.get_contract(site_b, contract_a.id),
        "get_contract_by_code": lambda: repo.get_contract_by_code(org_b, site_b, customer_a.id, "PG-C-01"),
        "list_contracts": lambda: repo.list_contracts(org_b, site_b),
        "get_term": lambda: repo.get_term(site_b, term_a.id),
        "get_term_for_update": lambda: repo.get_term_for_update(site_b, term_a.id),
        "list_terms": lambda: repo.list_terms(site_b, contract_a.id),
        "get_zone_version": lambda: repo.get_zone_version(site_b, zone_a.id),
        "get_obligation": lambda: repo.get_obligation(site_b, obligation_a.id),
        "get_obligation_for_update": lambda: repo.get_obligation_for_update(site_b, obligation_a.id),
        "list_obligations": lambda: repo.list_obligations(site_b),
        "get_occurrence": lambda: repo.get_occurrence(site_b, occurrence_a.id),
        "list_occurrences": lambda: repo.list_occurrences(site_b, contract_a.id),
        "get_settlement": lambda: repo.get_settlement(site_b, settlement_a.settlement.id),
        "get_settlement_for_update": lambda: repo.get_settlement_for_update(site_b, settlement_a.settlement.id),
        "list_settlements": lambda: repo.list_settlements(site_b, contract_a.id),
        "get_settlement_lines": lambda: repo.get_settlement_lines(site_b, settlement_a.settlement.id),
        "get_confirmation": lambda: repo.get_confirmation(site_b, settlement_a.settlement.id, "customer"),
        "list_confirmations": lambda: repo.list_confirmations(site_b, settlement_a.settlement.id),
    }
    result = reads[method]()
    if method == "list_contracts":
        assert contract_a.id not in {row.id for row in result}
    elif method == "list_customers":
        assert customer_a.id not in {row.id for row in result}
    else:
        assert result is None or result == []
    assert repo.get_contract(site_b, contract_b.id) is not None


def test_cross_site_writes_cannot_move_or_change_foreign_rows(contracts_repository_backend):
    backend, _ = contracts_repository_backend
    service, repo, org_a, site_a, maker_id, customer_a, contract_a, term_a, zone_a, obligation_a = build_contracts(
        contracts_repository_backend,
    )
    org_b, site_b = uuid4(), uuid4()
    customer_b = service.create_customer(org_id=org_b, code="WRITE-OTHER", name="Other")
    service.create_contract(
        org_id=org_b, customer_id=customer_b.id, code="WRITE-OTHER-01", start=date(2026, 1, 1),
        end=date(2026, 12, 31), site_ids=frozenset({site_b}),
    )
    same_org_site = uuid4()
    service.create_contract(
        org_id=org_a, customer_id=customer_a.id, code="WRITE-OTHER-SITE", start=date(2026, 1, 1),
        end=date(2026, 12, 31), site_ids=frozenset({same_org_site}),
    )
    slot = datetime(2026, 1, 7, 8, tzinfo=UTC)
    occurrence = Occurrence(
        uuid4(), site_a, obligation_a.id, slot, slot + timedelta(minutes=30), Decimal("12.5000"), OccurrenceState.PLANNED,
    )
    assert repo.put_occurrence(site_a, occurrence)
    settlement_view = service.create_settlement(
        site_id=site_a, contract_id=contract_a.id, period_start=date(2026, 1, 7),
        period_end=date(2026, 1, 7), maker_id=maker_id,
    )
    confirmation_view = service.submit_settlement(
        site_id=site_a, settlement_id=settlement_view.settlement.id, submitted_by_id=uuid4(),
    )
    confirmation_view = service.confirm_settlement(
        site_id=site_a, settlement_id=confirmation_view.settlement.id, side="customer", actor_id=uuid4(),
        decision="confirm", now=datetime(2026, 1, 8, tzinfo=UTC),
    )
    settlement = confirmation_view.settlement
    confirmation = confirmation_view.confirmations[0]
    if backend.is_postgres:
        marker = backend._run(
            "select kind,decision from iam.approvals where site_id=%s and target_type='settlement' and target_id=%s",
            (site_a, settlement.id),
        )
        assert marker == ("contract_confirmation_self_asserted", "self_asserted")
    original_lines = repo.get_settlement_lines(site_a, settlement.id)
    approved_term = repo.get_term(site_a, term_a.id)

    def blocked(operation):
        try:
            operation()
        except ContractsRuleError:
            return

    blocked(lambda: repo.put_customer(org_b, replace(customer_a, name="cross-org rewrite")))
    blocked(lambda: repo.put_contract(org_b, replace(contract_a, site_ids=frozenset({site_b}))))
    blocked(lambda: repo.put_contract(org_a, replace(contract_a, site_ids=frozenset({same_org_site}))))
    blocked(lambda: repo.put_term(site_b, term_a))
    blocked(lambda: repo.put_zone_version(site_b, zone_a))
    blocked(lambda: repo.put_obligation(site_b, obligation_a))
    blocked(lambda: repo.put_occurrence(site_b, occurrence))
    repo.delete_occurrence(site_b, occurrence.id)
    blocked(lambda: repo.replace_occurrence(site_b, replace(occurrence, qty=Decimal("1.0000"))))
    blocked(lambda: repo.put_settlement(site_b, settlement))
    blocked(lambda: repo.put_settlement_lines(site_b, settlement.id, []))
    blocked(lambda: repo.put_confirmation(site_b, confirmation))
    assert repo.get_confirmation(site_b, settlement.id, "customer") is None

    assert repo.get_customer(org_a, customer_a.id) == customer_a
    assert repo.get_contract(site_a, contract_a.id) is not None
    assert repo.get_contract(same_org_site, contract_a.id) is None
    assert repo.get_term(site_a, term_a.id) == approved_term
    assert repo.get_zone_version(site_a, zone_a.id) == zone_a
    assert repo.get_obligation(site_a, obligation_a.id) == obligation_a
    assert repo.get_occurrence(site_a, occurrence.id) == occurrence
    assert repo.get_settlement(site_a, settlement.id) == settlement
    assert repo.get_settlement_lines(site_a, settlement.id) == original_lines
    assert repo.get_confirmation(site_a, settlement.id, "customer") == confirmation


def test_concurrent_overlapping_terms_for_one_customer_contract_have_one_approval(contracts_repository_backend):
    service, repo, org_id, site_id, maker_id, _, _, _, _, _ = build_contracts(contracts_repository_backend)
    customer = service.create_customer(org_id=org_id, code="PG-TERMS", name="Terms")
    contract = service.create_contract(
        org_id=org_id, customer_id=customer.id, code="PG-TERMS-01", start=date(2026, 1, 1),
        end=date(2026, 12, 31), site_ids=frozenset({site_id}),
    )
    first = service.add_term(
        site_id=site_id, contract_id=contract.id, file_id=uuid4(),
        valid_from=datetime(2026, 2, 1, tzinfo=UTC), valid_to=datetime(2026, 5, 1, tzinfo=UTC), maker_id=maker_id,
    )
    second = service.add_term(
        site_id=site_id, contract_id=contract.id, file_id=uuid4(),
        valid_from=datetime(2026, 4, 1, tzinfo=UTC), valid_to=datetime(2026, 7, 1, tzinfo=UTC), maker_id=maker_id,
    )
    read_barrier = Barrier(2)
    list_terms = repo.list_terms

    def synchronized_list_terms(site_id, contract_id):
        rows = list_terms(site_id, contract_id)
        try:
            read_barrier.wait(timeout=0.2)
        except BrokenBarrierError:
            # With the contract lock held, the second approver cannot read until the first commits.
            pass
        return rows

    repo.list_terms = synchronized_list_terms
    outcomes = threaded(
        lambda: service.approve_term(site_id=site_id, contract_id=contract.id, term_id=first.id, approver_id=uuid4()),
        lambda: service.approve_term(site_id=site_id, contract_id=contract.id, term_id=second.id, approver_id=uuid4()),
    )
    assert sum(not isinstance(item, Exception) for item in outcomes) == 1
    assert sum(isinstance(item, ContractsRuleError) for item in outcomes) == 1
    assert sum(row.state.value == "approved" for row in service.list_terms(site_id, contract.id)) == 1


def test_concurrent_occurrence_slot_inserts_return_one_new_and_one_existing(contracts_repository_backend):
    _, repo, _, site_id, _, _, _, _, _, obligation = build_contracts(contracts_repository_backend)
    slot = datetime(2026, 2, 1, 8, tzinfo=UTC)
    rows = [Occurrence(uuid4(), site_id, obligation.id, slot, slot + timedelta(minutes=30),
                       Decimal("12.5000"), OccurrenceState.PLANNED) for _ in range(2)]
    outcomes = threaded(*(lambda row=row: repo.put_occurrence(site_id, row) for row in rows))
    assert sorted(outcomes) == [False, True]
    matches = [row for row in repo.list_occurrences(site_id) if row.obligation_id == obligation.id and row.slot_at == slot]
    assert len(matches) == 1


def test_concurrent_duplicate_contract_code_returns_one_existing_contract(contracts_repository_backend):
    service, _, org_id, site_id, _, customer, _, _, _, _ = build_contracts(contracts_repository_backend)
    outcomes = threaded(*(
        lambda: service.create_contract(
            org_id=org_id, customer_id=customer.id, code="PG-RACE", start=date(2026, 6, 1),
            end=date(2026, 12, 31), site_ids=frozenset({site_id}),
        ) for _ in range(2)
    ))
    assert sum(not isinstance(item, Exception) for item in outcomes) == 1
    assert sum(isinstance(item, ContractsRuleError) for item in outcomes) == 1
    assert len([row for row in service.list_contracts(org_id=org_id, site_id=site_id) if row.code == "PG-RACE"]) == 1


def test_concurrent_obligation_approval_has_one_winner(contracts_repository_backend):
    service, repo, _, site_id, _, _, _, _, _, obligation = build_contracts(contracts_repository_backend)
    outcomes = threaded(
        lambda: service.approve_obligation(site_id=site_id, obligation_id=obligation.id, reviewer_id=uuid4()),
        lambda: service.approve_obligation(site_id=site_id, obligation_id=obligation.id, reviewer_id=uuid4()),
    )
    assert sum(not isinstance(item, Exception) for item in outcomes) == 1
    assert sum(isinstance(item, ContractsRuleError) for item in outcomes) == 1
    assert repo.get_obligation(site_id, obligation.id).state.value == "approved"


def test_concurrent_same_side_settlement_confirmations_have_one_winner(contracts_repository_backend):
    service, repo, _, site_id, maker_id, _, contract, _, _, obligation = build_contracts(contracts_repository_backend)
    slot = datetime(2026, 3, 1, 8, tzinfo=UTC)
    occurrence = Occurrence(
        uuid4(), site_id, obligation.id, slot, slot + timedelta(minutes=30), Decimal("12.5000"), OccurrenceState.PLANNED,
    )
    assert repo.put_occurrence(site_id, occurrence)
    view = service.create_settlement(
        site_id=site_id, contract_id=contract.id, period_start=date(2026, 3, 1),
        period_end=date(2026, 3, 1), maker_id=maker_id,
    )
    service.submit_settlement(site_id=site_id, settlement_id=view.settlement.id, submitted_by_id=uuid4())
    outcomes = threaded(*(
        lambda actor=uuid4(): service.confirm_settlement(
            site_id=site_id, settlement_id=view.settlement.id, side="customer", actor_id=actor,
            decision="confirm", now=datetime(2026, 3, 2, tzinfo=UTC),
        ) for _ in range(2)
    ))
    assert sum(not isinstance(item, Exception) for item in outcomes) == 1
    assert sum(isinstance(item, ContractsRuleError) for item in outcomes) == 1
    current = service.get_settlement_view(site_id=site_id, settlement_id=view.settlement.id)
    assert current.settlement.state is SettlementState.SUBMITTED
    assert len(current.confirmations) == 1


def test_pg_repository_rejects_stale_confirmations_and_cross_contract_or_locked_lines(contracts_repository_backend):
    backend, repo = contracts_repository_backend
    if not backend.is_postgres:
        pytest.skip("repository invariants are enforced by PostgreSQL")

    service, repo, org_id, site_id, maker_id, customer, contract, _, zone, obligation = build_contracts(
        contracts_repository_backend,
    )
    other_contract = service.create_contract(
        org_id=org_id, customer_id=customer.id, code="PG-OTHER-SETTLEMENT", start=date(2026, 1, 1),
        end=date(2026, 12, 31), site_ids=frozenset({site_id}),
    )
    other_term = service.add_term(
        site_id=site_id, contract_id=other_contract.id, file_id=uuid4(),
        valid_from=datetime(2026, 1, 1, tzinfo=UTC), valid_to=datetime(2027, 1, 1, tzinfo=UTC), maker_id=maker_id,
    )
    service.approve_term(site_id=site_id, contract_id=other_contract.id, term_id=other_term.id, approver_id=uuid4())
    other_obligation = service.create_obligation(
        site_id=site_id, term_id=other_term.id, zone_version_id=zone.id, service_id=uuid4(),
        code="OTHER-FLOOR", unit="m2", qty=Decimal("2.0000"),
        cadence=Cadence("daily", (time(8),), timedelta(minutes=30)), criteria={}, maker_id=maker_id,
    )
    slot = datetime(2026, 5, 1, 8, tzinfo=UTC)
    for row in (obligation, other_obligation):
        assert repo.put_occurrence(
            site_id,
            Occurrence(uuid4(), site_id, row.id, slot, slot + timedelta(minutes=30), Decimal("2.0000"),
                       OccurrenceState.PLANNED),
        )

    current = service.create_settlement(
        site_id=site_id, contract_id=contract.id, period_start=slot.date(), period_end=slot.date(), maker_id=maker_id,
    )
    other = service.create_settlement(
        site_id=site_id, contract_id=other_contract.id, period_start=slot.date(), period_end=slot.date(), maker_id=maker_id,
    )
    other_line = repo.get_settlement_lines(site_id, other.settlement.id)[0]
    with pytest.raises(ContractsRuleError, match="cùng hợp đồng"):
        repo.put_settlement_lines(
            site_id, current.settlement.id, [replace(other_line, settlement_id=current.settlement.id)],
        )

    with pytest.raises(ContractsRuleError, match="chỉ kỳ đã trình"):
        repo.put_confirmation(
            site_id,
            Confirmation(uuid4(), current.settlement.id, "customer", uuid4(), current.settlement.revision,
                         "confirm", datetime(2026, 5, 2, tzinfo=UTC)),
        )

    submitted = service.submit_settlement(
        site_id=site_id, settlement_id=current.settlement.id, submitted_by_id=uuid4(),
    )
    with pytest.raises(ContractsRuleError, match="revision xác nhận không khớp"):
        repo.put_confirmation(
            site_id,
            Confirmation(uuid4(), current.settlement.id, "customer", uuid4(), submitted.settlement.revision + 1,
                         "confirm", datetime(2026, 5, 2, tzinfo=UTC)),
        )

    for side in ("customer", "provider"):
        service.confirm_settlement(
            site_id=site_id, settlement_id=current.settlement.id, side=side, actor_id=uuid4(), decision="confirm",
            now=datetime(2026, 5, 2, tzinfo=UTC),
        )
    confirmed = service.get_settlement_view(site_id=site_id, settlement_id=current.settlement.id)
    with pytest.raises(ContractsRuleError, match="đã chốt hoặc được thay thế"):
        repo.put_settlement_lines(site_id, confirmed.settlement.id, list(confirmed.lines))
    service.reopen_settlement(
        site_id=site_id, settlement_id=confirmed.settlement.id, reviewer_id=uuid4(), reason="Reconcile sample",
    )
    with pytest.raises(ContractsRuleError, match="đã chốt hoặc được thay thế"):
        repo.put_settlement_lines(site_id, confirmed.settlement.id, list(confirmed.lines))


def test_create_settlement_locks_contract_before_snapshot_reads(contracts_repository_backend):
    service, repo, _, site_id, maker_id, _, contract, _, _, obligation = build_contracts(
        contracts_repository_backend,
    )
    slot = datetime(2026, 6, 10, 8, tzinfo=UTC)
    assert repo.put_occurrence(
        site_id,
        Occurrence(uuid4(), site_id, obligation.id, slot, slot + timedelta(minutes=30), Decimal("1.0000"),
                   OccurrenceState.PLANNED),
    )
    events = []

    for method, event in (
        ("lock_settlement_contract", "lock"),
        ("list_settlements", "settlements"),
        ("list_occurrences", "occurrences"),
        ("list_obligations", "obligations"),
        ("put_settlement_lines", "lines"),
    ):
        original = getattr(repo, method)

        def record(*args, _original=original, _event=event, **kwargs):
            events.append(_event)
            return _original(*args, **kwargs)

        setattr(repo, method, record)

    class RecordingResults:
        def results_for_occurrences(self, *, site_id, occurrence_ids):
            events.append("order_results")
            return ()

    service.order_result_provider = RecordingResults()
    service.create_settlement(
        site_id=site_id, contract_id=contract.id, period_start=slot.date(), period_end=slot.date(), maker_id=maker_id,
    )
    assert events == ["lock", "settlements", "occurrences", "order_results", "obligations", "lines"]


def test_pg_concurrent_customer_and_provider_confirmations_finalize_with_two_rows(contracts_repository_backend):
    backend, repo = contracts_repository_backend
    if not backend.is_postgres:
        pytest.skip("this race test requires PostgreSQL row locks")
    service, repo, _, site_id, maker_id, _, contract, _, _, obligation = build_contracts(
        contracts_repository_backend,
    )
    slot = datetime(2026, 7, 1, 8, tzinfo=UTC)
    assert repo.put_occurrence(
        site_id,
        Occurrence(uuid4(), site_id, obligation.id, slot, slot + timedelta(minutes=30), Decimal("3.0000"),
                   OccurrenceState.PLANNED),
    )
    draft = service.create_settlement(
        site_id=site_id, contract_id=contract.id, period_start=slot.date(), period_end=slot.date(), maker_id=maker_id,
    )
    service.submit_settlement(site_id=site_id, settlement_id=draft.settlement.id, submitted_by_id=uuid4())
    now = datetime(2026, 7, 2, tzinfo=UTC)
    outcomes = threaded(
        lambda: service.confirm_settlement(
            site_id=site_id, settlement_id=draft.settlement.id, side="customer", actor_id=uuid4(),
            decision="confirm", now=now,
        ),
        lambda: service.confirm_settlement(
            site_id=site_id, settlement_id=draft.settlement.id, side="provider", actor_id=uuid4(),
            decision="confirm", now=now,
        ),
    )
    assert len(outcomes) == 2 and all(not isinstance(row, ContractsRuleError) for row in outcomes)
    final = service.get_settlement_view(site_id=site_id, settlement_id=draft.settlement.id)
    assert final.settlement.state is SettlementState.CONFIRMED
    assert len(final.confirmations) == 2
    assert {row.side for row in final.confirmations} == {"customer", "provider"}


def test_pg_concurrent_settlement_creation_has_one_winner(contracts_repository_backend):
    backend, repo = contracts_repository_backend
    if not backend.is_postgres:
        pytest.skip("this race test requires PostgreSQL advisory locks")
    service, repo, _, site_id, maker_id, _, contract, _, _, _ = build_contracts(contracts_repository_backend)
    create = lambda: service.create_settlement(
        site_id=site_id, contract_id=contract.id, period_start=date(2026, 8, 1),
        period_end=date(2026, 8, 1), maker_id=maker_id,
    )
    outcomes = threaded(create, create)
    assert sum(not isinstance(row, ContractsRuleError) for row in outcomes) == 1
    assert sum(isinstance(row, ContractsRuleError) for row in outcomes) == 1
    assert len(repo.list_settlements(site_id, contract.id)) == 1


def test_failed_second_settlement_line_insert_rolls_back_the_whole_replacement(contracts_repository_backend):
    service, repo, _, site_id, maker_id, _, contract, _, _, obligation = build_contracts(contracts_repository_backend)
    slot = datetime(2026, 4, 1, 8, tzinfo=UTC)
    occurrence = Occurrence(
        uuid4(), site_id, obligation.id, slot, slot + timedelta(minutes=30), Decimal("12.5000"), OccurrenceState.PLANNED,
    )
    assert repo.put_occurrence(site_id, occurrence)
    view = service.create_settlement(
        site_id=site_id, contract_id=contract.id, period_start=date(2026, 4, 1),
        period_end=date(2026, 4, 1), maker_id=maker_id,
    )
    original = repo.get_settlement_lines(site_id, view.settlement.id)
    invalid = replace(original[0], id=uuid4(), occurrence_id=uuid4())
    with pytest.raises(ContractsRuleError):
        repo.put_settlement_lines(site_id, view.settlement.id, [replace(original[0], id=uuid4()), invalid])
    assert repo.get_settlement_lines(site_id, view.settlement.id) == original


def test_numeric_18_4_rejects_rounding_in_both_adapters(contracts_repository_backend):
    service, _, _, site_id, maker_id, _, contract, term, zone, _ = build_contracts(contracts_repository_backend)
    with pytest.raises(ContractsRuleError, match=r"numeric\(18,4\)"):
        service.create_obligation(
            site_id=site_id, term_id=term.id, zone_version_id=zone.id, service_id=uuid4(), code="TOO-SCALE",
            unit="m2", qty=Decimal("1.00001"), cadence=Cadence("daily", (time(8),), timedelta(minutes=30)),
            criteria={}, maker_id=maker_id,
        )

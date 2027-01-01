from dataclasses import replace
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from threading import Barrier, Thread
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.modules.cleaning.domain import Cadence
from app.modules.contracts.domain import (
    ContractsDependencyUnavailable, ContractsNotFoundError, ContractsRuleError,
    Confirmation, OccurrenceOrderResult, SettlementState,
)
from app.modules.contracts.schemas import ConfirmationCreate, SettlementCreate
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


class FixedResults:
    def __init__(self, rows=()):
        self.rows = tuple(rows)
        self.calls = []

    def results_for_occurrences(self, *, site_id, occurrence_ids):
        self.calls.append((site_id, tuple(occurrence_ids)))
        return self.rows


class Publisher:
    def publish(self, *, site_id, occurrences):
        return None


def populated(*, results=()):
    repo, service, org_id, site_id, maker_id, customer, contract, term = setup_service()
    service.slot_publisher = Publisher()
    service.order_result_provider = FixedResults(results)
    service.approve_term(site_id=site_id, contract_id=contract.id, term_id=term.id, approver_id=maker_id)
    obligation = service.create_obligation(
        site_id=site_id, term_id=term.id, zone_version_id=next(iter(repo.zone_versions)),
        service_id=uuid4(), code="CLEAN", unit="m2", qty=Decimal("80"),
        cadence=Cadence("daily", (time(8),), timedelta(minutes=30)),
        criteria={"threshold": "pass"}, maker_id=maker_id,
    )
    obligation = service.approve_obligation(site_id=site_id, obligation_id=obligation.id, reviewer_id=uuid4())
    service.create_occurrences(
        site_id=site_id, contract_id=contract.id, first_day=date(2026, 1, 1),
        last_day=date(2026, 1, 1), now=datetime(2025, 12, 1, tzinfo=UTC),
    )
    occurrence = repo.list_occurrences(site_id, contract.id)[0]
    return repo, service, site_id, maker_id, customer, contract, obligation, occurrence


def run_together(*operations):
    barrier = Barrier(len(operations) + 1)
    outcomes = []

    def run(operation):
        barrier.wait()
        try:
            outcomes.append(operation())
        except ContractsRuleError as exc:
            outcomes.append(exc)

    threads = [Thread(target=run, args=(operation,)) for operation in operations]
    for thread in threads:
        thread.start()
    barrier.wait()
    for thread in threads:
        thread.join(timeout=3)
        assert not thread.is_alive(), "concurrent settlement operation did not finish"
    return outcomes


def test_settlement_counts_one_accepted_result_per_occurrence_and_caps_at_due():
    result_rows = []
    repo, service, site_id, maker_id, customer, contract, obligation, occurrence = populated()
    order_a, order_b, inspection_a, inspection_b = uuid4(), uuid4(), uuid4(), uuid4()
    service.order_result_provider = FixedResults([
        OccurrenceOrderResult(occurrence.id, order_a, inspection_a, Decimal("60")),
        OccurrenceOrderResult(occurrence.id, order_b, inspection_b, Decimal("25")),
        OccurrenceOrderResult(occurrence.id, uuid4(), None, Decimal("100")),
    ])
    view = service.create_settlement(
        site_id=site_id, contract_id=contract.id, period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 2), maker_id=maker_id,
    )
    assert len(view.lines) == 1
    line = view.lines[0]
    assert line.due_qty == Decimal("80") and line.accepted_qty == Decimal("80")
    assert line.unit == obligation.unit
    assert set(line.basis["order_ids"]) == {str(order_a), str(order_b), line.basis["accepted_order_id"]}
    assert len(line.basis["inspection_ids"]) == 2
    assert line.basis["obligation_id"] == str(obligation.id)


def test_cancelled_order_does_not_reduce_due_quantity_and_units_stay_separate():
    repo, service, site_id, maker_id, _, contract, obligation, occurrence = populated()
    service.order_result_provider = FixedResults([
        OccurrenceOrderResult(occurrence.id, uuid4(), uuid4(), Decimal("70"), accepted=True, cancelled=True),
    ])
    other_obligation = service.create_obligation(
        site_id=site_id, term_id=obligation.term_id, zone_version_id=obligation.zone_version_id,
        service_id=uuid4(), code="RUNS", unit="luot", qty=Decimal("2"),
        cadence=Cadence("daily", (time(9),), timedelta(minutes=15)), criteria={}, maker_id=maker_id,
    )
    service.approve_obligation(site_id=site_id, obligation_id=other_obligation.id, reviewer_id=uuid4())
    service.create_occurrences(
        site_id=site_id, contract_id=contract.id, first_day=date(2026, 1, 1), last_day=date(2026, 1, 1),
        now=datetime(2025, 12, 1, tzinfo=UTC),
    )
    first = service.create_settlement(
        site_id=site_id, contract_id=contract.id, period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 2), maker_id=maker_id,
    )
    amounts = {line.unit: (line.due_qty, line.accepted_qty) for line in first.lines}
    assert amounts == {"m2": (Decimal("80"), Decimal("0")), "luot": (Decimal("2"), Decimal("0"))}


def test_settlement_requires_order_result_provider_and_site_contract_scope():
    _, service, site_id, maker_id, _, contract, _, _ = populated()
    service.order_result_provider = None
    with pytest.raises(ContractsDependencyUnavailable, match="order result provider"):
        service.create_settlement(
            site_id=site_id, contract_id=contract.id, period_start=date(2026, 1, 1),
            period_end=date(2026, 1, 2), maker_id=maker_id,
        )
    with pytest.raises(ContractsNotFoundError, match="hợp đồng"):
        service.create_settlement(
            site_id=uuid4(), contract_id=contract.id, period_start=date(2026, 1, 1),
            period_end=date(2026, 1, 2), maker_id=maker_id,
        )
    with pytest.raises(ValidationError):
        SettlementCreate(contract_id=contract.id, period_start="2026-01-02", period_end="2026-01-01")


def test_locked_settlement_rejects_edit_and_maker_cannot_confirm():
    _, service, site_id, maker_id, _, contract, _, occurrence = populated()
    view = service.create_settlement(
        site_id=site_id, contract_id=contract.id, period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 2), maker_id=maker_id,
    )
    line = view.lines[0]
    with pytest.raises(ContractsRuleError, match="0..đến hạn"):
        service.update_settlement_lines(
            site_id=site_id, settlement_id=view.settlement.id,
            updates=[(occurrence.id, Decimal("81"), None)],
            edited_by_id=uuid4(),
        )
    submitter_id = uuid4()
    submitted = service.submit_settlement(
        site_id=site_id, settlement_id=view.settlement.id, submitted_by_id=submitter_id,
    )
    with pytest.raises(ContractsRuleError, match="đã khóa"):
        service.update_settlement_lines(
            site_id=site_id, settlement_id=view.settlement.id,
            updates=[(line.occurrence_id, Decimal("50"), "corrected")],
            edited_by_id=uuid4(),
        )
    with pytest.raises(ContractsRuleError, match="người trình"):
        service.confirm_settlement(
            site_id=site_id, settlement_id=submitted.settlement.id, side="customer", actor_id=maker_id,
            decision="confirm", now=datetime(2026, 1, 3, tzinfo=UTC),
        )
    with pytest.raises(ContractsRuleError, match="người trình"):
        service.confirm_settlement(
            site_id=site_id, settlement_id=submitted.settlement.id, side="customer", actor_id=submitter_id,
            decision="confirm", now=datetime(2026, 1, 3, tzinfo=UTC),
        )


def test_two_parties_confirm_same_revision_and_return_requires_reason():
    _, service, site_id, maker_id, _, contract, _, _ = populated()
    view = service.create_settlement(
        site_id=site_id, contract_id=contract.id, period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 2), maker_id=maker_id,
    )
    service.submit_settlement(
        site_id=site_id, settlement_id=view.settlement.id, submitted_by_id=uuid4(),
    )
    with pytest.raises(ContractsRuleError, match="phải có lý do"):
        service.confirm_settlement(
            site_id=site_id, settlement_id=view.settlement.id, side="customer", actor_id=uuid4(),
            decision="return", now=datetime(2026, 1, 3, tzinfo=UTC),
        )
    with pytest.raises(ValidationError):
        ConfirmationCreate(side="customer", decision="return")
    first = service.confirm_settlement(
        site_id=site_id, settlement_id=view.settlement.id, side="customer", actor_id=uuid4(),
        decision="confirm", now=datetime(2026, 1, 3, tzinfo=UTC),
    )
    assert first.settlement.state is SettlementState.SUBMITTED
    with pytest.raises(ContractsRuleError, match="bên này đã phản hồi"):
        service.confirm_settlement(
            site_id=site_id, settlement_id=view.settlement.id, side="customer", actor_id=uuid4(),
            decision="confirm", now=datetime(2026, 1, 3, tzinfo=UTC),
        )
    with pytest.raises(ContractsRuleError, match="hai bên"):
        service.confirm_settlement(
            site_id=site_id, settlement_id=view.settlement.id, side="provider", actor_id=first.confirmations[0].actor_id,
            decision="confirm", now=datetime(2026, 1, 4, tzinfo=UTC),
        )
    final = service.confirm_settlement(
        site_id=site_id, settlement_id=view.settlement.id, side="provider", actor_id=uuid4(),
        decision="confirm", now=datetime(2026, 1, 4, tzinfo=UTC),
    )
    assert final.settlement.state is SettlementState.CONFIRMED
    assert {row.revision for row in final.confirmations} == {1}


def test_settlement_does_not_finalize_with_confirmation_from_another_revision(contracts_repository_backend):
    backend, _ = contracts_repository_backend
    repo, service, site_id, maker_id, _, contract, _, _ = populated()
    view = service.create_settlement(
        site_id=site_id, contract_id=contract.id, period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 1), maker_id=maker_id,
    )
    service.submit_settlement(
        site_id=site_id, settlement_id=view.settlement.id, submitted_by_id=uuid4(),
    )
    stale_confirmation = Confirmation(
        uuid4(), view.settlement.id, "customer", uuid4(), 2, "confirm", datetime(2026, 1, 2, tzinfo=UTC),
    )
    if backend.is_postgres:
        with pytest.raises(ContractsRuleError, match="revision xác nhận không khớp"):
            repo.put_confirmation(site_id, stale_confirmation)
    else:
        repo.put_confirmation(site_id, stale_confirmation)
    still_open = service.confirm_settlement(
        site_id=site_id, settlement_id=view.settlement.id, side="provider", actor_id=uuid4(),
        decision="confirm", now=datetime(2026, 1, 3, tzinfo=UTC),
    )
    assert still_open.settlement.state is SettlementState.SUBMITTED
    expected_revisions = {1} if backend.is_postgres else {1, 2}
    assert {row.revision for row in still_open.confirmations} == expected_revisions


def test_reopen_creates_new_revision_and_keeps_previous_signed_version_immutable():
    repo, service, site_id, maker_id, _, contract, _, occurrence = populated()
    original = service.create_settlement(
        site_id=site_id, contract_id=contract.id, period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 2), maker_id=maker_id,
    )
    service.submit_settlement(
        site_id=site_id, settlement_id=original.settlement.id, submitted_by_id=uuid4(),
    )
    with pytest.raises(ContractsRuleError, match="lý do"):
        service.reopen_settlement(
            site_id=site_id, settlement_id=original.settlement.id, reviewer_id=uuid4(), reason="  ",
        )
    service.confirm_settlement(
        site_id=site_id, settlement_id=original.settlement.id, side="customer", actor_id=uuid4(),
        decision="confirm", now=datetime(2026, 1, 3, tzinfo=UTC),
    )
    service.confirm_settlement(
        site_id=site_id, settlement_id=original.settlement.id, side="provider", actor_id=uuid4(),
        decision="confirm", now=datetime(2026, 1, 4, tzinfo=UTC),
    )
    old_line = original.lines[0]
    reopened = service.reopen_settlement(
        site_id=site_id, settlement_id=original.settlement.id, reviewer_id=uuid4(), reason="Đối chiếu lại",
    )
    assert reopened.settlement.revision == 2 and reopened.settlement.previous_id == original.settlement.id
    assert reopened.settlement.state is SettlementState.DRAFT
    assert service.get_settlement_view(site_id=site_id, settlement_id=original.settlement.id).settlement.state is SettlementState.SUPERSEDED
    assert len(service.get_settlement_view(site_id=site_id, settlement_id=original.settlement.id).confirmations) == 2
    changed = service.update_settlement_lines(
        site_id=site_id, settlement_id=reopened.settlement.id,
        updates=[(occurrence.id, Decimal("70"), "reviewed")],
        edited_by_id=uuid4(),
    )
    assert changed.lines[0].accepted_qty == Decimal("70")
    assert service.get_settlement_view(site_id=site_id, settlement_id=original.settlement.id).lines[0] == old_line
    assert changed.settlement.reopen_reason == "Đối chiếu lại"
    with pytest.raises(ContractsRuleError, match="chỉ kỳ đã trình"):
        service.confirm_settlement(
            site_id=site_id, settlement_id=original.settlement.id, side="provider", actor_id=uuid4(),
            decision="confirm", now=datetime(2026, 1, 5, tzinfo=UTC),
        )


def test_reopened_by_and_last_editor_cannot_confirm_the_new_revision():
    _, service, site_id, maker_id, _, contract, _, occurrence = populated()
    original = service.create_settlement(
        site_id=site_id, contract_id=contract.id, period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 2), maker_id=maker_id,
    )
    service.submit_settlement(
        site_id=site_id, settlement_id=original.settlement.id, submitted_by_id=uuid4(),
    )
    reviewer_id = uuid4()
    reopened = service.reopen_settlement(
        site_id=site_id, settlement_id=original.settlement.id, reviewer_id=reviewer_id, reason="Review",
    )
    editor_id = uuid4()
    edited = service.update_settlement_lines(
        site_id=site_id, settlement_id=reopened.settlement.id,
        updates=[(occurrence.id, Decimal("70"), "accepted with discrepancy")], edited_by_id=editor_id,
    )
    assert edited.settlement.reopened_by_id == reviewer_id
    assert edited.settlement.last_edited_by_id == editor_id
    submitted = service.submit_settlement(
        site_id=site_id, settlement_id=reopened.settlement.id, submitted_by_id=uuid4(),
    )
    for actor_id in (reviewer_id, editor_id):
        with pytest.raises(ContractsRuleError, match="không được tự xác nhận"):
            service.confirm_settlement(
                site_id=site_id, settlement_id=submitted.settlement.id, side="customer", actor_id=actor_id,
                decision="confirm", now=datetime(2026, 1, 4, tzinfo=UTC),
            )


def test_settlement_line_shortfall_requires_reason_and_records_editor():
    _, service, site_id, maker_id, _, contract, _, occurrence = populated()
    view = service.create_settlement(
        site_id=site_id, contract_id=contract.id, period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 2), maker_id=maker_id,
    )
    with pytest.raises(ContractsRuleError, match="phải có lý do"):
        service.update_settlement_lines(
            site_id=site_id, settlement_id=view.settlement.id,
            updates=[(occurrence.id, Decimal("70"), None)], edited_by_id=uuid4(),
        )
    editor_id = uuid4()
    edited = service.update_settlement_lines(
        site_id=site_id, settlement_id=view.settlement.id,
        updates=[(occurrence.id, Decimal("70"), "chênh lệch sau kiểm tra")], edited_by_id=editor_id,
    )
    assert edited.lines[0].reason == "chênh lệch sau kiểm tra"
    assert edited.settlement.last_edited_by_id == editor_id


@pytest.mark.parametrize("qty", [Decimal("NaN"), Decimal("sNaN"), Decimal("Infinity"), Decimal("-Infinity")])
def test_settlement_update_rejects_non_finite_quantity_as_contract_rule_error(qty):
    _, service, site_id, maker_id, _, contract, _, occurrence = populated()
    view = service.create_settlement(
        site_id=site_id, contract_id=contract.id, period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 2), maker_id=maker_id,
    )
    with pytest.raises(ContractsRuleError, match="hữu hạn"):
        service.update_settlement_lines(
            site_id=site_id, settlement_id=view.settlement.id,
            updates=[(occurrence.id, qty, "invalid")], edited_by_id=uuid4(),
        )


def test_order_result_provider_non_finite_quantity_is_a_contract_rule_error():
    _, service, site_id, maker_id, _, contract, _, occurrence = populated()
    service.order_result_provider = FixedResults([
        OccurrenceOrderResult(occurrence.id, uuid4(), None, Decimal("sNaN")),
    ])
    with pytest.raises(ContractsRuleError, match="không hữu hạn"):
        service.create_settlement(
            site_id=site_id, contract_id=contract.id, period_start=date(2026, 1, 1),
            period_end=date(2026, 1, 1), maker_id=maker_id,
        )


def test_multiple_results_for_one_occurrence_use_maximum_not_sum():
    repo, service, site_id, maker_id, _, contract, _, occurrence = populated()
    occurrence = replace(occurrence, qty=Decimal("100"))
    repo.replace_occurrence(site_id, occurrence)
    service.order_result_provider = FixedResults([
        OccurrenceOrderResult(occurrence.id, uuid4(), None, Decimal("4")),
        OccurrenceOrderResult(occurrence.id, uuid4(), None, Decimal("6")),
    ])
    view = service.create_settlement(
        site_id=site_id, contract_id=contract.id, period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 1), maker_id=maker_id,
    )
    assert view.lines[0].due_qty == Decimal("100")
    assert view.lines[0].accepted_qty == Decimal("6")


def test_confirmed_settlement_blocks_new_occurrence_creation_for_its_period():
    _, service, site_id, maker_id, _, contract, _, _ = populated()
    settlement = service.create_settlement(
        site_id=site_id, contract_id=contract.id, period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 1), maker_id=maker_id,
    )
    service.submit_settlement(
        site_id=site_id, settlement_id=settlement.settlement.id, submitted_by_id=uuid4(),
    )
    service.confirm_settlement(
        site_id=site_id, settlement_id=settlement.settlement.id, side="customer", actor_id=uuid4(),
        decision="confirm", now=datetime(2026, 1, 2, tzinfo=UTC),
    )
    service.confirm_settlement(
        site_id=site_id, settlement_id=settlement.settlement.id, side="provider", actor_id=uuid4(),
        decision="confirm", now=datetime(2026, 1, 2, tzinfo=UTC),
    )
    with pytest.raises(ContractsRuleError, match="đã chốt"):
        service.create_occurrences(
            site_id=site_id, contract_id=contract.id, first_day=date(2026, 1, 1),
            last_day=date(2026, 1, 2), now=datetime(2025, 12, 1, tzinfo=UTC),
        )


def test_concurrent_party_confirmations_commit_both_sides_and_finalize_revision():
    repo, service, site_id, maker_id, _, contract, _, _ = populated()
    draft = service.create_settlement(
        site_id=site_id, contract_id=contract.id, period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 2), maker_id=maker_id,
    )
    service.submit_settlement(
        site_id=site_id, settlement_id=draft.settlement.id, submitted_by_id=uuid4(),
    )
    now = datetime(2026, 1, 3, tzinfo=UTC)
    outcomes = run_together(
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
    assert {row.side for row in final.confirmations} == {"customer", "provider"}
    assert {row.revision for row in final.confirmations} == {final.settlement.revision}


def test_concurrent_confirm_and_reopen_never_leave_two_current_versions():
    repo, service, site_id, maker_id, _, contract, _, _ = populated()
    draft = service.create_settlement(
        site_id=site_id, contract_id=contract.id, period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 2), maker_id=maker_id,
    )
    service.submit_settlement(
        site_id=site_id, settlement_id=draft.settlement.id, submitted_by_id=uuid4(),
    )
    outcomes = run_together(
        lambda: service.confirm_settlement(
            site_id=site_id, settlement_id=draft.settlement.id, side="customer", actor_id=uuid4(),
            decision="confirm", now=datetime(2026, 1, 3, tzinfo=UTC),
        ),
        lambda: service.reopen_settlement(
            site_id=site_id, settlement_id=draft.settlement.id, reviewer_id=uuid4(), reason="Concurrent review",
        ),
    )
    assert any(not isinstance(row, ContractsRuleError) and row.settlement.revision == 2 for row in outcomes)
    siblings = repo.list_settlements(site_id, contract.id)
    current = [row for row in siblings if row.state is not SettlementState.SUPERSEDED]
    assert len(current) == 1
    assert current[0].revision == 2 and current[0].state is SettlementState.DRAFT


def test_concurrent_creation_of_same_settlement_period_has_one_winner():
    repo, service, site_id, maker_id, _, contract, _, _ = populated()
    create = lambda: service.create_settlement(
        site_id=site_id, contract_id=contract.id, period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 2), maker_id=maker_id,
    )
    outcomes = run_together(create, create)
    assert sum(not isinstance(row, ContractsRuleError) for row in outcomes) == 1
    assert sum(isinstance(row, ContractsRuleError) for row in outcomes) == 1
    assert len(repo.list_settlements(site_id, contract.id)) == 1


def test_overlapping_settlement_periods_conflict_but_adjacent_and_superseded_do_not():
    repo, service, site_id, maker_id, _, contract, _, _ = populated()
    service.create_settlement(
        site_id=site_id, contract_id=contract.id, period_start=date(2026, 3, 1),
        period_end=date(2026, 3, 4), maker_id=maker_id,
    )
    with pytest.raises(ContractsRuleError, match="giao"):
        service.create_settlement(
            site_id=site_id, contract_id=contract.id, period_start=date(2026, 3, 2),
            period_end=date(2026, 3, 5), maker_id=maker_id,
        )
    adjacent = service.create_settlement(
        site_id=site_id, contract_id=contract.id, period_start=date(2026, 3, 5),
        period_end=date(2026, 3, 6), maker_id=maker_id,
    )
    old = service.create_settlement(
        site_id=site_id, contract_id=contract.id, period_start=date(2026, 3, 10),
        period_end=date(2026, 3, 12), maker_id=maker_id,
    )
    assert repo.put_settlement(
        site_id, replace(old.settlement, state=SettlementState.SUPERSEDED),
        expected_state=SettlementState.DRAFT, expected_revision=old.settlement.revision,
    )
    replacement = service.create_settlement(
        site_id=site_id, contract_id=contract.id, period_start=date(2026, 3, 11),
        period_end=date(2026, 3, 13), maker_id=maker_id,
    )
    assert adjacent.settlement.period_start == date(2026, 3, 5)
    assert replacement.settlement.period_start == date(2026, 3, 11)


def test_settlement_period_includes_last_day_stays_in_contract_and_cannot_submit_empty():
    repo, service, site_id, maker_id, _, contract, _, _ = populated()
    service.create_occurrences(
        site_id=site_id, contract_id=contract.id, first_day=date(2026, 1, 2),
        last_day=date(2026, 1, 2), now=datetime(2025, 12, 1, tzinfo=UTC),
    )
    last_day = service.create_settlement(
        site_id=site_id, contract_id=contract.id, period_start=date(2026, 1, 2),
        period_end=date(2026, 1, 2), maker_id=maker_id,
    )
    assert len(last_day.lines) == 1
    assert last_day.lines[0].occurrence_id == repo.list_occurrences(site_id, contract.id)[-1].id

    with pytest.raises(ContractsRuleError, match="thời hạn hợp đồng"):
        service.create_settlement(
            site_id=site_id, contract_id=contract.id, period_start=date(2025, 12, 31),
            period_end=date(2025, 12, 31), maker_id=maker_id,
        )
    with pytest.raises(ContractsRuleError, match="thời hạn hợp đồng"):
        service.create_settlement(
            site_id=site_id, contract_id=contract.id, period_start=date(2026, 12, 31),
            period_end=date(2027, 1, 1), maker_id=maker_id,
        )

    empty = service.create_settlement(
        site_id=site_id, contract_id=contract.id, period_start=date(2026, 1, 3),
        period_end=date(2026, 1, 3), maker_id=maker_id,
    )
    assert empty.lines == ()
    with pytest.raises(ContractsRuleError, match="không có dòng"):
        service.submit_settlement(
            site_id=site_id, settlement_id=empty.settlement.id, submitted_by_id=uuid4(),
        )


"""PostgreSQL cleaning scope, transaction and concurrency checks."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, time, timedelta
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import pytest
from psycopg.errors import ProgrammingError, QueryCanceled

from app.core.pg import DatabaseConflictError, DatabaseUnavailableError
from app.modules.cleaning.domain import Cadence, CleaningRuleError, OrderState, SlotSpec
from app.modules.cleaning.repository_pg import PgCleaningRepository
from app.modules.cleaning.service import (
    CleaningForbiddenError, CleaningNotFoundError, CleaningService, CleaningUnavailableError,
)


def _plan(service, site_id, zone_id, owner_id, *, days=2):
    return service.create_plan(
        site_id, zone_id, owner_id, Cadence("daily", (time(8, 0),), timedelta(hours=1)),
        date(2026, 6, 1), date(2026, 6, 1) + timedelta(days=days - 1),
    )


def test_every_site_scoped_cleaning_method_hides_foreign_rows(pg_cleaning_context):
    backend, repo, service, site_a, zone_a, version = pg_cleaning_context
    raw_repo = backend.repository
    site_b = uuid4()
    owner, reviewer, actor = uuid4(), uuid4(), uuid4()
    plan = _plan(service, site_a, zone_a, owner)
    service.approve_plan(site_a, plan.id, reviewer)
    service.publish_plan(site_a, plan.id, actor)
    scheduled_order = service.list_orders(site_a)[0]
    order = service.create_order(
        site_a, zone_a, "adhoc", SlotSpec(version.valid_from + timedelta(days=2),
        version.valid_from + timedelta(days=2, hours=1)), actor,
    )
    item = service.add_item(site_a, order.id, True)
    occurrence_id = uuid4()
    occurrence_order, _ = service.ensure_order_for_occurrence(
        site_a, version.id, occurrence_id, SlotSpec(version.valid_from + timedelta(days=3),
        version.valid_from + timedelta(days=3, hours=1)), actor,
    )

    assert repo.list_zone_versions(site_b, zone_a) == []
    assert repo.list_zone_versions_for_update(site_b, zone_a) == []
    assert repo.find_zone_version(site_b, version.id) is None
    assert repo.get_plan(site_b, plan.id) is None
    with repo.transaction():
        assert repo.get_plan_for_update(site_b, plan.id) is None
        assert repo.get_order_for_update(site_b, order.id) is None
        assert repo.get_item_for_update(site_b, order.id, item.id) is None
    assert repo.get_order(site_b, order.id) is None
    assert repo.list_orders(site_b) == []
    assert repo.find_order_by_slot(site_b, plan.id, scheduled_order.start_at) is None
    assert repo.list_orders_for_occurrences(site_b, [occurrence_id]) == []
    assert repo.list_items(site_b, order.id) == []
    assert repo.delete_order(site_b, occurrence_order.id) is False

    with pytest.raises(CleaningRuleError, match="cơ sở"):
        raw_repo.put_zone_versions(site_b, zone_a, [version])
    with pytest.raises(CleaningRuleError, match="cơ sở"):
        raw_repo.put_plan(site_b, plan)
    with pytest.raises(CleaningRuleError, match="cơ sở"):
        raw_repo.put_order(site_b, order)
    with pytest.raises(CleaningRuleError, match="thuộc phiếu"):
        raw_repo.put_item(site_b, item)
    with pytest.raises(CleaningRuleError, match="cơ sở"):
        raw_repo.insert_order_for_slot(site_b, scheduled_order)
    with pytest.raises(CleaningRuleError, match="cơ sở"):
        raw_repo.insert_order_for_occurrence(site_b, occurrence_order)
    with pytest.raises(CleaningRuleError, match="cơ sở"):
        raw_repo.insert_order_unplanned(site_b, order)

    # This compatibility lookup is used by the existing P05 provider, whose
    # interface has no site argument. The provider validates the returned site.
    assert repo.find_zone_version_any_site(version.id) == version


def test_postgres_unique_and_foreign_key_errors_are_business_errors(pg_cleaning_context):
    _backend, repo, service, site_id, zone_id, version = pg_cleaning_context
    actor = uuid4()
    slot = SlotSpec(version.valid_from + timedelta(days=2), version.valid_from + timedelta(days=2, hours=1))
    service.create_order(site_id, zone_id, "adhoc", slot, actor)
    with pytest.raises(CleaningRuleError, match="slot này đã có phiếu"):
        service.create_order(site_id, zone_id, "adhoc", slot, actor)

    from app.modules.cleaning.domain import Item

    invalid = Item(uuid4(), uuid4(), True, Decimal("0"))
    with pytest.raises(CleaningRuleError, match="tham chiếu") as error:
        repo.put_item(site_id, invalid)
    assert "foreign key" not in str(error.value).lower()
    assert "violates" not in str(error.value).lower()


def test_cleaning_domain_projection_round_trips_decimal_cadence_and_order_people(pg_cleaning_context):
    backend, repo, service, site_id, zone_id, version = pg_cleaning_context
    owner, approver, actor_a, actor_b = (uuid4() for _ in range(4))
    cadence = Cadence("weekly", (time(8, 0, 0, 123456),), timedelta(hours=1, microseconds=250), (0, 4))
    plan = service.create_plan(site_id, zone_id, owner, cadence, date(2026, 2, 1), date(2026, 3, 1),
                               frozenset({date(2026, 2, 9)}))
    service.approve_plan(site_id, plan.id, approver)
    assert repo.get_plan(site_id, plan.id) == service.repo.get_plan(site_id, plan.id)
    assert repo.get_plan(site_id, plan.id).cadence == cadence
    assert repo.get_plan(site_id, plan.id).exclusions == frozenset({date(2026, 2, 9)})

    slot = SlotSpec(version.valid_from + timedelta(days=2), version.valid_from + timedelta(days=2, hours=1))
    order = service.create_order(site_id, zone_id, "adhoc", slot, actor_a)
    service.assign(site_id, order.id, frozenset({actor_a, actor_b}))
    service.update_progress(site_id, order.id, service.add_item(site_id, order.id, True).id,
                            actor_a, 1, Decimal("0.25"))
    stored = repo.get_order(site_id, order.id)
    assert stored.assignees == frozenset({actor_a, actor_b})
    assert stored.workers == frozenset({actor_a})


def test_pg_error_mapping_keeps_conflicts_safe_and_transient_errors_at_503():
    with pytest.raises(CleaningRuleError, match="đã tồn tại"):
        PgCleaningRepository._raise_business_error(DatabaseConflictError("raw database detail"))
    with pytest.raises(CleaningUnavailableError) as timeout:
        PgCleaningRepository._raise_business_error(QueryCanceled("raw timeout detail"))
    assert timeout.value.retryable
    with pytest.raises(CleaningUnavailableError) as programming:
        PgCleaningRepository._raise_business_error(ProgrammingError("raw SQL detail"))
    assert not programming.value.retryable
    with pytest.raises(CleaningUnavailableError) as unavailable:
        PgCleaningRepository._raise_business_error(DatabaseUnavailableError(retryable=True))
    assert unavailable.value.retryable


def test_two_concurrent_plan_publishes_create_one_order_per_slot(pg_cleaning_context):
    backend, wrapped_repo, wrapped_service, site_id, zone_id, _version = pg_cleaning_context
    owner, approver, actor = uuid4(), uuid4(), uuid4()
    plan = _plan(wrapped_service, site_id, zone_id, owner, days=4)
    wrapped_service.approve_plan(site_id, plan.id, approver)
    backend.ensure_user(actor)
    service = CleaningService(backend.repository, lambda _site: "UTC")
    barrier = Barrier(2)

    def publish():
        barrier.wait(timeout=5)
        return service.publish_plan(site_id, plan.id, actor)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _index: publish(), range(2)))
    assert sum(result.created for result in results) == 4
    assert sum(result.skipped for result in results) == 4
    assert len(backend.repository.list_orders(site_id)) == 4


def test_two_concurrent_occurrence_ensures_return_one_new_and_same_order(pg_cleaning_context):
    backend, _wrapped_repo, _wrapped_service, site_id, zone_id, version = pg_cleaning_context
    occurrence_id, actor = uuid4(), uuid4()
    slot = SlotSpec(version.valid_from + timedelta(days=5), version.valid_from + timedelta(days=5, hours=1))
    backend.ensure_occurrence(site_id, occurrence_id, zone_id, slot.start_at, slot.due_at, actor)
    service = CleaningService(backend.repository, lambda _site: "UTC")
    barrier = Barrier(2)

    def ensure():
        barrier.wait(timeout=5)
        return service.ensure_order_for_occurrence(site_id, version.id, occurrence_id, slot, actor)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _index: ensure(), range(2)))
    assert sum(int(is_new) for _order, is_new in results) == 1
    assert results[0][0].id == results[1][0].id
    assert len(backend.repository.list_orders_for_occurrences(site_id, [occurrence_id])) == 1


def test_two_concurrent_handover_accepts_only_commit_once(pg_cleaning_context):
    backend, wrapped_repo, wrapped_service, site_id, zone_id, version = pg_cleaning_context
    actor, sender, receiver = uuid4(), uuid4(), uuid4()
    slot = SlotSpec(version.valid_from + timedelta(days=7), version.valid_from + timedelta(days=7, hours=1))
    order = wrapped_service.create_order(site_id, zone_id, "adhoc", slot, actor)
    wrapped_service.assign(site_id, order.id, frozenset({sender}))
    wrapped_service.propose_handover(site_id, order.id, receiver, True)
    backend.ensure_user(receiver)
    service = CleaningService(backend.repository, lambda _site: "UTC")
    barrier = Barrier(2)

    def accept():
        barrier.wait(timeout=5)
        try:
            return service.accept_handover(site_id, order.id, receiver)
        except CleaningForbiddenError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _index: accept(), range(2)))
    assert sum(value is not None for value in results) == 1
    final = backend.repository.get_order(site_id, order.id)
    assert final.assignees == frozenset({receiver}) and final.pending_receiver is None


def test_two_concurrent_plan_approvals_have_one_winner(pg_cleaning_context):
    backend, wrapped_repo, wrapped_service, site_id, zone_id, _version = pg_cleaning_context
    owner, approver_a, approver_b = uuid4(), uuid4(), uuid4()
    plan = _plan(wrapped_service, site_id, zone_id, owner)
    backend.ensure_user(approver_a)
    backend.ensure_user(approver_b)
    service = CleaningService(backend.repository, lambda _site: "UTC")
    barrier = Barrier(2)

    def approve(actor):
        barrier.wait(timeout=5)
        try:
            return service.approve_plan(site_id, plan.id, actor)
        except CleaningRuleError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(approve, (approver_a, approver_b)))
    assert sum(value is not None for value in results) == 1
    assert backend.repository.get_plan(site_id, plan.id).state.value == "approved"


def test_discard_and_assign_race_cannot_delete_a_started_order(pg_cleaning_context):
    backend, _wrapped_repo, wrapped_service, site_id, zone_id, version = pg_cleaning_context
    occurrence_id, actor, worker = uuid4(), uuid4(), uuid4()
    slot = SlotSpec(version.valid_from + timedelta(days=9), version.valid_from + timedelta(days=9, hours=1))
    backend.ensure_occurrence(site_id, occurrence_id, zone_id, slot.start_at, slot.due_at, actor)
    service = CleaningService(backend.repository, lambda _site: "UTC")
    order, is_new = service.ensure_order_for_occurrence(site_id, version.id, occurrence_id, slot, actor)
    assert is_new
    backend.ensure_user(worker)
    barrier = Barrier(2)

    def discard():
        barrier.wait(timeout=5)
        return service.discard_unstarted_occurrence_order(site_id, order.id)

    def assign():
        barrier.wait(timeout=5)
        try:
            service.assign(site_id, order.id, frozenset({worker}))
            return True
        except CleaningNotFoundError:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        removed = pool.submit(discard)
        started = pool.submit(assign)
        removed_result, started_result = removed.result(timeout=10), started.result(timeout=10)
    assert removed_result != started_result
    final = backend.repository.get_order(site_id, order.id)
    if removed_result:
        assert final is None and not started_result
    else:
        assert final is not None and final.state == OrderState.ASSIGNED and started_result


def test_multi_write_inspection_rolls_back_when_order_update_fails(pg_cleaning_context, monkeypatch):
    backend, repo, service, site_id, zone_id, version = pg_cleaning_context
    actor, worker, inspector = uuid4(), uuid4(), uuid4()
    slot = SlotSpec(version.valid_from + timedelta(days=11), version.valid_from + timedelta(days=11, hours=1))
    order = service.create_order(site_id, zone_id, "adhoc", slot, actor)
    item = service.add_item(site_id, order.id, True)
    service.assign(site_id, order.id, frozenset({worker}))
    service.update_progress(site_id, order.id, item.id, worker, 1, Decimal(1))
    service.request_inspection(site_id, order.id, worker)
    backend.ensure_user(inspector)

    real_put_order = repo.put_order

    def write_then_fail(owner_site, changed):
        real_put_order(owner_site, changed)
        raise RuntimeError("injected failure after child write")

    monkeypatch.setattr(repo, "put_order", write_then_fail)
    with pytest.raises(RuntimeError, match="injected failure"):
        service.inspect(site_id, order.id, inspector, False, frozenset({item.id}))
    monkeypatch.setattr(repo, "put_order", real_put_order)

    final = repo.get_order(site_id, order.id)
    final_item = repo.list_items(site_id, order.id)[0]
    assert final.state == OrderState.AWAITING_INSPECTION and final.inspection_id is None
    assert final_item.progress == Decimal(1) and not final_item.rework_open
    with backend.connect() as conn:
        count = conn.execute("select count(*) from clean.inspections where site_id=%s and order_id=%s",
                             (site_id, order.id)).fetchone()[0]
    assert count == 0

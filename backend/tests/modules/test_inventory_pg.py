"""PostgreSQL-specific inventory safety and transaction checks."""

from concurrent.futures import ThreadPoolExecutor, TimeoutError
from decimal import Decimal
from threading import Barrier, Event
from time import sleep
from uuid import uuid4

import pytest
from psycopg import IsolationLevel

from app.core.pg import DatabaseConstraintError
from app.modules.inventory.domain import DocumentKind, DocumentState, InventoryConflictError, InventoryRuleError, Transfer, Warehouse
from app.modules.inventory.service import InventoryService


def test_factory_reuses_transaction_connection_at_read_committed(pg_inventory_context):
    backend, *_ = pg_inventory_context
    with backend.connect.transaction() as transaction_connection:
        assert transaction_connection.isolation_level == IsolationLevel.READ_COMMITTED
        with backend.connect() as repository_connection:
            assert repository_connection is transaction_connection


def test_balance_check_rejects_negative_stock(pg_inventory_context):
    backend, _, _, site_id, _, warehouse, _, _, lot = pg_inventory_context
    with pytest.raises(DatabaseConstraintError, match="ràng buộc nghiệp vụ"):
        with backend.connect.transaction() as conn:
            conn.execute(
                "update stock.balances set on_hand = -1 where site_id = %s and warehouse_id = %s and lot_id = %s",
                (site_id, warehouse.id, lot.id),
            )


def test_unique_and_foreign_key_failures_become_business_errors(pg_inventory_context):
    backend, repo, _, _, _, warehouse, _, _, _ = pg_inventory_context
    with pytest.raises(InventoryConflictError, match="đã tồn tại"):
        repo.put_warehouse(Warehouse(uuid4(), warehouse.site_id, warehouse.code, "Duplicate warehouse"))

    with pytest.raises(InventoryRuleError, match="tham chiếu") as error:
        backend.repository.put_warehouse(Warehouse(uuid4(), uuid4(), "NO-SITE", "Missing site"))
    assert "foreign key" not in str(error.value).lower()


def test_two_concurrent_issues_cannot_overdraw_or_lose_an_update(pg_inventory_context):
    backend, repo, service, site_id, actor_id, warehouse, _, _, lot = pg_inventory_context
    drafts = [
        service.create_document(
            site_id=site_id,
            warehouse_id=warehouse.id,
            code=f"RACE-{uuid4().hex}",
            kind=DocumentKind.ISSUE,
            actor_id=actor_id,
            lot_id=lot.id,
            quantity=Decimal("2"),
            unit="unit",
        )
        for _ in range(8)
    ]
    original_get = backend.repository.get_balance_for_update

    def delayed_get(site, warehouse_id, lot_id):
        result = original_get(site, warehouse_id, lot_id)
        sleep(0.05)
        return result

    backend.repository.get_balance_for_update = delayed_get
    barrier = Barrier(len(drafts))

    def post(document_id):
        barrier.wait()
        try:
            service.post_document(site_id, document_id)
            return True
        except InventoryRuleError:
            return False

    with ThreadPoolExecutor(max_workers=len(drafts)) as workers:
        outcomes = list(workers.map(post, [draft.id for draft in drafts]))

    assert outcomes.count(True) == 5
    assert outcomes.count(False) == 3
    balance = repo.get_balance(site_id, warehouse.id, lot.id)
    assert balance.on_hand == Decimal("0.0000")
    assert balance.on_hand >= 0
    assert sum(document.state is DocumentState.POSTED for document in repo.list_documents(site_id)) == 5


def test_concurrent_transfer_receipts_only_add_destination_stock_once(pg_inventory_context):
    backend, repo, service, site_id, sender_id, source, destination, _, lot = pg_inventory_context
    transfer = service.create_transfer(
        site_id, source.id, destination.id, lot.id, Decimal("8"), actor_id=sender_id,
    )
    original_get = backend.repository.get_transfer_for_update

    def delayed_get(owner_site, transfer_id):
        result = original_get(owner_site, transfer_id)
        sleep(0.05)
        return result

    backend.repository.get_transfer_for_update = delayed_get
    barrier = Barrier(8)

    def receive(index):
        barrier.wait()
        try:
            service.receive_transfer(
                site_id, transfer.id, Decimal("8"), code=f"RACE-RCV-{index}-{uuid4().hex}",
                actor_id=uuid4(),
            )
            return True
        except InventoryRuleError:
            return False

    with ThreadPoolExecutor(max_workers=8) as workers:
        outcomes = list(workers.map(receive, range(8)))

    assert outcomes.count(True) == 1
    assert outcomes.count(False) == 7
    assert repo.get_balance(site_id, destination.id, lot.id).on_hand == Decimal("8.0000")
    assert repo.get_transfer(site_id, transfer.id).received == Decimal("8.0000")


def test_concurrent_count_approval_commits_one_adjustment(pg_inventory_context):
    backend, repo, service, site_id, maker_id, warehouse, _, _, lot = pg_inventory_context
    count = service.create_count(
        site_id=site_id, warehouse_id=warehouse.id, lot_id=lot.id,
        actual=Decimal("8"), counted_by=maker_id,
    )
    original_get = backend.repository.get_count_for_update

    def delayed_get(owner_site, count_id):
        result = original_get(owner_site, count_id)
        sleep(0.05)
        return result

    backend.repository.get_count_for_update = delayed_get
    barrier = Barrier(8)

    def approve(_index):
        barrier.wait()
        try:
            result = service.decide_count(
                site_id=site_id, count_id=count.id, reviewer_id=uuid4(), approve=True,
            )
            return result.state.value == "approved"
        except InventoryRuleError:
            return False

    with ThreadPoolExecutor(max_workers=8) as workers:
        outcomes = list(workers.map(approve, range(8)))

    assert outcomes.count(True) == 1
    assert outcomes.count(False) == 7
    assert repo.get_count(site_id, count.id).state.value == "approved"
    assert repo.get_balance(site_id, warehouse.id, lot.id).on_hand == Decimal("8.0000")
    adjustments = [d for d in repo.list_documents(site_id) if d.kind.value.startswith("adjustment")]
    assert len(adjustments) == 1


def test_read_repository_methods_do_not_take_mutation_locks(pg_inventory_context):
    backend, repo, service, site_id, actor_id, warehouse, destination, _, lot = pg_inventory_context
    receipt = service.create_document(
        site_id=site_id, warehouse_id=warehouse.id, code=f"READ-{uuid4().hex}",
        kind=DocumentKind.RECEIPT, actor_id=actor_id, lot_id=lot.id,
        quantity=Decimal("1"), unit="unit",
    )
    issue = service.create_document(
        site_id=site_id, warehouse_id=warehouse.id, code=f"READ-ISSUE-{uuid4().hex}",
        kind=DocumentKind.ISSUE, actor_id=actor_id, lot_id=lot.id,
        quantity=Decimal("1"), unit="unit",
    )
    service.post_document(site_id, issue.id)
    service.record_usage(
        site_id=site_id, issue_line_id=issue.lines[0].id, used=Decimal("1"),
        held=Decimal("0"), source="test", recorded_by=actor_id,
    )
    transfer = Transfer(uuid4(), warehouse.id, destination.id, lot.id, Decimal("1"),
                        state="in_transit", sender_id=actor_id, sender_confirmed_by_id=actor_id)
    repo.put_transfer(site_id, transfer)
    count = service.create_count(
        site_id=site_id, warehouse_id=warehouse.id, lot_id=lot.id,
        actual=Decimal("9"), counted_by=actor_id,
    )

    def assert_unblocked(locker, reader):
        ready = Event()

        def hold_lock():
            with backend.connect.transaction() as conn:
                locker(conn)
                ready.set()
                sleep(0.4)

        with ThreadPoolExecutor(max_workers=2) as workers:
            holder = workers.submit(hold_lock)
            assert ready.wait(timeout=2)
            read = workers.submit(reader)
            try:
                read.result(timeout=0.2)
            except TimeoutError:
                raise AssertionError("read method waited on a mutation lock") from None
            holder.result()

    assert_unblocked(
        lambda conn: conn.execute(
            "select id from stock.balances where site_id = %s and warehouse_id = %s and lot_id = %s for update",
            (site_id, warehouse.id, lot.id),
        ),
        lambda: repo.get_balance(site_id, warehouse.id, lot.id),
    )
    assert_unblocked(
        lambda conn: conn.execute(
            "select id from stock.documents where site_id = %s and id = %s for update", (site_id, receipt.id),
        ),
        lambda: repo.get_document(site_id, receipt.id),
    )
    assert_unblocked(
        lambda conn: conn.execute(
            "select id from stock.counts where site_id = %s and id = %s for update", (site_id, count.id),
        ),
        lambda: repo.get_count(site_id, count.id),
    )
    assert_unblocked(
        lambda conn: conn.execute("select id from stock.transfers where id = %s for update", (transfer.id,)),
        lambda: repo.get_transfer(site_id, transfer.id),
    )
    assert_unblocked(
        lambda conn: backend.repository._lock(conn, f"documents:{site_id}"),
        lambda: repo.list_documents(site_id),
    )
    assert_unblocked(
        lambda conn: backend.repository._lock(conn, f"consumption:{issue.lines[0].id}"),
        lambda: repo.list_consumptions(site_id, issue.lines[0].id),
    )


def test_repository_write_error_isolated_by_savepoint_inside_service_transaction(pg_inventory_context):
    backend, repo, _, site_id, _, warehouse, _, _, _ = pg_inventory_context
    with pytest.raises(InventoryConflictError):
        with backend.repository.transaction():
            repo.put_warehouse(Warehouse(uuid4(), site_id, warehouse.code, "Duplicate"))

    with backend.repository.transaction():
        with pytest.raises(InventoryConflictError):
            repo.put_warehouse(Warehouse(uuid4(), site_id, warehouse.code, "Duplicate"))
        accepted = Warehouse(uuid4(), site_id, f"SAVEPOINT-{uuid4().hex}", "After conflict")
        repo.put_warehouse(accepted)
        assert repo.get_warehouse(site_id, accepted.id) == accepted


def test_concurrent_create_document_same_code_returns_or_conflicts_without_broken_transaction(pg_inventory_context):
    backend, repo, service, site_id, actor_id, warehouse, _, _, lot = pg_inventory_context
    barrier = Barrier(2)
    code = f"IDEMPOTENT-{uuid4().hex}"

    def create():
        barrier.wait()
        try:
            return service.create_document(
                site_id=site_id, warehouse_id=warehouse.id, code=code, kind=DocumentKind.RECEIPT,
                actor_id=actor_id, lot_id=lot.id, quantity=Decimal("1"), unit="unit",
            )
        except InventoryConflictError:
            return None

    with ThreadPoolExecutor(max_workers=2) as workers:
        outcomes = list(workers.map(lambda _: create(), range(2)))

    assert any(outcome is not None for outcome in outcomes)
    assert len([d for d in repo.list_documents(site_id) if d.code == code]) == 1
    with backend.repository.transaction():
        after_conflict = Warehouse(uuid4(), site_id, f"AFTER-IDEMPOTENCY-{uuid4().hex}", "Transaction remains usable")
        repo.put_warehouse(after_conflict)
        assert repo.get_warehouse(site_id, after_conflict.id) == after_conflict


def test_failure_after_balance_write_rolls_back_document_posting(pg_inventory_context):
    _, repo, service, site_id, actor_id, warehouse, _, _, lot = pg_inventory_context
    draft = service.create_document(
        site_id=site_id,
        warehouse_id=warehouse.id,
        code=f"ROLLBACK-{uuid4().hex}",
        kind=DocumentKind.RECEIPT,
        actor_id=actor_id,
        lot_id=lot.id,
        quantity=Decimal("2"),
        unit="unit",
    )

    class FailsWhenPosting:
        def __getattr__(self, name):
            return getattr(repo, name)

        def transaction(self):
            return repo.transaction()

        def put_document(self, document):
            if document.state is DocumentState.POSTED:
                raise RuntimeError("injected failure after balance update")
            return repo.put_document(document)

    failing_service = InventoryService(FailsWhenPosting())
    with pytest.raises(RuntimeError, match="injected failure"):
        failing_service.post_document(site_id, draft.id)

    assert repo.get_balance(site_id, warehouse.id, lot.id).on_hand == Decimal("10.0000")
    assert repo.get_document(site_id, draft.id).state is DocumentState.DRAFT

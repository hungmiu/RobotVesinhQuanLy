"""PostgreSQL-specific inventory safety and transaction checks."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from time import sleep
from uuid import uuid4

import pytest
from psycopg import IsolationLevel

from app.core.pg import DatabaseConstraintError
from app.modules.inventory.domain import DocumentKind, DocumentState, InventoryConflictError, InventoryRuleError, Warehouse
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

    with ThreadPoolExecutor(max_workers=2) as workers:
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

    def delayed_get(transfer_id):
        result = original_get(transfer_id)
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

"""PostgreSQL-specific inventory safety and transaction checks."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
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
    _, repo, service, site_id, actor_id, warehouse, _, _, lot = pg_inventory_context
    drafts = [
        service.create_document(
            site_id=site_id,
            warehouse_id=warehouse.id,
            code=f"RACE-{uuid4().hex}",
            kind=DocumentKind.ISSUE,
            actor_id=actor_id,
            lot_id=lot.id,
            quantity=Decimal("7"),
            unit="unit",
        )
        for _ in range(2)
    ]

    def post(document_id):
        try:
            service.post_document(site_id, document_id)
            return True
        except InventoryRuleError:
            return False

    with ThreadPoolExecutor(max_workers=2) as workers:
        outcomes = list(workers.map(post, [draft.id for draft in drafts]))

    assert sorted(outcomes) == [False, True]
    balance = repo.get_balance(site_id, warehouse.id, lot.id)
    assert balance.on_hand == Decimal("3.0000")
    assert balance.on_hand >= 0
    assert sum(document.state is DocumentState.POSTED for document in repo.list_documents(site_id)) == 1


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

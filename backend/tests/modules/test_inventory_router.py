from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

from fastapi import HTTPException
import pytest

from app.modules.admin.domain import Grant, Role
from app.modules.inventory.domain import Balance, Lot, Material, Warehouse
from app.modules.inventory.repository import InMemoryInventoryRepository
from app.modules.inventory.router import (
    InventoryAccessContext,
    create_count,
    get_access_context,
    list_balances,
)
from app.modules.inventory.schemas import CountCreate
from app.modules.inventory.service import InventoryService


def configured_access(role: Role, permission_scopes: frozenset[str], *, explicit: frozenset[str] = frozenset()):
    repo = InMemoryInventoryRepository()
    site_id, user_id = uuid4(), uuid4()
    warehouse = Warehouse(uuid4(), site_id, "WH-01", "Main store")
    other_warehouse = Warehouse(uuid4(), site_id, "WH-02", "Second store")
    material = Material(uuid4(), uuid4(), "SOAP", "Liquid soap", "L", frozenset())
    lot = Lot(uuid4(), material.id, "LOT-1")
    repo.put_warehouse(warehouse)
    repo.put_warehouse(other_warehouse)
    repo.put_material(material)
    repo.put_lot(lot)
    repo.put_balance(Balance(site_id, warehouse.id, lot.id, Decimal("8"), Decimal("1"), Decimal("2")))
    now = datetime.now(timezone.utc)
    grant = Grant(
        user_id, site_id, role, now - timedelta(days=1), None, "active", 1,
        frozenset({("warehouse", warehouse.id)}), explicit, frozenset(),
    )
    context = InventoryAccessContext(user_id, site_id, [grant], now)
    return context, InventoryService(repo), warehouse, other_warehouse


def test_stock_read_obeys_warehouse_scope():
    context, service, warehouse, other = configured_access(Role.TK, frozenset({"06.post_ledger"}))
    positions = list_balances(warehouse_id=None, context=context, service=service)
    assert [row.warehouse_id for row in positions] == [warehouse.id]
    with pytest.raises(HTTPException) as error:
        list_balances(warehouse_id=other.id, context=context, service=service)
    assert error.value.status_code == 403


def test_usage_role_can_read_its_scoped_stock_without_post_permission():
    context, service, warehouse, _ = configured_access(Role.VH, frozenset({"06.report_usage"}))
    rows = list_balances(warehouse_id=None, context=context, service=service)
    assert [row.warehouse_id for row in rows] == [warehouse.id]


def test_write_requires_the_specific_stock_permission():
    context, service, warehouse, _ = configured_access(Role.VH, frozenset({"06.report_usage"}))
    with pytest.raises(HTTPException) as error:
        create_count(
            CountCreate(warehouse_id=warehouse.id, lot_id=uuid4(), actual=Decimal("1")),
            context=context, service=service,
        )
    assert error.value.status_code == 403


def test_missing_auth_integration_fails_closed():
    with pytest.raises(HTTPException) as error:
        get_access_context(SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace())))
    assert error.value.status_code == 503

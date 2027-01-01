from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest

from app.modules.inventory.domain import Balance, Conversion, InventoryRuleError, Lot, Material, Warehouse
from app.modules.inventory.repository import InMemoryInventoryRepository


def test_inmemory_repository_enforces_numeric_18_4_and_basic_stock_checks():
    repository = InMemoryInventoryRepository()
    site_id, org_id = uuid4(), uuid4()
    repository.bind_site_org(site_id, org_id)
    warehouse = Warehouse(uuid4(), site_id, "WH", "Main")
    material = Material(uuid4(), org_id, "MAT", "Item", "unit", frozenset())
    lot = Lot(uuid4(), material.id, "LOT")
    repository.put_warehouse(warehouse)
    repository.put_material(org_id, material)
    repository.put_lot(site_id, lot)

    with pytest.raises(InventoryRuleError, match=r"numeric\(18,4\)"):
        repository.put_balance(Balance(site_id, warehouse.id, lot.id, Decimal("1.00001")))
    with pytest.raises(InventoryRuleError, match=r"numeric\(18,4\)"):
        repository.put_conversion(
            site_id,
            Conversion(uuid4(), material.id, "case", Decimal("1.00001"), datetime.now(timezone.utc)),
        )
    with pytest.raises(InventoryRuleError, match="không được âm"):
        repository.put_minimum(site_id, warehouse.id, material.id, Decimal("-1"))


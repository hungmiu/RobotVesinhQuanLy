from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest

from app.modules.inventory.domain import (
    Balance,
    Consumption,
    Conversion,
    Count,
    DocumentKind,
    DocumentLine,
    DocumentState,
    InventoryRuleError,
    Lot,
    Material,
    Replenishment,
    StockDocument,
    Transfer,
    Warehouse,
)


@pytest.fixture
def scoped_inventory(inventory_backend, inventory_repo):
    backend, repo = inventory_backend, inventory_repo
    site_a, site_b, empty_site = uuid4(), uuid4(), uuid4()
    org_a, org_b, actor_a, actor_b = uuid4(), uuid4(), uuid4(), uuid4()
    backend.prepare_context(site_a, org_a, actor_a)
    backend.ensure_site(site_b, org_b)
    backend.ensure_site(empty_site, org_b)

    warehouse_a = Warehouse(uuid4(), site_a, f"A-{uuid4().hex}", "Site A warehouse")
    warehouse_b = Warehouse(uuid4(), site_b, f"B-{uuid4().hex}", "Site B warehouse")
    warehouse_b_destination = Warehouse(uuid4(), site_b, f"B2-{uuid4().hex}", "Site B destination")
    material_a = Material(uuid4(), org_a, f"A-{uuid4().hex}", "A item", "unit", frozenset())
    material_b = Material(uuid4(), org_b, f"B-{uuid4().hex}", "B item", "unit", frozenset())
    lot_a = Lot(uuid4(), material_a.id, f"A-{uuid4().hex}")
    lot_b = Lot(uuid4(), material_b.id, f"B-{uuid4().hex}")
    repo.put_warehouse(warehouse_a)
    repo.put_warehouse(warehouse_b)
    repo.put_warehouse(warehouse_b_destination)
    repo.put_material(org_a, material_a)
    repo.put_material(org_b, material_b)
    repo.put_lot(site_a, lot_a)
    repo.put_lot(site_b, lot_b)
    repo.put_balance(Balance(site_a, warehouse_a.id, lot_a.id, Decimal("10")))
    repo.put_minimum(site_a, warehouse_a.id, material_a.id, Decimal("2"))

    now = datetime.now(timezone.utc)
    conversion_a = Conversion(uuid4(), material_a.id, "case", Decimal("2"), now)
    conversion_b = Conversion(uuid4(), material_b.id, "case", Decimal("2"), now)
    repo.put_conversion(site_a, conversion_a)
    repo.put_conversion(site_b, conversion_b)

    issue_line_a = DocumentLine(uuid4(), lot_a.id, Decimal("1"), Decimal("1"), Decimal("1"))
    issue_a = StockDocument(
        uuid4(), site_a, warehouse_a.id, f"ISSUE-A-{uuid4().hex}", DocumentKind.ISSUE,
        DocumentState.POSTED, actor_a, (issue_line_a,), posted_at=now,
    )
    repo.put_document(issue_a)
    issue_line_b = DocumentLine(uuid4(), lot_b.id, Decimal("1"), Decimal("1"), Decimal("1"))
    issue_b = StockDocument(
        uuid4(), site_b, warehouse_b.id, f"ISSUE-B-{uuid4().hex}", DocumentKind.ISSUE,
        DocumentState.POSTED, actor_b, (issue_line_b,), posted_at=now,
    )
    repo.put_document(issue_b)

    transfer_a = Transfer(
        uuid4(), warehouse_a.id, Warehouse(uuid4(), site_a, f"A2-{uuid4().hex}", "A destination").id,
        lot_a.id, Decimal("1"), state="in_transit", sender_id=actor_a,
        sender_confirmed_by_id=actor_a,
    )
    transfer_destination_a = Warehouse(transfer_a.to_warehouse_id, site_a, f"A2-{uuid4().hex}", "A destination")
    repo.put_warehouse(transfer_destination_a)
    repo.put_transfer(site_a, transfer_a)
    count_a = Count(uuid4(), warehouse_a.id, lot_a.id, Decimal("10"), Decimal("9"), actor_a, 1)
    repo.put_count(site_a, count_a)
    consumption_a = Consumption(uuid4(), issue_line_a.id, Decimal("1"), Decimal("0"), Decimal("0"),
                                "manual", actor_a, now, "verified")
    repo.put_consumption(site_a, consumption_a)
    replenishment_a = Replenishment(uuid4(), site_a, warehouse_a.id, material_a.id, Decimal("3"), actor_a)
    repo.put_replenishment(replenishment_a)

    return locals()


@pytest.mark.parametrize(
    "method_name",
    [
        "get_balance",
        "get_balance_for_update",
        "list_balances",
        "get_minimum",
        "list_minimums",
        "get_warehouse",
        "list_warehouses",
        "get_material",
        "get_material_by_code",
        "get_lot",
        "list_lots",
        "list_conversions",
        "get_document",
        "get_document_for_update",
        "list_documents",
        "get_document_by_code",
        "get_transfer",
        "get_transfer_for_update",
        "list_consumptions",
        "get_count",
        "get_count_for_update",
        "list_counts",
        "list_replenishments",
    ],
)
def test_repository_reads_hide_site_a_ids_from_site_b(method_name, scoped_inventory):
    d = scoped_inventory
    calls = {
        "get_balance": lambda: d["repo"].get_balance(d["site_b"], d["warehouse_a"].id, d["lot_a"].id),
        "get_balance_for_update": lambda: d["repo"].get_balance_for_update(d["site_b"], d["warehouse_a"].id, d["lot_a"].id),
        "list_balances": lambda: d["repo"].list_balances(d["site_b"]),
        "get_minimum": lambda: d["repo"].get_minimum(d["site_b"], d["warehouse_a"].id, d["material_a"].id),
        "list_minimums": lambda: d["repo"].list_minimums(d["site_b"]),
        "get_warehouse": lambda: d["repo"].get_warehouse(d["site_b"], d["warehouse_a"].id),
        "list_warehouses": lambda: d["repo"].list_warehouses(d["empty_site"]),
        "get_material": lambda: d["repo"].get_material(d["site_b"], d["material_a"].id),
        "get_material_by_code": lambda: d["repo"].get_material_by_code(d["org_b"], d["material_a"].code),
        "get_lot": lambda: d["repo"].get_lot(d["site_b"], d["lot_a"].id),
        "list_lots": lambda: d["repo"].list_lots(d["site_b"], d["material_a"].id),
        "list_conversions": lambda: d["repo"].list_conversions(d["site_b"], d["material_a"].id, "case"),
        "get_document": lambda: d["repo"].get_document(d["site_b"], d["issue_a"].id),
        "get_document_for_update": lambda: d["repo"].get_document_for_update(d["site_b"], d["issue_a"].id),
        "list_documents": lambda: d["repo"].list_documents(d["site_b"]),
        "get_document_by_code": lambda: d["repo"].get_document_by_code(d["site_b"], d["issue_a"].code),
        "get_transfer": lambda: d["repo"].get_transfer(d["site_b"], d["transfer_a"].id),
        "get_transfer_for_update": lambda: d["repo"].get_transfer_for_update(d["site_b"], d["transfer_a"].id),
        "list_consumptions": lambda: d["repo"].list_consumptions(d["site_b"], d["issue_line_a"].id),
        "get_count": lambda: d["repo"].get_count(d["site_b"], d["count_a"].id),
        "get_count_for_update": lambda: d["repo"].get_count_for_update(d["site_b"], d["count_a"].id),
        "list_counts": lambda: d["repo"].list_counts(d["site_b"]),
        "list_replenishments": lambda: d["repo"].list_replenishments(d["site_b"]),
    }
    result = calls[method_name]()
    if method_name == "list_documents":
        assert all(document.site_id == d["site_b"] and document.id != d["issue_a"].id for document in result)
    else:
        assert result is None or result == []


@pytest.mark.parametrize(
    "method_name",
    [
        "put_warehouse",
        "put_material",
        "put_lot",
        "put_conversion",
        "put_balance",
        "put_minimum",
        "put_document",
        "put_transfer",
        "put_consumption",
        "put_count",
        "put_replenishment",
    ],
)
def test_repository_writes_cannot_move_site_a_ids_to_site_b(method_name, scoped_inventory):
    d = scoped_inventory
    repo = d["repo"]
    changed_document = StockDocument(
        d["issue_a"].id, d["site_b"], d["warehouse_b"].id, f"MOVED-{uuid4().hex}",
        DocumentKind.ISSUE, DocumentState.POSTED, d["actor_b"],
        (DocumentLine(uuid4(), d["lot_b"].id, Decimal("1"), Decimal("1"), Decimal("1")),),
    )
    changed_consumption = Consumption(
        d["consumption_a"].id, d["issue_line_b"].id, Decimal("1"), Decimal("0"), Decimal("0"),
        "manual", d["actor_b"], datetime.now(timezone.utc), "verified",
    )
    changed_count = Count(
        d["count_a"].id, d["warehouse_b"].id, d["lot_b"].id,
        Decimal("10"), Decimal("9"), d["actor_b"], 1,
    )
    changed_replenishment = Replenishment(
        d["replenishment_a"].id, d["site_b"], d["warehouse_b"].id, d["material_b"].id,
        Decimal("3"), d["actor_b"],
    )
    calls = {
        "put_warehouse": lambda: repo.put_warehouse(Warehouse(
            d["warehouse_a"].id, d["site_b"], f"MOVED-{uuid4().hex}", "Moved warehouse")),
        "put_material": lambda: repo.put_material(d["org_b"], Material(
            d["material_a"].id, d["org_b"], "MOVED", "Moved item", "unit", frozenset())),
        "put_lot": lambda: repo.put_lot(d["site_b"], Lot(
            d["lot_a"].id, d["material_b"].id, "MOVED")),
        "put_conversion": lambda: repo.put_conversion(d["site_b"], Conversion(
            d["conversion_a"].id, d["material_b"].id, "case", Decimal("3"), datetime.now(timezone.utc))),
        "put_balance": lambda: repo.put_balance(Balance(
            d["site_b"], d["warehouse_a"].id, d["lot_a"].id, Decimal("1"))),
        "put_minimum": lambda: repo.put_minimum(d["site_b"], d["warehouse_a"].id, d["material_a"].id, Decimal("1")),
        "put_document": lambda: repo.put_document(changed_document),
        "put_transfer": lambda: repo.put_transfer(d["site_b"], Transfer(
            d["transfer_a"].id, d["warehouse_b"].id, d["warehouse_b_destination"].id, d["lot_b"].id,
            Decimal("1"), state="in_transit", sender_id=d["actor_b"], sender_confirmed_by_id=d["actor_b"])),
        "put_consumption": lambda: repo.put_consumption(d["site_b"], changed_consumption),
        "put_count": lambda: repo.put_count(d["site_b"], changed_count),
        "put_replenishment": lambda: repo.put_replenishment(changed_replenishment),
    }
    with pytest.raises(InventoryRuleError):
        calls[method_name]()


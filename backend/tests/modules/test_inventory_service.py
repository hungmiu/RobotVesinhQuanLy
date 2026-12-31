from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest

from app.modules.inventory.domain import Balance, Conversion, DocumentKind, Lot, Material, Warehouse
from app.modules.inventory.repository import InMemoryInventoryRepository
from app.modules.inventory.service import InventoryConflictError, InventoryService


@pytest.fixture
def inventory():
    repo = InMemoryInventoryRepository()
    service = InventoryService(repo)
    site_id, org_id, user_id = uuid4(), uuid4(), uuid4()
    warehouse = Warehouse(uuid4(), site_id, "WH-01", "Main store")
    destination = Warehouse(uuid4(), site_id, "WH-02", "Field store")
    material = Material(uuid4(), org_id, "SOAP", "Liquid soap", "L", frozenset())
    lot = Lot(uuid4(), material.id, "LOT-A", None)
    repo.put_warehouse(warehouse)
    repo.put_warehouse(destination)
    repo.put_material(material)
    repo.put_lot(lot)
    repo.put_balance(Balance(site_id, warehouse.id, lot.id, Decimal("10"), Decimal("0"), Decimal("3")))
    repo.put_conversion(Conversion(uuid4(), material.id, "can-5l", Decimal("5"), datetime(2025, 1, 1, tzinfo=timezone.utc)))
    return repo, service, site_id, user_id, warehouse, destination, material, lot


def test_draft_does_not_change_stock_and_reposting_is_idempotent(inventory):
    repo, service, site, actor, warehouse, _, _, lot = inventory
    draft = service.create_document(
        site_id=site, warehouse_id=warehouse.id, code="IN-1", kind=DocumentKind.RECEIPT,
        actor_id=actor, lot_id=lot.id, quantity=Decimal("2"), unit="can-5l",
    )
    assert draft.lines[0].factor == Decimal("5")
    assert repo.get_balance(site, warehouse.id, lot.id).on_hand == Decimal("10")

    posted = service.post_document(site, draft.id, today=date(2026, 1, 1))
    again = service.post_document(site, draft.id, today=date(2026, 1, 1))
    assert posted.id == again.id
    assert repo.get_balance(site, warehouse.id, lot.id).on_hand == Decimal("20")


def test_issue_checks_available_quantity_not_just_on_hand(inventory):
    repo, service, site, actor, warehouse, _, _, lot = inventory
    draft = service.create_document(
        site_id=site, warehouse_id=warehouse.id, code="OUT-1", kind=DocumentKind.ISSUE,
        actor_id=actor, lot_id=lot.id, quantity=Decimal("2.1"), unit="can-5l",
    )
    with pytest.raises(ValueError, match="khả dụng"):
        service.post_document(site, draft.id, today=date(2026, 1, 1))
    assert repo.get_balance(site, warehouse.id, lot.id).on_hand == Decimal("10")


def test_transfer_decrements_source_and_only_increments_destination_on_receipt(inventory):
    repo, service, site, actor, warehouse, destination, _, lot = inventory
    transfer_id = uuid4()
    transfer = service.create_transfer(site, warehouse.id, destination.id, lot.id, Decimal("4"), transfer_id=transfer_id)
    assert service.create_transfer(site, warehouse.id, destination.id, lot.id, Decimal("4"), transfer_id=transfer_id) == transfer
    assert repo.get_balance(site, warehouse.id, lot.id).on_hand == Decimal("6")
    assert repo.get_balance(site, destination.id, lot.id) is None
    assert transfer.in_transit == Decimal("4")

    transfer = service.receive_transfer(site, transfer.id, Decimal("3"), code="RCV-1", actor_id=actor)
    assert repo.get_balance(site, destination.id, lot.id).on_hand == Decimal("3")
    assert transfer.in_transit == Decimal("1")
    assert service.receive_transfer(site, transfer.id, Decimal("3"), code="RCV-1", actor_id=actor) == transfer
    assert repo.get_balance(site, destination.id, lot.id).on_hand == Decimal("3")
    receipt = repo.get_document_by_code(site, "RCV-1")
    assert receipt.transfer_id == transfer.id


def test_return_and_usage_reconcile_issue_without_double_decrementing_stock(inventory):
    repo, service, site, actor, warehouse, _, _, lot = inventory
    issue = service.create_document(
        site_id=site, warehouse_id=warehouse.id, code="OUT-5", kind=DocumentKind.ISSUE,
        actor_id=actor, lot_id=lot.id, quantity=Decimal("1"), unit="can-5l",
    )
    service.post_document(site, issue.id, today=date(2026, 1, 1))
    line = issue.lines[0]
    returned = service.return_to_stock(
        site_id=site, warehouse_id=warehouse.id, code="RET-1", actor_id=actor,
        original_line_id=line.id, quantity=Decimal("2"),
    )
    assert returned.state == "posted"
    assert repo.get_balance(site, warehouse.id, lot.id).on_hand == Decimal("7")
    assert service.return_to_stock(
        site_id=site, warehouse_id=warehouse.id, code="RET-1", actor_id=actor,
        original_line_id=line.id, quantity=Decimal("2"),
    ) == returned
    assert repo.get_balance(site, warehouse.id, lot.id).on_hand == Decimal("7")

    usage = service.record_usage(
        site_id=site, issue_line_id=line.id, used=Decimal("3"), held=Decimal("0"),
        source="manual", recorded_by=actor,
    )
    assert usage.status == "verified"
    assert repo.get_balance(site, warehouse.id, lot.id).on_hand == Decimal("7")
    with pytest.raises(ValueError, match="còn có thể hoàn"):
        service.return_to_stock(
            site_id=site, warehouse_id=warehouse.id, code="RET-2", actor_id=actor,
            original_line_id=line.id, quantity=Decimal("1"),
        )


def test_count_approval_is_independent_and_replenishment_is_not_stock(inventory):
    repo, service, site, maker, warehouse, _, material, lot = inventory
    count = service.create_count(site_id=site, warehouse_id=warehouse.id, lot_id=lot.id,
                                 actual=Decimal("8"), counted_by=maker)
    with pytest.raises(ValueError, match="tự duyệt"):
        service.decide_count(site_id=site, count_id=count.id, reviewer_id=maker)
    approved = service.decide_count(site_id=site, count_id=count.id, reviewer_id=uuid4())
    assert approved.before == Decimal("10")
    assert approved.after == Decimal("8")
    adjustment = repo.get_document(site, approved.adjustment_id)
    assert adjustment.kind.value == "adjustment_out"
    assert adjustment.lines[0].base_quantity == Decimal("2")
    proposal = service.request_replenishment(
        site_id=site, warehouse_id=warehouse.id, material_id=material.id,
        quantity=Decimal("20"), maker_id=maker,
    )
    assert proposal.state == "pending"
    assert repo.get_balance(site, warehouse.id, lot.id).on_hand == Decimal("8")


def test_catalog_rejects_overlapping_conversion_period(inventory):
    _, service, _, _, _, _, material, _ = inventory
    with pytest.raises(InventoryConflictError, match="trùng"):
        service.add_conversion(Conversion(
            uuid4(), material.id, "can-5l", Decimal("4"),
            datetime(2026, 1, 1, tzinfo=timezone.utc),
        ))

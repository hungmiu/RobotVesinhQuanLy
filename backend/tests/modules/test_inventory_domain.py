from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest

from app.modules.inventory.domain import (
    Balance,
    Consumption,
    Count,
    CountState,
    DocumentKind,
    DocumentLine,
    DocumentState,
    InventoryRuleError,
    Lot,
    Material,
    StockDocument,
    Transfer,
    approve_count,
    apply_document,
    convert_quantity,
    receive_transfer,
    record_consumption,
    request_replenishment,
    ship_transfer,
)


def test_pack_conversion_uses_decimal_and_rejects_nonpositive_factor():
    assert convert_quantity(Decimal("2"), Decimal("5")) == Decimal("10")
    with pytest.raises(InventoryRuleError):
        convert_quantity(Decimal("1"), Decimal("0"))


def test_posted_issue_uses_base_unit_and_cannot_make_available_stock_negative():
    site_id, warehouse_id, lot_id, material_id = (uuid4() for _ in range(4))
    material = Material(material_id, uuid4(), "SOAP", "Liquid soap", "L", frozenset())
    lot = Lot(lot_id, material_id, "LOT-1", None)
    balance = Balance(site_id, warehouse_id, lot_id, Decimal("6"), Decimal("2"), Decimal("0"))
    issue = StockDocument(
        uuid4(), site_id, warehouse_id, "OUT-1", DocumentKind.ISSUE, DocumentState.DRAFT,
        uuid4(), [DocumentLine(uuid4(), lot_id, Decimal("1"), Decimal("5"), Decimal("5"))],
    )

    with pytest.raises(InventoryRuleError, match="khả dụng"):
        apply_document(balance, issue, material=material, lot=lot, today=date(2026, 1, 1))

    receipt = StockDocument(
        uuid4(), site_id, warehouse_id, "IN-1", DocumentKind.RECEIPT, DocumentState.DRAFT,
        uuid4(), [DocumentLine(uuid4(), lot_id, Decimal("2"), Decimal("5"), Decimal("10"))],
    )
    posted_balance, posted_document = apply_document(
        balance, receipt, material=material, lot=lot, today=date(2026, 1, 1)
    )
    assert posted_balance.on_hand == Decimal("16")
    assert posted_document.state is DocumentState.POSTED


def test_expired_lot_and_incompatible_robot_are_rejected_for_issue():
    site_id, warehouse_id, lot_id, material_id = (uuid4() for _ in range(4))
    material = Material(material_id, uuid4(), "FILTER", "Robot filter", "each", frozenset({"model-a"}))
    lot = Lot(lot_id, material_id, "LOT-1", date(2025, 12, 31))
    balance = Balance(site_id, warehouse_id, lot_id, Decimal("5"), Decimal("0"), Decimal("0"))
    issue = StockDocument(
        uuid4(), site_id, warehouse_id, "OUT-1", DocumentKind.ISSUE, DocumentState.DRAFT,
        uuid4(), [DocumentLine(uuid4(), lot_id, Decimal("1"), Decimal("1"), Decimal("1"))],
        robot_id=uuid4(), machine_type="model-b",
    )
    with pytest.raises(InventoryRuleError, match="hết hạn"):
        apply_document(balance, issue, material=material, lot=lot, today=date(2026, 1, 1))

    lot = Lot(lot_id, material_id, "LOT-1", None)
    with pytest.raises(InventoryRuleError, match="tương thích"):
        apply_document(balance, issue, material=material, lot=lot, today=date(2026, 1, 1))


def test_expired_lot_can_be_returned_to_stock():
    site_id, warehouse_id, lot_id, material_id = (uuid4() for _ in range(4))
    material = Material(material_id, uuid4(), "SOAP", "Liquid soap", "L", frozenset())
    lot = Lot(lot_id, material_id, "EXPIRED", date(2025, 12, 31))
    balance = Balance(site_id, warehouse_id, lot_id)
    returned = StockDocument(
        uuid4(), site_id, warehouse_id, "RET-1", DocumentKind.RETURN, DocumentState.DRAFT,
        uuid4(), [DocumentLine(uuid4(), lot_id, Decimal("2"), Decimal("1"), Decimal("2"))],
    )

    next_balance, posted = apply_document(
        balance, returned, material=material, lot=lot, today=date(2026, 1, 1)
    )

    assert next_balance.on_hand == Decimal("2")
    assert posted.state is DocumentState.POSTED


def test_document_line_rejects_base_quantity_with_more_than_four_decimal_places():
    with pytest.raises(InventoryRuleError, match="4 chữ số thập phân"):
        DocumentLine(
            uuid4(), uuid4(), Decimal("0.3333"), Decimal("3.3333"), Decimal("1.11098889")
        )


def test_transfer_keeps_in_transit_quantity_out_of_destination_until_receipt():
    site_id, from_id, to_id, lot_id = (uuid4() for _ in range(4))
    source = Balance(site_id, from_id, lot_id, Decimal("10"), Decimal("0"), Decimal("0"))
    destination = Balance(site_id, to_id, lot_id, Decimal("2"), Decimal("0"), Decimal("0"))
    transfer = Transfer(uuid4(), from_id, to_id, lot_id, Decimal("4"))
    source, transfer = ship_transfer(source, transfer)
    assert source.on_hand == Decimal("6")
    assert transfer.in_transit == Decimal("4")
    assert destination.on_hand == Decimal("2")

    destination, transfer = receive_transfer(destination, transfer, Decimal("3"))
    assert destination.on_hand == Decimal("5")
    assert transfer.received == Decimal("3")
    assert transfer.in_transit == Decimal("1")
    with pytest.raises(InventoryRuleError):
        receive_transfer(destination, transfer, Decimal("2"))


def test_consumption_stays_undetermined_without_measurement_and_does_not_adjust_stock():
    issue_id = uuid4()
    result = record_consumption(
        issue_id, issued=Decimal("5"), returned=Decimal("2"), used=None, held=None,
        source="manual", recorded_by=uuid4(),
    )
    assert result.status == "undetermined"
    measured = record_consumption(
        issue_id, issued=Decimal("5"), returned=Decimal("2"), used=Decimal("3"), held=Decimal("0"),
        source="manual", recorded_by=uuid4(),
    )
    assert measured.status == "verified"
    with pytest.raises(InventoryRuleError):
        record_consumption(
            issue_id, issued=Decimal("5"), returned=Decimal("2"), used=Decimal("4"), held=Decimal("0"),
            source="manual", recorded_by=uuid4(),
        )


def test_count_needs_independent_approval_and_replenishment_does_not_change_balance():
    site_id, warehouse_id, lot_id, maker_id, reviewer_id = (uuid4() for _ in range(5))
    balance = Balance(site_id, warehouse_id, lot_id, Decimal("8"), Decimal("0"), Decimal("5"))
    count = Count(uuid4(), warehouse_id, lot_id, balance.on_hand, Decimal("6"), maker_id, balance.version)
    with pytest.raises(InventoryRuleError, match="tự duyệt"):
        approve_count(balance, count, maker_id)

    adjusted, approved = approve_count(balance, count, reviewer_id)
    assert adjusted.on_hand == Decimal("6")
    assert approved.state is CountState.APPROVED
    assert approved.before == Decimal("8")
    assert approved.after == Decimal("6")

    proposal = request_replenishment(site_id, warehouse_id, uuid4(), Decimal("12"), maker_id)
    assert proposal.state == "pending"
    assert adjusted.on_hand == Decimal("6")


def test_returning_a_count_requires_a_reason_and_keeps_the_stock_book_unchanged():
    site_id, warehouse_id, lot_id, maker_id, reviewer_id = (uuid4() for _ in range(5))
    balance = Balance(site_id, warehouse_id, lot_id, Decimal("8"), Decimal("0"), Decimal("0"))
    count = Count(uuid4(), warehouse_id, lot_id, balance.on_hand, Decimal("6"), maker_id, balance.version)
    with pytest.raises(InventoryRuleError, match="phải có lý do"):
        approve_count(balance, count, reviewer_id, approve=False)
    unchanged, rejected = approve_count(balance, count, reviewer_id, approve=False, reason="Cần đếm lại")
    assert unchanged == balance
    assert rejected.state is CountState.REJECTED
    assert rejected.decision_reason == "Cần đếm lại"


def test_stale_count_can_be_rejected_without_approving_changed_stock():
    site_id, warehouse_id, lot_id, maker_id, reviewer_id = (uuid4() for _ in range(5))
    original = Balance(site_id, warehouse_id, lot_id, Decimal("8"), version=1)
    changed = Balance(site_id, warehouse_id, lot_id, Decimal("9"), version=2)
    count = Count(uuid4(), warehouse_id, lot_id, Decimal("8"), Decimal("6"), maker_id, 1)

    unchanged, rejected = approve_count(
        changed, count, reviewer_id, approve=False, reason="Số dư đã đổi, cần kiểm lại"
    )

    assert unchanged == changed
    assert rejected.state is CountState.REJECTED
    with pytest.raises(InventoryRuleError, match="số dư đã đổi"):
        approve_count(changed, count, reviewer_id, approve=True)

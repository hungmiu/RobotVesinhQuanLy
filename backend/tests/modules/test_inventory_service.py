from datetime import date, datetime, timezone
from decimal import Decimal
from contextlib import contextmanager
from uuid import uuid4

import pytest

from app.modules.inventory.domain import Balance, Conversion, DocumentKind, DocumentLine, DocumentState, Lot, Material, StockDocument, Warehouse
from app.modules.inventory.service import InventoryConflictError, InventoryService, InventoryUnavailableError, _atomic


@pytest.fixture
def inventory(inventory_backend, inventory_repo):
    repo = inventory_repo
    service = InventoryService(repo)
    site_id, org_id, user_id = uuid4(), uuid4(), uuid4()
    inventory_backend.prepare_context(site_id, org_id, user_id)
    warehouse = Warehouse(uuid4(), site_id, "WH-01", "Main store")
    destination = Warehouse(uuid4(), site_id, "WH-02", "Field store")
    material = Material(uuid4(), org_id, "SOAP", "Liquid soap", "L", frozenset())
    lot = Lot(uuid4(), material.id, "LOT-A", None)
    repo.put_warehouse(warehouse)
    repo.put_warehouse(destination)
    repo.put_material(org_id, material)
    repo.put_lot(site_id, lot)
    repo.put_balance(Balance(site_id, warehouse.id, lot.id, Decimal("10"), Decimal("0"), Decimal("3")))
    repo.put_conversion(site_id, Conversion(uuid4(), material.id, "can-5l", Decimal("5"), datetime(2025, 1, 1, tzinfo=timezone.utc)))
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


def test_document_and_line_order_matches_insert_order_inside_one_transaction(inventory):
    repo, _, site, actor, warehouse, _, _, lot = inventory
    expected = []
    with repo.transaction():
        for document_index in range(6):
            document_id = uuid4()
            lines = tuple(
                DocumentLine(uuid4(), lot.id, Decimal("1"), Decimal("1"), Decimal("1"))
                for _ in range(2)
            )
            document = StockDocument(
                document_id, site, warehouse.id, f"ORDER-{document_index}", DocumentKind.RECEIPT,
                DocumentState.DRAFT, actor, lines,
            )
            repo.put_document(document)
            expected.append((document.code, tuple(line.id for line in lines)))

    actual = [(document.code, tuple(line.id for line in document.lines)) for document in repo.list_documents(site)
              if document.code.startswith("ORDER-")]
    assert actual == expected


def test_issue_checks_available_quantity_not_just_on_hand(inventory):
    repo, service, site, actor, warehouse, _, _, lot = inventory
    draft = service.create_document(
        site_id=site, warehouse_id=warehouse.id, code="OUT-1", kind=DocumentKind.ISSUE,
        actor_id=actor, lot_id=lot.id, quantity=Decimal("2.1"), unit="can-5l",
    )
    with pytest.raises(ValueError, match="khả dụng"):
        service.post_document(site, draft.id, today=date(2026, 1, 1))
    assert repo.get_balance(site, warehouse.id, lot.id).on_hand == Decimal("10")


def test_compatible_robot_issue_uses_site_scoped_resources_lookup(inventory):
    repo, _, site, actor, warehouse, _, material, lot = inventory
    repo.put_material(material.org_id, Material(material.id, material.org_id, material.code, material.name, material.base_unit,
                                                frozenset({"scrubber"})))
    robot_id = uuid4()
    calls = []

    def lookup(site_id, requested_robot_id):
        calls.append((site_id, requested_robot_id))
        if site_id != site or requested_robot_id != robot_id:
            raise LookupError("robot outside site")
        return "scrubber"

    service = InventoryService(repo, robot_machine_type_lookup=lookup)
    draft = service.create_document(
        site_id=site, warehouse_id=warehouse.id, code="OUT-ROBOT", kind=DocumentKind.ISSUE,
        actor_id=actor, lot_id=lot.id, quantity=Decimal("1"), unit="L", robot_id=robot_id,
    )
    assert draft.machine_type == "scrubber"
    assert service.post_document(site, draft.id).state.value == "posted"
    assert calls == [(site, robot_id)]


def test_robot_type_lookup_rejects_robot_outside_site(inventory):
    repo, _, site, actor, warehouse, _, _, lot = inventory
    service = InventoryService(repo, robot_machine_type_lookup=lambda _site, _robot: (_ for _ in ()).throw(LookupError()))
    with pytest.raises(LookupError, match="robot trong cơ sở"):
        service.create_document(
            site_id=site, warehouse_id=warehouse.id, code="OUT-OUTSIDE", kind=DocumentKind.ISSUE,
            actor_id=actor, lot_id=lot.id, quantity=Decimal("1"), unit="L", robot_id=uuid4(),
        )


def test_transfer_decrements_source_and_only_increments_destination_on_receipt(inventory):
    repo, service, site, actor, warehouse, destination, _, lot = inventory
    transfer_id = uuid4()
    transfer = service.create_transfer(
        site, warehouse.id, destination.id, lot.id, Decimal("4"), actor_id=actor, transfer_id=transfer_id,
    )
    assert transfer.sender_id == actor
    assert transfer.sender_confirmed_by_id == actor
    assert service.create_transfer(
        site, warehouse.id, destination.id, lot.id, Decimal("4"), actor_id=actor, transfer_id=transfer_id,
    ) == transfer
    assert repo.get_balance(site, warehouse.id, lot.id).on_hand == Decimal("6")
    assert repo.get_balance(site, destination.id, lot.id) is None
    assert transfer.in_transit == Decimal("4")

    receiver = uuid4()
    transfer = service.receive_transfer(site, transfer.id, Decimal("3"), code="RCV-1", actor_id=receiver)
    assert repo.get_balance(site, destination.id, lot.id).on_hand == Decimal("3")
    assert transfer.in_transit == Decimal("1")
    assert transfer.receiver_confirmed_by_id == receiver
    assert service.receive_transfer(site, transfer.id, Decimal("3"), code="RCV-1", actor_id=receiver) == transfer
    assert repo.get_balance(site, destination.id, lot.id).on_hand == Decimal("3")
    receipt = repo.get_document_by_code(site, "RCV-1")
    assert receipt.transfer_id == transfer.id


def test_transfer_sender_cannot_receive_without_router(inventory):
    repo, service, site, sender, warehouse, destination, _, lot = inventory
    transfer = service.create_transfer(
        site, warehouse.id, destination.id, lot.id, Decimal("2"), actor_id=sender,
    )

    with pytest.raises(ValueError, match="không được tự xác nhận"):
        service.receive_transfer(site, transfer.id, Decimal("1"), code="RCV-SELF", actor_id=sender)

    assert repo.get_balance(site, destination.id, lot.id) is None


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
    assert usage.returned == Decimal("2")
    assert repo.get_balance(site, warehouse.id, lot.id).on_hand == Decimal("7")
    with pytest.raises(ValueError, match="còn có thể hoàn"):
        service.return_to_stock(
            site_id=site, warehouse_id=warehouse.id, code="RET-2", actor_id=actor,
            original_line_id=line.id, quantity=Decimal("1"),
        )


def test_latest_held_snapshot_caps_return_without_being_added_to_returned_quantity(inventory):
    repo, service, site, actor, warehouse, _, _, lot = inventory
    issue = service.create_document(
        site_id=site, warehouse_id=warehouse.id, code="OUT-HELD", kind=DocumentKind.ISSUE,
        actor_id=actor, lot_id=lot.id, quantity=Decimal("1"), unit="can-5l",
    )
    service.post_document(site, issue.id, today=date(2026, 1, 1))
    line = issue.lines[0]
    usage = service.record_usage(
        site_id=site, issue_line_id=line.id, used=Decimal("3"), held=Decimal("2"),
        source="manual", recorded_by=actor,
    )

    returned = service.return_to_stock(
        site_id=site, warehouse_id=warehouse.id, code="RET-HELD", actor_id=actor,
        original_line_id=line.id, quantity=Decimal("2"),
    )

    assert usage.status == "verified"
    assert returned.state == "posted"


def test_usage_reports_accumulate_used_but_replace_the_held_snapshot(inventory):
    _, service, site, actor, warehouse, _, _, lot = inventory
    issue = service.create_document(
        site_id=site, warehouse_id=warehouse.id, code="OUT-SNAP", kind=DocumentKind.ISSUE,
        actor_id=actor, lot_id=lot.id, quantity=Decimal("1"), unit="can-5l",
    )
    service.post_document(site, issue.id, today=date(2026, 1, 1))
    line = issue.lines[0]
    service.record_usage(
        site_id=site, issue_line_id=line.id, used=Decimal("2"), held=Decimal("3"),
        source="manual-1", recorded_by=actor,
    )

    latest = service.record_usage(
        site_id=site, issue_line_id=line.id, used=Decimal("3"), held=Decimal("2"),
        source="manual-2", recorded_by=actor,
    )

    assert latest.held == Decimal("2")
    assert latest.status == "discrepancy"


def test_latest_held_snapshot_is_a_hard_cap_for_returns(inventory):
    _, service, site, actor, warehouse, _, _, lot = inventory
    issue = service.create_document(
        site_id=site, warehouse_id=warehouse.id, code="OUT-HELD-CAP", kind=DocumentKind.ISSUE,
        actor_id=actor, lot_id=lot.id, quantity=Decimal("1"), unit="can-5l",
    )
    service.post_document(site, issue.id, today=date(2026, 1, 1))
    line = issue.lines[0]
    service.record_usage(
        site_id=site, issue_line_id=line.id, used=Decimal("1"), held=Decimal("3"),
        source="manual", recorded_by=actor,
    )

    with pytest.raises(ValueError, match="còn có thể hoàn"):
        service.return_to_stock(
            site_id=site, warehouse_id=warehouse.id, code="RET-HELD-CAP", actor_id=actor,
            original_line_id=line.id, quantity=Decimal("4"),
        )


def test_complete_latest_usage_replaces_earlier_undetermined_status(inventory):
    _, service, site, actor, warehouse, _, _, lot = inventory
    issue = service.create_document(
        site_id=site, warehouse_id=warehouse.id, code="OUT-UNDETERMINED", kind=DocumentKind.ISSUE,
        actor_id=actor, lot_id=lot.id, quantity=Decimal("1"), unit="can-5l",
    )
    service.post_document(site, issue.id, today=date(2026, 1, 1))
    line = issue.lines[0]
    first = service.record_usage(
        site_id=site, issue_line_id=line.id, used=None, held=None,
        source="manual-1", recorded_by=actor,
    )

    latest = service.record_usage(
        site_id=site, issue_line_id=line.id, used=Decimal("5"), held=Decimal("0"),
        source="manual-2", recorded_by=actor,
    )

    assert first.status == "undetermined"
    assert latest.status == "verified"


def test_stale_count_can_be_rejected_but_never_approved(inventory):
    repo, service, site, maker, warehouse, _, _, lot = inventory
    count = service.create_count(
        site_id=site, warehouse_id=warehouse.id, lot_id=lot.id,
        actual=Decimal("8"), counted_by=maker,
    )
    receipt = service.create_document(
        site_id=site, warehouse_id=warehouse.id, code="IN-CHANGED", kind=DocumentKind.RECEIPT,
        actor_id=uuid4(), lot_id=lot.id, quantity=Decimal("1"), unit="L",
    )
    service.post_document(site, receipt.id, today=date(2026, 1, 1))

    stale = service.decide_count(site_id=site, count_id=count.id, reviewer_id=uuid4(), approve=True)
    assert stale.state.value == "stale"
    assert repo.get_count(site, count.id).state.value == "stale"
    with pytest.raises(ValueError, match="cần đối chiếu lại"):
        service.decide_count(site_id=site, count_id=count.id, reviewer_id=uuid4(), approve=True)

    rejected = service.decide_count(
        site_id=site, count_id=count.id, reviewer_id=uuid4(), approve=False, reason="Đếm lại"
    )
    assert rejected.state.value == "rejected"


def test_expired_lot_stock_does_not_hide_grouped_low_stock_alert(inventory):
    repo, service, site, _, warehouse, _, material, lot = inventory
    valid_second = Lot(uuid4(), material.id, "LOT-VALID", date(2026, 2, 1))
    expired = Lot(uuid4(), material.id, "LOT-EXPIRED", date(2020, 1, 1))
    unused = Lot(uuid4(), material.id, "LOT-UNUSED", None)
    for new_lot in (valid_second, expired, unused):
        repo.put_lot(site, new_lot)
    repo.put_balance(Balance(site, warehouse.id, valid_second.id, Decimal("10"), version=4))
    repo.put_balance(Balance(site, warehouse.id, expired.id, Decimal("50"), version=8))
    balances_before = {(b.site_id, b.warehouse_id, b.lot_id): b for b in repo.list_balances(site)}

    minimum = service.set_minimum(
        site_id=site, warehouse_id=warehouse.id, material_id=material.id,
        minimum=Decimal("30"), today=date(2026, 1, 1),
    )

    alerts = service.list_low_stock_alerts(site, today=date(2026, 1, 1))
    assert minimum.available == Decimal("20")
    assert minimum.lot_count == 2
    assert minimum.low_stock is True
    assert len(alerts) == 1
    assert alerts[0].available == Decimal("20")
    assert alerts[0].lot_count == 2
    assert repo.get_minimum(site, warehouse.id, material.id) == Decimal("30")
    assert {(b.site_id, b.warehouse_id, b.lot_id): b for b in repo.list_balances(site)} == balances_before
    assert len(repo.list_balances(site)) == 3
    assert repo.get_balance(site, warehouse.id, lot.id).on_hand == Decimal("10")
    assert repo.get_balance(site, warehouse.id, lot.id).version == 1
    assert repo.get_balance(site, warehouse.id, valid_second.id).on_hand == Decimal("10")
    assert repo.get_balance(site, warehouse.id, valid_second.id).version == 4
    assert repo.get_balance(site, warehouse.id, expired.id).on_hand == Decimal("50")
    assert repo.get_balance(site, warehouse.id, expired.id).version == 8


def test_minimum_stock_is_set_by_warehouse_and_material_and_alerts_group_lots(inventory):
    repo, service, site, _, warehouse, _, material, lot = inventory
    second_lot = Lot(uuid4(), material.id, "LOT-B", None)
    repo.put_lot(site, second_lot)
    repo.put_balance(Balance(site, warehouse.id, second_lot.id, Decimal("2")))
    balances_before = {(b.site_id, b.warehouse_id, b.lot_id): b for b in repo.list_balances(site)}

    service.set_minimum(site_id=site, warehouse_id=warehouse.id, material_id=material.id,
                        minimum=Decimal("15"))

    first_balance = repo.get_balance(site, warehouse.id, lot.id)
    second_balance = repo.get_balance(site, warehouse.id, second_lot.id)
    alerts = service.list_low_stock_alerts(site)
    assert repo.get_minimum(site, warehouse.id, material.id) == Decimal("15")
    assert {(b.site_id, b.warehouse_id, b.lot_id): b for b in repo.list_balances(site)} == balances_before
    assert first_balance.minimum == Decimal("3")
    assert second_balance.minimum == Decimal("0")
    assert len(alerts) == 1
    assert alerts[0].warehouse_id == warehouse.id
    assert alerts[0].material_id == material.id
    assert alerts[0].available == Decimal("12")
    assert alerts[0].lot_count == 2
    positions = service.list_balances(site, warehouse.id)
    assert all(row.low_stock and row.balance.minimum == Decimal("15") for row in positions)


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
    _, service, site, _, _, _, material, _ = inventory
    with pytest.raises(InventoryConflictError, match="trùng"):
        service.add_conversion(site, Conversion(
            uuid4(), material.id, "can-5l", Decimal("4"),
            datetime(2026, 1, 1, tzinfo=timezone.utc),
        ))


@pytest.mark.parametrize(
    ("retryable", "always_fail", "expected_attempts"),
    [(True, False, 2), (True, True, 2), (False, True, 1)],
)
def test_atomic_retries_only_one_retryable_database_abort(retryable, always_fail, expected_attempts):
    class FlakyRepository:
        attempts = 0

        @contextmanager
        def transaction(self):
            yield

        def write(self):
            self.attempts += 1
            if always_fail or self.attempts == 1:
                raise InventoryUnavailableError("private database detail", retryable=retryable)
            return "saved"

    class Probe:
        def __init__(self):
            self.repository = FlakyRepository()

        @_atomic
        def save(self):
            return self.repository.write()

    probe = Probe()
    if always_fail:
        with pytest.raises(InventoryUnavailableError):
            probe.save()
    else:
        assert probe.save() == "saved"
    assert probe.repository.attempts == expected_attempts

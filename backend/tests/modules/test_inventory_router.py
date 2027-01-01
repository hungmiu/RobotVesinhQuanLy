from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError
import pytest

from app.modules.admin.domain import Grant, Role
from app.modules.inventory.domain import Balance, DocumentKind, Lot, Material, Warehouse
from app.modules.inventory.router import (
    InventoryAccessContext,
    create_count,
    create_consumption,
    create_return,
    create_transfer,
    decide_count,
    get_access_context,
    list_balances,
    list_low_stock_alerts,
    receive_transfer,
    set_material_minimum,
    _call,
)
from app.modules.inventory.schemas import (
    ConsumptionCreate,
    CountCreate,
    CountDecision,
    DocumentCreate,
    MinimumStockUpdate,
    ReturnCreate,
    TransferCreate,
    TransferReceiptCreate,
)
from app.modules.inventory.service import InventoryNotFoundError, InventoryService, InventoryUnavailableError


def configured_access(backend, repo, role: Role, permission_scopes: frozenset[str], *, explicit: frozenset[str] = frozenset()):
    site_id, user_id, org_id = uuid4(), uuid4(), uuid4()
    backend.prepare_context(site_id, org_id, user_id)
    warehouse = Warehouse(uuid4(), site_id, "WH-01", "Main store")
    other_warehouse = Warehouse(uuid4(), site_id, "WH-02", "Second store")
    material = Material(uuid4(), org_id, "SOAP", "Liquid soap", "L", frozenset())
    lot = Lot(uuid4(), material.id, "LOT-1")
    repo.put_warehouse(warehouse)
    repo.put_warehouse(other_warehouse)
    repo.put_material(org_id, material)
    repo.put_lot(site_id, lot)
    repo.put_balance(Balance(site_id, warehouse.id, lot.id, Decimal("8"), Decimal("1"), Decimal("2")))
    now = datetime.now(timezone.utc)
    grant = Grant(
        user_id, site_id, role, now - timedelta(days=1), None, "active", 1,
        frozenset({("warehouse", warehouse.id)}), explicit, frozenset(),
    )
    context = InventoryAccessContext(user_id, site_id, [grant], now, org_id)
    return context, InventoryService(repo), warehouse, other_warehouse


def test_stock_read_obeys_warehouse_scope(inventory_backend, inventory_repo):
    context, service, warehouse, other = configured_access(inventory_backend, inventory_repo, Role.TK, frozenset({"06.post_ledger"}))
    positions = list_balances(warehouse_id=None, context=context, service=service)
    assert [row.warehouse_id for row in positions] == [warehouse.id]
    with pytest.raises(HTTPException) as error:
        list_balances(warehouse_id=other.id, context=context, service=service)
    assert error.value.status_code == 403


def test_usage_role_can_read_its_scoped_stock_without_post_permission(inventory_backend, inventory_repo):
    context, service, warehouse, _ = configured_access(inventory_backend, inventory_repo, Role.VH, frozenset({"06.report_usage"}))
    rows = list_balances(warehouse_id=None, context=context, service=service)
    assert [row.warehouse_id for row in rows] == [warehouse.id]


def test_write_requires_the_specific_stock_permission(inventory_backend, inventory_repo):
    context, service, warehouse, _ = configured_access(inventory_backend, inventory_repo, Role.VH, frozenset({"06.report_usage"}))
    with pytest.raises(HTTPException) as error:
        create_count(
            CountCreate(warehouse_id=warehouse.id, lot_id=uuid4(), actual=Decimal("1")),
            context=context, service=service,
        )
    assert error.value.status_code == 403


def test_missing_auth_integration_fails_closed(inventory_backend):
    with pytest.raises(HTTPException) as error:
        get_access_context(SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace())))
    assert error.value.status_code == 503


def test_inventory_errors_map_to_404_409_and_safe_503():
    with pytest.raises(HTTPException) as missing:
        _call(lambda: (_ for _ in ()).throw(InventoryNotFoundError("missing row")))
    assert missing.value.status_code == 404

    with pytest.raises(HTTPException) as invalid:
        _call(lambda: (_ for _ in ()).throw(ValueError("invalid stock")))
    assert invalid.value.status_code == 409

    with pytest.raises(HTTPException) as unavailable:
        _call(lambda: (_ for _ in ()).throw(InventoryUnavailableError("password and SQL details", retryable=True)))
    assert unavailable.value.status_code == 503
    assert unavailable.value.headers == {"Retry-After": "1"}
    assert "password" not in unavailable.value.detail


def test_minimum_stock_write_requires_catalog_permission_and_groups_low_stock(inventory_backend, inventory_repo):
    context, service, warehouse, _ = configured_access(inventory_backend, inventory_repo, Role.QT, frozenset({"06.catalog"}))
    body = MinimumStockUpdate(warehouse_id=warehouse.id, minimum=Decimal("10"))

    result = set_material_minimum(
        service.repository.get_lot(context.site_id, service.repository.list_balances(context.site_id)[0].lot_id).material_id,
        body, context=context, service=service,
    )

    assert result.minimum == Decimal("10")
    assert result.available == Decimal("7")
    alerts = list_low_stock_alerts(warehouse_id=warehouse.id, context=context, service=service)
    assert len(alerts) == 1
    assert alerts[0].material_code == "SOAP"
    assert alerts[0].lot_count == 1

    reader, reader_service, reader_warehouse, _ = configured_access(
        inventory_backend, inventory_repo, Role.VH, frozenset({"06.report_usage"})
    )
    with pytest.raises(HTTPException) as denied:
        set_material_minimum(
            reader_service.repository.get_material_by_code(reader.org_id, "SOAP").id,
            MinimumStockUpdate(warehouse_id=reader_warehouse.id, minimum=Decimal("1")),
            context=reader, service=reader_service,
        )
    assert denied.value.status_code == 403


def test_count_approval_needs_explicit_conditional_grant_at_router(inventory_backend, inventory_repo):
    context, service, warehouse, _ = configured_access(inventory_backend, inventory_repo, Role.QL, frozenset({"06.approve_diff"}))
    maker_id = uuid4()
    count = service.create_count(
        site_id=context.site_id, warehouse_id=warehouse.id,
        lot_id=service.repository.list_balances(context.site_id)[0].lot_id,
        actual=Decimal("6"), counted_by=maker_id,
    )
    body = CountDecision(approve=True)

    with pytest.raises(HTTPException) as error:
        decide_count(count.id, body, context=context, service=service)
    assert error.value.status_code == 403

    grant = context.grants[0]
    context = InventoryAccessContext(context.user_id, context.site_id, [Grant(
        grant.user_id, grant.site_id, grant.role, grant.valid_from, grant.valid_to,
        grant.state, grant.policy_ver, grant.scopes, frozenset({"06.approve_diff"}), grant.denied,
    )], context.now, context.org_id)
    approved = decide_count(count.id, body, context=context, service=service)
    assert approved.state == "approved"


def test_count_creator_cannot_approve_through_router_even_with_explicit_grant(inventory_backend, inventory_repo):
    context, service, warehouse, _ = configured_access(
        inventory_backend, inventory_repo, Role.QL, frozenset({"06.approve_diff"}), explicit=frozenset({"06.approve_diff"})
    )
    lot_id = service.repository.list_balances(context.site_id)[0].lot_id
    count = service.create_count(
        site_id=context.site_id, warehouse_id=warehouse.id, lot_id=lot_id,
        actual=Decimal("6"), counted_by=context.user_id,
    )

    with pytest.raises(HTTPException) as error:
        decide_count(count.id, CountDecision(approve=True), context=context, service=service)

    assert error.value.status_code == 409
    assert "tự duyệt" in error.value.detail


def test_site_a_cannot_read_or_write_site_b_inventory(inventory_backend, inventory_repo):
    context, service, warehouse_a, _ = configured_access(inventory_backend, inventory_repo, Role.TK, frozenset({"06.post_ledger"}))
    repo = service.repository
    site_b = uuid4()
    warehouse_b = Warehouse(uuid4(), site_b, "WH-B", "Site B")
    existing_balance = repo.list_balances(context.site_id)[0]
    material_id = repo.get_lot(context.site_id, existing_balance.lot_id).material_id
    lot_b = Lot(uuid4(), material_id, "LOT-B")
    repo.put_warehouse(warehouse_b)
    repo.put_lot(site_b, lot_b)
    repo.put_balance(Balance(site_b, warehouse_b.id, lot_b.id, Decimal("12")))

    with pytest.raises(HTTPException) as read_error:
        list_balances(warehouse_id=warehouse_b.id, context=context, service=service)
    assert read_error.value.status_code == 403
    with pytest.raises(HTTPException) as write_error:
        create_count(
            CountCreate(warehouse_id=warehouse_b.id, lot_id=lot_b.id, actual=Decimal("1")),
            context=context, service=service,
        )
    assert write_error.value.status_code == 403

    grant = context.grants[0]
    sitewide_context = InventoryAccessContext(
        context.user_id, context.site_id,
        [Grant(grant.user_id, grant.site_id, grant.role, grant.valid_from, grant.valid_to,
               grant.state, grant.policy_ver, frozenset({("site", None)}), grant.explicit, grant.denied)],
        context.now, context.org_id,
    )
    assert list_balances(warehouse_id=warehouse_b.id, context=sitewide_context, service=service) == []
    with pytest.raises(HTTPException) as sitewide_write_error:
        create_count(
            CountCreate(warehouse_id=warehouse_b.id, lot_id=lot_b.id, actual=Decimal("1")),
            context=sitewide_context, service=service,
        )
    assert sitewide_write_error.value.status_code == 404


def test_partial_transfer_receipt_and_return_and_consumption_routes(inventory_backend, inventory_repo):
    context, service, source, destination = configured_access(inventory_backend, inventory_repo, Role.TK, frozenset({"06.post_ledger"}))
    repo = service.repository
    lot_id = repo.list_balances(context.site_id)[0].lot_id
    repo.put_balance(Balance(context.site_id, source.id, lot_id, Decimal("10")))
    transfer = create_transfer(
        TransferCreate(
            id=uuid4(), from_warehouse_id=source.id, to_warehouse_id=destination.id,
            lot_id=lot_id, quantity=Decimal("4"),
        ),
        context=context,
        service=service,
    )
    assert transfer.sender_id == context.user_id
    assert transfer.sender_confirmed_by_id == context.user_id

    sender_has_both = InventoryAccessContext(context.user_id, context.site_id, [Grant(
        context.user_id, context.site_id, Role.TK, context.now - timedelta(days=1), None, "active", 1,
        frozenset({("warehouse", source.id), ("warehouse", destination.id)}),
    )], context.now, context.org_id)
    with pytest.raises(HTTPException) as same_user_error:
        receive_transfer(
            transfer.id, TransferReceiptCreate(code="RCV-SAME", quantity=Decimal("2")),
            context=sender_has_both, service=service,
        )
    assert same_user_error.value.status_code == 409

    receiver_id = uuid4()
    receiver_context = InventoryAccessContext(receiver_id, context.site_id, [Grant(
        receiver_id, context.site_id, Role.TK, context.now - timedelta(days=1), None, "active", 1,
        frozenset({("warehouse", destination.id)}),
    )], context.now, context.org_id)

    partial = receive_transfer(
        transfer.id, TransferReceiptCreate(code="RCV-PART", quantity=Decimal("2")),
        context=receiver_context, service=service,
    )
    assert partial.received == Decimal("2")
    assert partial.in_transit == Decimal("2")
    assert partial.receiver_confirmed_by_id == receiver_id
    assert repo.get_balance(context.site_id, source.id, lot_id).on_hand == Decimal("6")
    assert repo.get_balance(context.site_id, destination.id, lot_id).on_hand == Decimal("2")

    material = repo.get_material(context.site_id, repo.get_lot(context.site_id, lot_id).material_id)
    recipient_id = uuid4()
    issue = service.create_document(
        site_id=context.site_id, warehouse_id=source.id, code="OUT-ROUTE", kind=DocumentKind.ISSUE,
        actor_id=uuid4(), lot_id=lot_id, quantity=Decimal("5"), unit=material.base_unit,
        recipient_id=recipient_id,
    )
    service.post_document(context.site_id, issue.id, today=date(2026, 1, 1))
    usage_context, _, _, _ = configured_access(inventory_backend, inventory_repo, Role.VH, frozenset({"06.report_usage"}))
    usage_context = InventoryAccessContext(recipient_id, context.site_id, [Grant(
        recipient_id, context.site_id, Role.VH,
        usage_context.now - timedelta(days=1), None, "active", 1,
        frozenset({("warehouse", source.id)}), frozenset(), frozenset(),
    )], usage_context.now, context.org_id)
    consumption = create_consumption(
        ConsumptionCreate(issue_line_id=issue.lines[0].id, used=Decimal("3"), held=Decimal("2"), source="manual"),
        context=usage_context, service=service,
    )
    assert consumption.status == "verified"
    returned = create_return(
        ReturnCreate(warehouse_id=source.id, code="RET-ROUTE", original_line_id=issue.lines[0].id,
                     quantity=Decimal("2")),
        context=context, service=service,
    )
    assert returned.state == "posted"


def test_consumption_reporter_must_be_issue_recipient_or_assigned_team_or_robot(inventory_backend, inventory_repo):
    owner_context, service, warehouse, _ = configured_access(inventory_backend, inventory_repo, Role.VH, frozenset({"06.report_usage"}))
    lot_id = service.repository.list_balances(owner_context.site_id)[0].lot_id
    material = service.repository.get_material(
        owner_context.site_id, service.repository.get_lot(owner_context.site_id, lot_id).material_id
    )
    issue = service.create_document(
        site_id=owner_context.site_id, warehouse_id=warehouse.id, code="OUT-OWNER", kind=DocumentKind.ISSUE,
        actor_id=uuid4(), lot_id=lot_id, quantity=Decimal("5"), unit=material.base_unit,
        recipient_id=uuid4(),
    )
    service.post_document(owner_context.site_id, issue.id, today=date(2026, 1, 1))

    with pytest.raises(HTTPException) as error:
        create_consumption(
            ConsumptionCreate(issue_line_id=issue.lines[0].id, used=Decimal("5"), held=Decimal("0"), source="manual"),
            context=owner_context, service=service,
        )
    assert error.value.status_code == 403

    supervisor_id = uuid4()
    supervisor = InventoryAccessContext(
        supervisor_id, owner_context.site_id,
        [Grant(
            supervisor_id, owner_context.site_id, Role.QL,
            owner_context.now - timedelta(days=1), None, "active", 1,
            frozenset({("warehouse", warehouse.id)}), frozenset({"06.approve_diff"}), frozenset(),
        )],
        owner_context.now, owner_context.org_id,
    )
    with pytest.raises(HTTPException) as supervisor_error:
        create_consumption(
            ConsumptionCreate(issue_line_id=issue.lines[0].id, used=Decimal("5"), held=Decimal("0"), source="supervised"),
            context=supervisor, service=service,
        )
    assert supervisor_error.value.status_code == 403


def test_ql_cannot_report_consumption_even_when_named_as_issue_recipient(inventory_backend, inventory_repo):
    stock_context, service, warehouse, _ = configured_access(inventory_backend, inventory_repo, Role.TK, frozenset({"06.post_ledger"}))
    repo = service.repository
    lot_id = repo.list_balances(stock_context.site_id)[0].lot_id
    material = repo.get_material(stock_context.site_id, repo.get_lot(stock_context.site_id, lot_id).material_id)
    manager_id = uuid4()
    issue = service.create_document(
        site_id=stock_context.site_id, warehouse_id=warehouse.id, code="OUT-QL", kind=DocumentKind.ISSUE,
        actor_id=uuid4(), lot_id=lot_id, quantity=Decimal("1"), unit=material.base_unit,
        recipient_id=manager_id,
    )
    service.post_document(stock_context.site_id, issue.id, today=date(2026, 1, 1))
    manager_grant = Grant(
        manager_id, stock_context.site_id, Role.QL,
        stock_context.now - timedelta(days=1), None, "active", 1,
        frozenset({("warehouse", warehouse.id)}), frozenset({"06.approve_diff"}), frozenset(),
    )
    manager = InventoryAccessContext(
        manager_id, stock_context.site_id, [manager_grant], stock_context.now, stock_context.org_id
    )

    with pytest.raises(HTTPException) as error:
        create_consumption(
            ConsumptionCreate(issue_line_id=issue.lines[0].id, used=Decimal("1"), held=Decimal("0"), source="manager"),
            context=manager, service=service,
        )
    assert error.value.status_code == 403


def test_consumption_allows_issue_team_member_and_technician_assigned_to_robot(inventory_backend, inventory_repo):
    stock_context, service, warehouse, _ = configured_access(inventory_backend, inventory_repo, Role.TK, frozenset({"06.post_ledger"}))
    repo = service.repository
    lot_id = repo.list_balances(stock_context.site_id)[0].lot_id
    material = repo.get_material(stock_context.site_id, repo.get_lot(stock_context.site_id, lot_id).material_id)
    team_id, robot_id = uuid4(), uuid4()
    team_issue = service.create_document(
        site_id=stock_context.site_id, warehouse_id=warehouse.id, code="OUT-TEAM", kind=DocumentKind.ISSUE,
        actor_id=uuid4(), lot_id=lot_id, quantity=Decimal("2"), unit=material.base_unit,
        team_id=team_id,
    )
    robot_issue = service.create_document(
        site_id=stock_context.site_id, warehouse_id=warehouse.id, code="OUT-ROBOT", kind=DocumentKind.ISSUE,
        actor_id=uuid4(), lot_id=lot_id, quantity=Decimal("2"), unit=material.base_unit,
        robot_id=robot_id,
    )
    service.post_document(stock_context.site_id, team_issue.id, today=date(2026, 1, 1))
    service.post_document(stock_context.site_id, robot_issue.id, today=date(2026, 1, 1))

    team_member_id = uuid4()
    team_grant = Grant(
        team_member_id, stock_context.site_id, Role.VS,
        stock_context.now - timedelta(days=1), None, "active", 1,
        frozenset({("warehouse", warehouse.id), ("team", team_id)}),
        frozenset({"06.report_usage"}), frozenset(),
    )
    team_member = InventoryAccessContext(team_member_id, stock_context.site_id, [team_grant], stock_context.now, stock_context.org_id)
    team_usage = create_consumption(
        ConsumptionCreate(issue_line_id=team_issue.lines[0].id, used=Decimal("1"), held=Decimal("1"), source="team"),
        context=team_member, service=service,
    )
    assert team_usage.status == "verified"

    technician_id = uuid4()
    technician_grant = Grant(
        technician_id, stock_context.site_id, Role.KT,
        stock_context.now - timedelta(days=1), None, "active", 1,
        frozenset({("warehouse", warehouse.id), ("robot", robot_id)}),
        frozenset({"06.record_replacement"}), frozenset(),
    )
    technician = InventoryAccessContext(technician_id, stock_context.site_id, [technician_grant], stock_context.now, stock_context.org_id)
    robot_usage = create_consumption(
        ConsumptionCreate(issue_line_id=robot_issue.lines[0].id, used=Decimal("1"), held=Decimal("1"), source="robot"),
        context=technician, service=service,
    )
    assert robot_usage.status == "verified"


def test_document_create_rejects_client_supplied_machine_type(inventory_backend):
    with pytest.raises(ValidationError, match="machine_type"):
        DocumentCreate(
            warehouse_id=uuid4(), code="OUT", kind=DocumentKind.ISSUE,
            lot_id=uuid4(), quantity=Decimal("1"), unit="each", machine_type="model-a",
        )


def test_foreign_org_material_is_not_available_to_inventory_context(inventory_backend, inventory_repo):
    context, service, _, _ = configured_access(inventory_backend, inventory_repo, Role.QT, frozenset({"06.catalog"}))
    foreign_material = Material(uuid4(), uuid4(), "FOREIGN", "Foreign item", "each", frozenset())
    service.repository.put_material(foreign_material.org_id, foreign_material)
    now = context.now
    grant = context.grants[0]
    context = InventoryAccessContext(context.user_id, context.site_id, [Grant(
        grant.user_id, grant.site_id, grant.role, grant.valid_from, grant.valid_to, grant.state,
        grant.policy_ver, frozenset({("site", None)}), grant.explicit, grant.denied,
    )], context.now, context.org_id)

    with pytest.raises(HTTPException) as error:
        from app.modules.inventory.router import create_conversion
        from app.modules.inventory.schemas import ConversionCreate

        create_conversion(
            foreign_material.id,
            ConversionCreate(pack="box", factor=Decimal("2"), valid_from=now),
            context=context, service=service,
        )
    assert error.value.status_code == 404

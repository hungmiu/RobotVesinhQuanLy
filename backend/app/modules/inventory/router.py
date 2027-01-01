"""FastAPI endpoints for inventory UC 06.01–06.05.

The application must provide an authenticated access-context provider and an
InventoryService on app.state. Until P07 wires those into main.py, this router
fails closed with 503 rather than accepting identity or role headers from clients.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Callable
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.modules.admin.domain import Grant, Role, is_allowed

from .domain import Conversion, Material, Lot
from .schemas import (
    BalanceRead,
    ConsumptionCreate,
    ConsumptionRead,
    ConversionCreate,
    ConversionRead,
    CountCreate,
    CountDecision,
    CountRead,
    DocumentCreate,
    DocumentRead,
    LowStockAlertRead,
    MaterialCreate,
    MaterialRead,
    LotCreate,
    LotRead,
    MinimumStockRead,
    MinimumStockUpdate,
    ReplenishmentCreate,
    ReplenishmentRead,
    ReturnCreate,
    TransferCreate,
    TransferRead,
    TransferReceiptCreate,
)
from .service import InventoryNotFoundError, InventoryService, InventoryUnavailableError


router = APIRouter(prefix="/api/inventory", tags=["inventory"])


@dataclass(frozen=True)
class InventoryAccessContext:
    user_id: UUID
    site_id: UUID
    grants: list[Grant]
    now: datetime
    org_id: UUID | None = None


def get_access_context(request: Request) -> InventoryAccessContext:
    provider: Callable[[Request], InventoryAccessContext] | None = getattr(
        request.app.state, "inventory_access_context_provider", None
    )
    if provider is None:
        raise HTTPException(status_code=503, detail="inventory auth context is not configured")
    return provider(request)


def get_inventory_service(request: Request) -> InventoryService:
    service = getattr(request.app.state, "inventory_service", None)
    if service is None:
        raise HTTPException(status_code=503, detail="inventory repository is not configured")
    return service


def _allowed(context: InventoryAccessContext, permission: str, warehouse_id: UUID | None = None) -> bool:
    resource = ("warehouse", warehouse_id) if warehouse_id is not None else None
    return is_allowed(context.grants, context.user_id, context.site_id, permission, context.now, resource)


def _allowed_for_roles(
    context: InventoryAccessContext,
    permission: str,
    resource_kind: str,
    resource_id: UUID,
    roles: frozenset[Role],
) -> bool:
    grants = [grant for grant in context.grants if grant.role in roles]
    return is_allowed(
        grants, context.user_id, context.site_id, permission, context.now, (resource_kind, resource_id)
    )


def _require(context: InventoryAccessContext, permission: str, warehouse_id: UUID | None = None) -> None:
    if not _allowed(context, permission, warehouse_id):
        raise HTTPException(status_code=403, detail="không có quyền thực hiện thao tác vật tư này")


def _require_org(context: InventoryAccessContext, org_id: UUID) -> None:
    if context.org_id is None:
        raise HTTPException(status_code=503, detail="inventory organization context is not configured")
    if context.org_id != org_id:
        raise HTTPException(status_code=404, detail="không tìm thấy vật tư trong tổ chức hiện tại")


def _require_any(context: InventoryAccessContext, permissions: tuple[str, ...], warehouse_id: UUID | None = None) -> None:
    if not any(_allowed(context, permission, warehouse_id) for permission in permissions):
        raise HTTPException(status_code=403, detail="không có quyền xem dữ liệu vật tư này")


def _has_scoped_permission(context: InventoryAccessContext, permissions: tuple[str, ...]) -> bool:
    for grant in context.grants:
        for scope_kind, scope_id in grant.scopes:
            if scope_kind == "warehouse" and scope_id is not None:
                if any(_allowed(context, permission, scope_id) for permission in permissions):
                    return True
    return False


def _call(operation):
    try:
        return operation()
    except InventoryNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InventoryUnavailableError:
        raise HTTPException(
            status_code=503,
            detail="dịch vụ vật tư tạm thời không khả dụng",
            headers={"Retry-After": "1"},
        ) from None
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/balances", response_model=list[BalanceRead])
def list_balances(
    warehouse_id: UUID | None = Query(default=None),
    context: InventoryAccessContext = Depends(get_access_context),
    service: InventoryService = Depends(get_inventory_service),
):
    positions = _call(lambda: service.list_balances(context.site_id, warehouse_id))
    permissions = (
        "06.post_ledger", "06.catalog", "06.approve_diff", "06.report_usage", "06.record_replacement"
    )
    if warehouse_id is not None:
        _require_any(context, permissions, warehouse_id)
    else:
        # A site-wide grant may see the complete list. Warehouse-only grants are
        # evaluated row-by-row so one permitted warehouse does not expose another.
        site_wide = any(_allowed(context, permission) for permission in permissions)
        if not site_wide:
            positions = [p for p in positions if any(_allowed(context, permission, p.balance.warehouse_id) for permission in permissions)]
            if not positions and not _has_scoped_permission(context, permissions):
                _require_any(context, permissions)
    return [
        BalanceRead(
            **p.balance.__dict__, available=p.balance.available,
            material_id=p.material_id,
            warehouse_code=p.warehouse_code, warehouse_name=p.warehouse_name,
            material_code=p.material_code, material_name=p.material_name, base_unit=p.base_unit,
            lot_code=p.lot_code, expires_on=p.expires_on, low_stock=p.low_stock,
        )
        for p in positions
    ]


@router.get("/alerts/low-stock", response_model=list[LowStockAlertRead])
def list_low_stock_alerts(
    warehouse_id: UUID | None = Query(default=None),
    context: InventoryAccessContext = Depends(get_access_context),
    service: InventoryService = Depends(get_inventory_service),
):
    alerts = _call(lambda: service.list_low_stock_alerts(context.site_id, warehouse_id))
    permissions = (
        "06.post_ledger", "06.catalog", "06.approve_diff", "06.report_usage", "06.record_replacement"
    )
    if warehouse_id is not None:
        _require_any(context, permissions, warehouse_id)
    else:
        site_wide = any(_allowed(context, permission) for permission in permissions)
        if not site_wide:
            alerts = [alert for alert in alerts if any(
                _allowed(context, permission, alert.warehouse_id) for permission in permissions
            )]
            if not alerts and not _has_scoped_permission(context, permissions):
                _require_any(context, permissions)
    return alerts


@router.post("/materials", response_model=MaterialRead, status_code=status.HTTP_201_CREATED)
def create_material(
    body: MaterialCreate,
    context: InventoryAccessContext = Depends(get_access_context),
    service: InventoryService = Depends(get_inventory_service),
):
    _require(context, "06.catalog")
    if context.org_id is None:
        raise HTTPException(status_code=503, detail="inventory organization context is not configured")
    material = Material(uuid4(), context.org_id, body.code, body.name, body.base_unit, body.compatible)
    return _call(lambda: service.add_material(material))


@router.post("/materials/{material_id}/conversions", response_model=ConversionRead, status_code=status.HTTP_201_CREATED)
def create_conversion(
    material_id: UUID,
    body: ConversionCreate,
    context: InventoryAccessContext = Depends(get_access_context),
    service: InventoryService = Depends(get_inventory_service),
):
    _require(context, "06.catalog")
    material_org_id = _call(lambda: service.material_org_id(context.site_id, material_id))
    _require_org(context, material_org_id)
    return _call(lambda: service.add_conversion(context.site_id,
        Conversion(uuid4(), material_id, body.pack, body.factor, body.valid_from, body.valid_to)
    ))


@router.put("/materials/{material_id}/minimum", response_model=MinimumStockRead)
def set_material_minimum(
    material_id: UUID,
    body: MinimumStockUpdate,
    context: InventoryAccessContext = Depends(get_access_context),
    service: InventoryService = Depends(get_inventory_service),
):
    _require(context, "06.catalog", body.warehouse_id)
    material_org_id = _call(lambda: service.material_org_id(context.site_id, material_id))
    _require_org(context, material_org_id)
    return _call(lambda: service.set_minimum(
        site_id=context.site_id, warehouse_id=body.warehouse_id,
        material_id=material_id, minimum=body.minimum,
    ))


@router.post("/lots", response_model=LotRead, status_code=status.HTTP_201_CREATED)
def create_lot(
    body: LotCreate,
    context: InventoryAccessContext = Depends(get_access_context),
    service: InventoryService = Depends(get_inventory_service),
):
    _require(context, "06.post_ledger")
    material_org_id = _call(lambda: service.material_org_id(context.site_id, body.material_id))
    _require_org(context, material_org_id)
    lot = Lot(uuid4(), body.material_id, body.code, body.expires_on)
    return _call(lambda: service.add_lot(context.site_id, lot))


@router.post("/documents", response_model=DocumentRead, status_code=status.HTTP_201_CREATED)
def create_document(
    body: DocumentCreate,
    context: InventoryAccessContext = Depends(get_access_context),
    service: InventoryService = Depends(get_inventory_service),
):
    _require(context, "06.post_ledger", body.warehouse_id)
    _require_org(context, _call(lambda: service.lot_org_id(context.site_id, body.lot_id)))
    return _call(lambda: service.create_document(
        site_id=context.site_id, warehouse_id=body.warehouse_id, code=body.code,
        kind=body.kind, actor_id=context.user_id, lot_id=body.lot_id, quantity=body.quantity,
        unit=body.unit, recipient_id=body.recipient_id, team_id=body.team_id, robot_id=body.robot_id,
    ))


@router.post("/documents/{document_id}/post", response_model=DocumentRead)
def post_document(
    document_id: UUID,
    context: InventoryAccessContext = Depends(get_access_context),
    service: InventoryService = Depends(get_inventory_service),
):
    document = _call(lambda: service.get_document(context.site_id, document_id))
    _require(context, "06.post_ledger", document.warehouse_id)
    return _call(lambda: service.post_document(context.site_id, document_id))


@router.post("/returns", response_model=DocumentRead, status_code=status.HTTP_201_CREATED)
def create_return(
    body: ReturnCreate,
    context: InventoryAccessContext = Depends(get_access_context),
    service: InventoryService = Depends(get_inventory_service),
):
    _require(context, "06.post_ledger", body.warehouse_id)
    return _call(lambda: service.return_to_stock(
        site_id=context.site_id, warehouse_id=body.warehouse_id, code=body.code,
        actor_id=context.user_id, original_line_id=body.original_line_id, quantity=body.quantity,
    ))


@router.post("/transfers", response_model=TransferRead, status_code=status.HTTP_201_CREATED)
def create_transfer(
    body: TransferCreate,
    context: InventoryAccessContext = Depends(get_access_context),
    service: InventoryService = Depends(get_inventory_service),
):
    _require(context, "06.post_ledger", body.from_warehouse_id)
    _require_org(context, _call(lambda: service.lot_org_id(context.site_id, body.lot_id)))
    return _call(lambda: service.create_transfer(
        context.site_id, body.from_warehouse_id, body.to_warehouse_id, body.lot_id, body.quantity,
        actor_id=context.user_id, transfer_id=body.id,
    ))


@router.post("/transfers/{transfer_id}/receipts", response_model=TransferRead)
def receive_transfer(
    transfer_id: UUID,
    body: TransferReceiptCreate,
    context: InventoryAccessContext = Depends(get_access_context),
    service: InventoryService = Depends(get_inventory_service),
):
    _, destination = _call(lambda: service.get_transfer_warehouses(context.site_id, transfer_id))
    _require(context, "06.post_ledger", destination)
    transfer = _call(lambda: service.receive_transfer(
        context.site_id, transfer_id, body.quantity, code=body.code, actor_id=context.user_id
    ))
    return transfer


@router.post("/consumptions", response_model=ConsumptionRead, status_code=status.HTTP_201_CREATED)
def create_consumption(
    body: ConsumptionCreate,
    context: InventoryAccessContext = Depends(get_access_context),
    service: InventoryService = Depends(get_inventory_service),
):
    warehouse_id = _call(lambda: service.issue_warehouse(context.site_id, body.issue_line_id))
    recipient_id = _call(lambda: service.issue_recipient(context.site_id, body.issue_line_id))
    team_id, robot_id = _call(lambda: service.issue_assignment(context.site_id, body.issue_line_id))
    can_report_at_warehouse = (
        _allowed(context, "06.report_usage", warehouse_id)
        or _allowed(context, "06.record_replacement", warehouse_id)
    )
    is_recipient = recipient_id == context.user_id and (
        _allowed_for_roles(context, "06.report_usage", "warehouse", warehouse_id, frozenset({Role.VH, Role.VS}))
        or _allowed_for_roles(context, "06.record_replacement", "warehouse", warehouse_id, frozenset({Role.KT}))
    )
    is_team_member = team_id is not None and all((
        _allowed_for_roles(context, "06.report_usage", "warehouse", warehouse_id, frozenset({Role.VH, Role.VS})),
        _allowed_for_roles(context, "06.report_usage", "team", team_id, frozenset({Role.VH, Role.VS})),
    ))
    is_assigned_technician = robot_id is not None and all((
        _allowed_for_roles(context, "06.record_replacement", "warehouse", warehouse_id, frozenset({Role.KT})),
        _allowed_for_roles(context, "06.record_replacement", "robot", robot_id, frozenset({Role.KT})),
    ))
    if not can_report_at_warehouse or not (is_recipient or is_team_member or is_assigned_technician):
        raise HTTPException(status_code=403, detail="chỉ người nhận, thành viên tổ hoặc kỹ thuật viên gắn máy được khai tiêu hao")
    return _call(lambda: service.record_usage(
        site_id=context.site_id, issue_line_id=body.issue_line_id, used=body.used,
        held=body.held, source=body.source, recorded_by=context.user_id,
    ))


@router.post("/counts", response_model=CountRead, status_code=status.HTTP_201_CREATED)
def create_count(
    body: CountCreate,
    context: InventoryAccessContext = Depends(get_access_context),
    service: InventoryService = Depends(get_inventory_service),
):
    _require(context, "06.post_ledger", body.warehouse_id)
    _require_org(context, _call(lambda: service.lot_org_id(context.site_id, body.lot_id)))
    return _call(lambda: service.create_count(
        site_id=context.site_id, warehouse_id=body.warehouse_id, lot_id=body.lot_id,
        actual=body.actual, counted_by=context.user_id,
    ))


@router.post("/counts/{count_id}/decision", response_model=CountRead)
def decide_count(
    count_id: UUID,
    body: CountDecision,
    context: InventoryAccessContext = Depends(get_access_context),
    service: InventoryService = Depends(get_inventory_service),
):
    warehouse_id = _call(lambda: service.count_warehouse(context.site_id, count_id))
    _require(context, "06.approve_diff", warehouse_id)
    return _call(lambda: service.decide_count(
        site_id=context.site_id, count_id=count_id, reviewer_id=context.user_id,
        approve=body.approve, reason=body.reason,
    ))


@router.get("/counts", response_model=list[CountRead])
def list_counts(
    context: InventoryAccessContext = Depends(get_access_context),
    service: InventoryService = Depends(get_inventory_service),
):
    rows = _call(lambda: service.list_counts(context.site_id))
    permissions = ("06.post_ledger", "06.approve_diff")
    if not any(_allowed(context, permission) for permission in permissions):
        rows = [row for row in rows if any(_allowed(context, permission, row.warehouse_id) for permission in permissions)]
        if not rows and not _has_scoped_permission(context, permissions):
            _require_any(context, permissions)
    return rows


@router.post("/replenishments", response_model=ReplenishmentRead, status_code=status.HTTP_201_CREATED)
def create_replenishment(
    body: ReplenishmentCreate,
    context: InventoryAccessContext = Depends(get_access_context),
    service: InventoryService = Depends(get_inventory_service),
):
    _require(context, "06.post_ledger", body.warehouse_id)
    _require_org(context, _call(lambda: service.material_org_id(context.site_id, body.material_id)))
    return _call(lambda: service.request_replenishment(
        site_id=context.site_id, warehouse_id=body.warehouse_id, material_id=body.material_id,
        quantity=body.quantity, maker_id=context.user_id,
    ))

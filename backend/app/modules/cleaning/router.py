"""FastAPI endpoints for cleaning UC 01.01-01.05.

Identity comes only from the app-provided access-context provider; without it (or
without the service) every route fails closed with 503.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.modules.admin.domain import Grant, is_allowed

from .domain import Cadence, CleaningRuleError, Order, OrderState, SlotSpec, ZoneVersion
from .schemas import (
    AssignBody, ComplaintCreate, HandoverBody, HandoverResult, InspectBody, ItemCreate, ItemRead, OrderCreate, OrderRead,
    PlanCreate, PlanRead, ProgressRead, ProgressUpdate, PublishRead, VerifyComplaint, ZoneVersionCreate,
    ZoneVersionRead,
)
from .service import CleaningForbiddenError, CleaningNotFoundError, CleaningService, CleaningUnavailableError

router = APIRouter(prefix="/api/cleaning", tags=["cleaning"])

# Quản lý/giám sát/hợp đồng xem mọi phiếu trong phạm vi; VH/VS chỉ phiếu được giao; KH chỉ kết quả đã đóng.
MANAGER_VIEW = ("01.approve_schedule", "01.confirm_task", "01.view_schedule")
VIEW_PERMISSIONS = MANAGER_VIEW + ("01.update_task", "01.view_result")
ZONE_VIEW_PERMISSIONS = MANAGER_VIEW + ("01.configure_zone",)


@dataclass(frozen=True)
class CleaningAccessContext:
    user_id: UUID
    site_id: UUID
    grants: list[Grant]
    now: datetime


def get_access_context(request: Request) -> CleaningAccessContext:
    provider: Callable[[Request], CleaningAccessContext] | None = getattr(
        request.app.state, "cleaning_access_context_provider", None)
    if provider is None:
        raise HTTPException(status_code=503, detail="cleaning auth context is not configured")
    return provider(request)


def get_service(request: Request) -> CleaningService:
    service = getattr(request.app.state, "cleaning_service", None)
    if service is None:
        raise HTTPException(status_code=503, detail="cleaning service is not configured")
    return service


def _require(ctx: CleaningAccessContext, *permissions: str, zone_id: UUID | None = None) -> None:
    resource = ("zone", zone_id) if zone_id is not None else None
    if not any(is_allowed(ctx.grants, ctx.user_id, ctx.site_id, p, ctx.now, resource) for p in permissions):
        raise HTTPException(status_code=403, detail="không có quyền thực hiện thao tác này")


def _call(operation):
    try:
        return operation()
    except CleaningUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except CleaningNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except CleaningForbiddenError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except CleaningRuleError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _can(ctx: CleaningAccessContext, permission: str, zone_id: UUID) -> bool:
    return is_allowed(ctx.grants, ctx.user_id, ctx.site_id, permission, ctx.now, ("zone", zone_id))


def _visible(ctx: CleaningAccessContext, o: Order) -> bool:
    if any(_can(ctx, p, o.zone_id) for p in MANAGER_VIEW):
        return True
    if _can(ctx, "01.update_task", o.zone_id) and ctx.user_id in o.assignees:
        return True
    # KH chưa xem được: Order chưa gắn khách hàng/hợp đồng (P05) nên không thể lọc kết quả của mình (fail closed).
    return False


def _order_read(o: Order, ctx: CleaningAccessContext | None = None) -> OrderRead:
    hide = ctx is not None and not any(_can(ctx, p, o.zone_id) for p in MANAGER_VIEW)         and ctx.user_id not in o.assignees  # KH không thấy danh tính người thực hiện
    return OrderRead(id=o.id, zone_id=o.zone_id, source=o.source, state=o.state.value, start_at=o.start_at,
                     due_at=o.due_at, plan_id=o.plan_id, assignees=[] if hide else sorted(o.assignees, key=str),
                     required_evidence=o.required_evidence, pending_receiver=None if hide else o.pending_receiver,
                     ver=o.ver)


def _order_for(ctx: CleaningAccessContext, service: CleaningService, order_id: UUID, *permissions: str) -> Order:
    """Load the order inside the caller's site, then check permission against ITS zone (not a client value)."""
    order = _call(lambda: service.get_order(ctx.site_id, order_id))
    _require(ctx, *permissions, zone_id=order.zone_id)
    if set(permissions) >= set(VIEW_PERMISSIONS) and not _visible(ctx, order):
        raise HTTPException(status_code=404, detail="không tìm thấy phiếu")  # không lộ phiếu ngoài phạm vi
    return order


@router.post("/zones/{zone_id}/versions", response_model=ZoneVersionRead, status_code=status.HTTP_201_CREATED)
def create_zone_version(zone_id: UUID, body: ZoneVersionCreate, ctx: CleaningAccessContext = Depends(get_access_context),
                        service: CleaningService = Depends(get_service)):
    _require(ctx, "01.configure_zone", zone_id=zone_id)

    def run():
        version = ZoneVersion(uuid4(), ctx.site_id, zone_id, body.name, body.area_m2, body.surface, body.valid_from,
                              body.valid_to, tuple(body.hours),
                              tuple(body.polygon) if body.polygon else None)
        service.add_zone_version(version)
        return version
    return _call(run)


@router.get("/zones/{zone_id}/versions", response_model=list[ZoneVersionRead])
def list_zone_versions(zone_id: UUID, ctx: CleaningAccessContext = Depends(get_access_context),
                       service: CleaningService = Depends(get_service)):
    _require(ctx, *ZONE_VIEW_PERMISSIONS, zone_id=zone_id)
    return service.zone_versions(ctx.site_id, zone_id)


@router.post("/plans", response_model=PlanRead, status_code=status.HTTP_201_CREATED)
def create_plan(body: PlanCreate, ctx: CleaningAccessContext = Depends(get_access_context),
                service: CleaningService = Depends(get_service)):
    _require(ctx, "01.approve_schedule", zone_id=body.zone_id)  # QL lập và phát hành (spec 01.02)
    try:
        cadence = Cadence(body.freq, tuple(body.times), timedelta(minutes=body.duration_minutes), tuple(body.weekdays))
    except CleaningRuleError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _call(lambda: service.create_plan(
        ctx.site_id, body.zone_id, ctx.user_id, cadence, body.first_day, body.last_day, frozenset(body.exclusions)))


def _plan_zone(service: CleaningService, ctx: CleaningAccessContext, plan_id: UUID) -> UUID:
    plan = service.repo.get_plan(ctx.site_id, plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="không tìm thấy kế hoạch")
    return plan.zone_id


@router.post("/plans/{plan_id}/approve", response_model=PlanRead)
def approve_plan(plan_id: UUID, ctx: CleaningAccessContext = Depends(get_access_context),
                 service: CleaningService = Depends(get_service)):
    _require(ctx, "01.approve_schedule", zone_id=_plan_zone(service, ctx, plan_id))
    return _call(lambda: service.approve_plan(ctx.site_id, plan_id, ctx.user_id))


@router.post("/plans/{plan_id}/publish", response_model=PublishRead)
def publish_plan(plan_id: UUID, ctx: CleaningAccessContext = Depends(get_access_context),
                 service: CleaningService = Depends(get_service)):
    _require(ctx, "01.approve_schedule", zone_id=_plan_zone(service, ctx, plan_id))
    return _call(lambda: service.publish_plan(ctx.site_id, plan_id, ctx.user_id))


@router.post("/orders", response_model=OrderRead, status_code=status.HTTP_201_CREATED)
def create_order(body: OrderCreate, ctx: CleaningAccessContext = Depends(get_access_context),
                 service: CleaningService = Depends(get_service)):
    _require(ctx, "01.approve_schedule", zone_id=body.zone_id)
    return _order_read(_call(lambda: service.create_order(
        ctx.site_id, body.zone_id, body.source, SlotSpec(body.start_at, body.due_at), ctx.user_id,
        body.required_evidence)))


@router.get("/orders", response_model=list[OrderRead])
def list_orders(ctx: CleaningAccessContext = Depends(get_access_context),
                service: CleaningService = Depends(get_service)):
    # Chỉ trả phiếu của vùng mà người dùng có quyền xem (grant theo vùng không lộ vùng khác).
    return [_order_read(o, ctx) for o in service.list_orders(ctx.site_id) if _visible(ctx, o)]


@router.get("/orders/{order_id}", response_model=OrderRead)
def get_order(order_id: UUID, ctx: CleaningAccessContext = Depends(get_access_context),
              service: CleaningService = Depends(get_service)):
    return _order_read(_order_for(ctx, service, order_id, *VIEW_PERMISSIONS), ctx)


@router.get("/orders/{order_id}/progress", response_model=ProgressRead)
def order_progress_view(order_id: UUID, ctx: CleaningAccessContext = Depends(get_access_context),
                        service: CleaningService = Depends(get_service)):
    _order_for(ctx, service, order_id, *VIEW_PERMISSIONS)
    return ProgressRead(order_id=order_id, progress=_call(lambda: service.progress(ctx.site_id, order_id)))


@router.get("/orders/{order_id}/items", response_model=list[ItemRead])
def list_items(order_id: UUID, ctx: CleaningAccessContext = Depends(get_access_context),
               service: CleaningService = Depends(get_service)):
    _order_for(ctx, service, order_id, *VIEW_PERMISSIONS)
    return _call(lambda: service.list_items(ctx.site_id, order_id))


@router.post("/orders/{order_id}/items", response_model=ItemRead, status_code=status.HTTP_201_CREATED)
def add_item(order_id: UUID, body: ItemCreate, ctx: CleaningAccessContext = Depends(get_access_context),
             service: CleaningService = Depends(get_service)):
    _order_for(ctx, service, order_id, "01.approve_schedule")
    return _call(lambda: service.add_item(ctx.site_id, order_id, body.mandatory))


@router.post("/orders/{order_id}/verify", response_model=OrderRead)
def verify_complaint(order_id: UUID, body: VerifyComplaint, ctx: CleaningAccessContext = Depends(get_access_context),
                     service: CleaningService = Depends(get_service)):
    _order_for(ctx, service, order_id, "01.approve_schedule")
    return _order_read(_call(lambda: service.verify_complaint(ctx.site_id, order_id, body.valid)))


@router.post("/orders/{order_id}/assign", response_model=OrderRead)
def assign(order_id: UUID, body: AssignBody, ctx: CleaningAccessContext = Depends(get_access_context),
           service: CleaningService = Depends(get_service)):
    _order_for(ctx, service, order_id, "01.approve_schedule")
    return _order_read(_call(lambda: service.assign(ctx.site_id, order_id, frozenset(body.assignees))))


@router.post("/orders/{order_id}/items/{item_id}/progress", response_model=ItemRead)
def update_progress(order_id: UUID, item_id: UUID, body: ProgressUpdate,
                    ctx: CleaningAccessContext = Depends(get_access_context),
                    service: CleaningService = Depends(get_service)):
    _order_for(ctx, service, order_id, "01.update_task")
    return _call(lambda: service.update_progress(ctx.site_id, order_id, item_id, ctx.user_id,
                                                 body.expected_ver, body.progress))


@router.post("/orders/{order_id}/items/{item_id}/evidence", response_model=ItemRead)
def add_evidence(order_id: UUID, item_id: UUID, ctx: CleaningAccessContext = Depends(get_access_context),
                 service: CleaningService = Depends(get_service)):
    _order_for(ctx, service, order_id, "01.update_task")
    return _call(lambda: service.add_evidence(ctx.site_id, order_id, item_id, ctx.user_id))


@router.post("/orders/{order_id}/request-inspection", response_model=OrderRead)
def request_inspection(order_id: UUID, ctx: CleaningAccessContext = Depends(get_access_context),
                       service: CleaningService = Depends(get_service)):
    _order_for(ctx, service, order_id, "01.update_task")
    return _order_read(_call(lambda: service.request_inspection(ctx.site_id, order_id, ctx.user_id)))


@router.post("/orders/{order_id}/inspect", response_model=OrderRead)
def inspect(order_id: UUID, body: InspectBody, ctx: CleaningAccessContext = Depends(get_access_context),
            service: CleaningService = Depends(get_service)):
    _order_for(ctx, service, order_id, "01.confirm_task")
    return _order_read(_call(lambda: service.inspect(ctx.site_id, order_id, ctx.user_id, body.accepted,
                                                     frozenset(body.rework_item_ids))))


@router.get("/handover", response_model=dict[str, list[OrderRead]])
def handover_summary(ctx: CleaningAccessContext = Depends(get_access_context),
                     service: CleaningService = Depends(get_service)):
    groups = service.handover_summary(ctx.site_id)
    return {g: [_order_read(o, ctx) for o in orders if _visible(ctx, o)] for g, orders in groups.items()}


def _receiver_eligible(request: Request, ctx: CleaningAccessContext, receiver_id: UUID | None, zone_id: UUID) -> bool:
    """Người nhận phải có grant còn hiệu lực làm việc tại vùng này (nguồn từ kho xác thực, không từ client)."""
    repo = getattr(request.app.state, "auth_repo", None)
    if repo is None or receiver_id is None:
        return False
    return is_allowed(repo.grants_for(receiver_id), receiver_id, ctx.site_id, "01.update_task", ctx.now,
                      ("zone", zone_id))


@router.post("/orders/{order_id}/handover", response_model=HandoverResult)
def hand_over(order_id: UUID, body: HandoverBody, request: Request,
              ctx: CleaningAccessContext = Depends(get_access_context),
              service: CleaningService = Depends(get_service)):
    current = _order_for(ctx, service, order_id, "01.approve_schedule")  # QL bàn giao (spec 01.05)
    eligible = _receiver_eligible(request, ctx, body.receiver_id, current.zone_id)
    order, proposed = _call(lambda: service.propose_handover(ctx.site_id, order_id, body.receiver_id, eligible))
    return HandoverResult(order=_order_read(order, ctx), pending=proposed, notify_manager=not proposed)


@router.post("/orders/{order_id}/handover/accept", response_model=OrderRead)
def accept_handover(order_id: UUID, ctx: CleaningAccessContext = Depends(get_access_context),
                    service: CleaningService = Depends(get_service)):
    order = _call(lambda: service.get_order(ctx.site_id, order_id))
    _require(ctx, "01.update_task", zone_id=order.zone_id)
    return _order_read(_call(lambda: service.accept_handover(ctx.site_id, order_id, ctx.user_id)), ctx)


@router.post("/complaints", response_model=OrderRead, status_code=status.HTTP_201_CREATED)
def submit_complaint(body: ComplaintCreate, ctx: CleaningAccessContext = Depends(get_access_context),
                     service: CleaningService = Depends(get_service)):
    """KH gửi phản ánh (01.03): thời điểm do máy chủ đặt; phiếu chờ QL xác minh."""
    _require(ctx, "01.submit_complaint", zone_id=body.zone_id)
    return _order_read(_call(lambda: service.create_order(
        ctx.site_id, body.zone_id, "complaint", SlotSpec(ctx.now, ctx.now + timedelta(hours=24)), ctx.user_id)), ctx)

"""Fail-closed site-scoped API for freshness and alerts (UC 03.03–03.04)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Callable
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.modules.admin.domain import Grant, is_allowed

from .schemas import (
    AlertAckRead, AlertRead, DashboardRead, FreshnessRead, IncidentActionCreate, IncidentActionRead,
    EmployeeDetailRead, FloorMapRead, IncidentCreate, IncidentRead, RobotDetailRead, SignalCreate,
    StaffLocationRead,
)
from .service import OperationsDependencyUnavailable, OperationsNotFoundError, OperationsService


router = APIRouter(prefix="/api/operations", tags=["operations"])


@dataclass(frozen=True)
class OperationsAccessContext:
    user_id: UUID
    site_id: UUID
    grants: list[Grant]
    now: datetime
    org_id: UUID | None = None


def get_access_context(request: Request) -> OperationsAccessContext:
    provider: Callable[[Request], OperationsAccessContext] | None = getattr(
        request.app.state, "operations_access_context_provider", None,
    )
    if provider is None:
        raise HTTPException(status_code=503, detail="operations auth context is not configured")
    return provider(request)


def get_operations_service(request: Request) -> OperationsService:
    service = getattr(request.app.state, "operations_service", None)
    if service is None:
        raise HTTPException(status_code=503, detail="operations repository is not configured")
    return service


def _allowed(context: OperationsAccessContext, permission: str, resource: tuple[str, UUID] | None = None) -> bool:
    return is_allowed(context.grants, context.user_id, context.site_id, permission, context.now, resource)


def _require_any(context: OperationsAccessContext, permissions: tuple[str, ...]) -> None:
    if not any(_allowed(context, permission) for permission in permissions):
        raise HTTPException(status_code=403, detail="không có quyền giám sát tại cơ sở này")


def _require_resource_any(
    context: OperationsAccessContext, permissions: tuple[str, ...], resource: tuple[str, UUID],
) -> None:
    if not any(_allowed(context, permission, resource) for permission in permissions):
        raise HTTPException(status_code=403, detail="không có quyền xem tài nguyên này tại cơ sở")


def _call(operation):
    try:
        return operation()
    except OperationsNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OperationsDependencyUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


READ_PERMISSIONS = (
    "03.view_progress", "03.inspect", "03.view_summary", "03.view_report", "03.handle_fault",
    "03.monitor_connection", "03.dispatch", "03.report_fault", "03.report_blocker",
)
ALERT_RECEIVE_PERMISSIONS = (
    "03.inspect", "03.handle_fault", "03.monitor_connection", "03.dispatch", "03.report_fault",
    "03.report_blocker",
)


@router.get("/freshness", response_model=list[FreshnessRead])
def check_freshness(
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    _require_any(context, READ_PERMISSIONS)
    return _call(lambda: service.check_freshness(context.site_id, now=context.now))


@router.get("/dashboard", response_model=DashboardRead)
def get_dashboard(
    floor_id: UUID | None = Query(default=None),
    day: date | None = Query(default=None),
    shift_id: UUID | None = Query(default=None),
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    _require_any(context, READ_PERMISSIONS)
    return _call(lambda: service.dashboard(
        context.site_id, now=context.now, floor_id=floor_id, day=day, shift_id=shift_id,
    ))


@router.get("/alerts", response_model=list[AlertRead])
def list_alerts(
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    _require_any(context, READ_PERMISSIONS)
    return service.list_alerts(context.site_id)


@router.post("/signals", response_model=AlertRead, status_code=status.HTTP_201_CREATED)
def publish_signal(
    body: SignalCreate,
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    _require_any(context, ("03.configure", "03.monitor_connection", "03.handle_fault", "03.report_fault", "03.report_blocker"))
    return _call(lambda: service.publish_signal(
        context.site_id, body.rule_id, event_key=body.event_key, fingerprint=body.fingerprint,
        summary=body.summary, source_id=body.source_id, at=context.now,
    ))


@router.post("/alerts/{alert_id}/ack", response_model=AlertAckRead)
def acknowledge_alert(
    alert_id: UUID,
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    _require_any(context, ALERT_RECEIVE_PERMISSIONS)
    result = _call(lambda: service.acknowledge_alert(context.site_id, alert_id, context.user_id, now=context.now))
    return AlertAckRead(**result.__dict__, received_at=context.now)


@router.get("/incidents", response_model=list[IncidentRead])
def list_incidents(
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    _require_any(context, READ_PERMISSIONS)
    return service.list_incidents(context.site_id)


@router.post("/incidents", response_model=IncidentRead, status_code=status.HTTP_201_CREATED)
def create_incident(
    body: IncidentCreate,
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    _require_any(context, ("03.dispatch",))
    return _call(lambda: service.create_incident(
        context.site_id, code=body.code, kind=body.kind, assignee_id=body.assignee_id,
        due_at=body.due_at, created_at=context.now,
        requires_confirmation=body.kind in {"cleaning", "hygiene"}, alert_id=body.alert_id,
        order_id=body.order_id, placement_id=body.placement_id,
    ))


@router.post("/incidents/{incident_id}/actions", response_model=IncidentActionRead)
def record_incident_action(
    incident_id: UUID,
    body: IncidentActionCreate,
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    _require_any(context, ("03.handle_fault", "03.report_fault", "03.report_blocker"))
    return _call(lambda: service.record_incident_action(
        context.site_id, incident_id, actor_id=context.user_id, action=body.action,
        note=body.note, file_id=body.file_id, at=context.now,
    ))


@router.post("/incidents/{incident_id}/confirm", response_model=IncidentRead)
def confirm_incident(
    incident_id: UUID,
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    _require_any(context, ("03.inspect",))
    return _call(lambda: service.confirm_incident(
        context.site_id, incident_id, confirmer_id=context.user_id, at=context.now,
    ))


@router.post("/incidents/{incident_id}/close", response_model=IncidentRead)
def close_incident(
    incident_id: UUID,
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    _require_any(context, ("03.dispatch",))
    return _call(lambda: service.close_incident(
        context.site_id, incident_id, actor_id=context.user_id, at=context.now,
    ))


@router.get("/robots/{robot_id}", response_model=RobotDetailRead)
def get_robot_detail(
    robot_id: UUID,
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    _require_resource_any(context, READ_PERMISSIONS, ("robot", robot_id))
    return _call(lambda: service.robot_detail(context.site_id, robot_id))


@router.get("/employees/{employee_id}", response_model=EmployeeDetailRead)
def get_employee_detail(
    employee_id: UUID,
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    _require_any(context, READ_PERMISSIONS)
    return _call(lambda: service.employee_detail(
        context.site_id, context.org_id, employee_id, now=context.now,
    ))


@router.get("/employees/{employee_id}/location", response_model=StaffLocationRead)
def get_employee_location(
    employee_id: UUID,
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    location = _call(lambda: service.employee_location(context.site_id, employee_id, now=context.now))
    if location is None:
        raise HTTPException(status_code=404, detail="không có vị trí nhân viên còn hiệu lực")
    resource = ("zone", location.zone_id) if location.zone_id is not None else ("floor", location.floor_id)
    _require_resource_any(context, READ_PERMISSIONS, resource)
    return location


@router.get("/map/floors/{floor_id}", response_model=FloorMapRead)
def get_floor_map(
    floor_id: UUID,
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    result = _call(lambda: service.floor_map(context.site_id, floor_id, at=context.now))
    floor_access = any(_allowed(context, permission) or _allowed(context, permission, ("floor", floor_id))
                       for permission in READ_PERMISSIONS)
    if floor_access:
        return result
    visible_zones = tuple(zone for zone in result.zones if any(
        _allowed(context, permission, ("zone", zone.zone_id)) for permission in READ_PERMISSIONS
    ))
    if not visible_zones:
        raise HTTPException(status_code=403, detail="không có quyền xem vùng thuộc tầng này")
    return result.__class__(
        result.site_id, result.floor_id, result.revision, result.calibrated, visible_zones,
        result.markers_available, result.markers_reason,
    )


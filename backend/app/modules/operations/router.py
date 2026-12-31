"""Fail-closed site-scoped API for freshness and alerts (UC 03.03–03.04)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Callable
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from app.modules.admin.domain import Grant, is_allowed

from .schemas import (
    AlertAckRead, AlertRead, DashboardRead, FreshnessRead, IncidentActionCreate, IncidentActionRead,
    CrossSiteOverviewRead, CrossSiteSiteSummaryRead, EmployeeDetailRead, FloorMapRead, IncidentCreate, IncidentRead,
    ReportCreate, ReportExportRead, ReportRead, RobotDetailRead, SignalCreate, StaffLocationRead,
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
    session_site_ids: frozenset[UUID] = frozenset()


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


def _allowed_at(
    context: OperationsAccessContext, site_id: UUID, permission: str,
    resource: tuple[str, UUID] | None = None,
) -> bool:
    return is_allowed(context.grants, context.user_id, site_id, permission, context.now, resource)


def _require_any(context: OperationsAccessContext, permissions: tuple[str, ...]) -> None:
    if not any(_allowed(context, permission) for permission in permissions):
        raise HTTPException(status_code=403, detail="không có quyền giám sát tại cơ sở này")


def _require_resource_any(
    context: OperationsAccessContext, permissions: tuple[str, ...], resource: tuple[str, UUID],
) -> None:
    if not any(_allowed(context, permission, resource) for permission in permissions):
        raise HTTPException(status_code=403, detail="không có quyền xem tài nguyên này tại cơ sở")


def _require_any_in_scopes(
    context: OperationsAccessContext, permissions: tuple[str, ...], scope_kinds: tuple[str, ...],
) -> bool:
    """Authorize before lookup; return whether access is site-wide.

    A scoped grant may proceed to lookup only so the exact resource scope can be
    checked afterward. Missing resources for such callers stay indistinguishable
    from resources outside their scope (403).
    """
    if any(_allowed(context, permission) for permission in permissions):
        return True
    for grant in context.grants:
        for scope_kind, scope_id in grant.scopes:
            if scope_kind in scope_kinds and scope_id is not None and any(
                _allowed(context, permission, (scope_kind, scope_id)) for permission in permissions
            ):
                return False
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
FRESHNESS_READ_PERMISSIONS = ("03.view_progress", "03.inspect", "03.monitor_connection")
ALERT_READ_ALL_PERMISSIONS = ("03.view_progress", "03.inspect", "03.handle_fault", "03.monitor_connection", "03.dispatch")
INCIDENT_READ_PERMISSIONS = ("03.dispatch", "03.inspect", "03.handle_fault")
MAP_READ_PERMISSIONS = ("03.view_progress", "03.inspect")
ROBOT_DETAIL_PERMISSIONS = ("03.view_progress", "03.inspect", "03.report_fault", "03.report_blocker")
ALERT_RECEIVE_PERMISSIONS = (
    "03.inspect", "03.handle_fault", "03.monitor_connection", "03.dispatch", "03.report_fault",
    "03.report_blocker",
)
REPORT_READ_PERMISSIONS = ("03.view_report", "03.view_summary", "03.inspect", "03.view_progress")


@router.get("/freshness", response_model=list[FreshnessRead])
def check_freshness(
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    _require_any(context, FRESHNESS_READ_PERMISSIONS)
    return _call(lambda: service.check_freshness(context.site_id, now=context.now))


@router.get("/dashboard", response_model=DashboardRead)
def get_dashboard(
    floor_id: UUID | None = Query(default=None),
    day: date | None = Query(default=None),
    shift_id: UUID | None = Query(default=None),
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    _require_any(context, tuple(p for p in READ_PERMISSIONS if p not in {"03.report_fault", "03.report_blocker"}))
    return _call(lambda: service.dashboard(
        context.site_id, now=context.now, floor_id=floor_id, day=day, shift_id=shift_id,
    ))


@router.get("/alerts", response_model=list[AlertRead])
def list_alerts(
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    _require_any(context, ALERT_READ_ALL_PERMISSIONS + ("03.report_fault", "03.report_blocker"))
    if any(_allowed(context, permission) for permission in ALERT_READ_ALL_PERMISSIONS):
        alerts = service.list_alerts(context.site_id)
    else:
        alerts = service.list_alerts_for_user(context.site_id, context.user_id)
    return [AlertRead(
        **alert.__dict__, ack_overdue=alert.state == "open" and alert.ack_due <= context.now,
    ) for alert in alerts]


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
    return AlertAckRead(
        **result.__dict__, received_at=context.now,
        ack_overdue=result.state == "open" and result.ack_due <= context.now,
    )


@router.get("/incidents", response_model=list[IncidentRead])
def list_incidents(
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    _require_any(context, INCIDENT_READ_PERMISSIONS)
    return service.list_incidents(context.site_id)


@router.post("/incidents", response_model=IncidentRead, status_code=status.HTTP_201_CREATED)
def create_incident(
    body: IncidentCreate,
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    _require_any(context, ("03.dispatch",))
    return _call(lambda: service.create_incident(
        context.site_id, code=body.code, kind=body.kind.value, assignee_id=body.assignee_id,
        due_at=body.due_at, created_at=context.now,
        alert_id=body.alert_id, order_id=body.order_id, placement_id=body.placement_id,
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
    _require_resource_any(context, ROBOT_DETAIL_PERMISSIONS, ("robot", robot_id))
    return _call(lambda: service.robot_detail(context.site_id, robot_id))


@router.get("/employees/{employee_id}", response_model=EmployeeDetailRead)
def get_employee_detail(
    employee_id: UUID,
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    _require_any(context, MAP_READ_PERMISSIONS)
    return _call(lambda: service.employee_detail(
        context.site_id, context.org_id, employee_id, now=context.now,
    ))


@router.get("/employees/{employee_id}/location", response_model=StaffLocationRead)
def get_employee_location(
    employee_id: UUID,
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    site_wide_access = _require_any_in_scopes(context, MAP_READ_PERMISSIONS, ("floor", "zone"))
    location = _call(lambda: service.employee_location(context.site_id, employee_id, now=context.now))
    if location is None:
        if not site_wide_access:
            raise HTTPException(status_code=403, detail="không có quyền xem vị trí này tại cơ sở")
        raise HTTPException(status_code=404, detail="không có vị trí nhân viên còn hiệu lực")
    resource = ("zone", location.zone_id) if location.zone_id is not None else ("floor", location.floor_id)
    _require_resource_any(context, MAP_READ_PERMISSIONS, resource)
    return location


@router.get("/map/floors/{floor_id}", response_model=FloorMapRead)
def get_floor_map(
    floor_id: UUID,
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    result = _call(lambda: service.floor_map(context.site_id, floor_id, at=context.now))
    floor_access = any(_allowed(context, permission) or _allowed(context, permission, ("floor", floor_id))
                       for permission in MAP_READ_PERMISSIONS)
    if floor_access:
        return result
    visible_zones = tuple(zone for zone in result.zones if any(
        _allowed(context, permission, ("zone", zone.zone_id)) for permission in MAP_READ_PERMISSIONS
    ))
    if not visible_zones:
        raise HTTPException(status_code=403, detail="không có quyền xem vùng thuộc tầng này")
    return result.__class__(
        result.site_id, result.floor_id, result.revision, result.calibrated, visible_zones,
        result.markers_available, result.markers_reason,
    )


@router.post("/reports/jobs", response_model=ReportRead, status_code=status.HTTP_201_CREATED)
def create_report(
    body: ReportCreate,
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    if (body.scope_kind is None) != (body.scope_id is None):
        raise HTTPException(status_code=422, detail="scope_kind và scope_id phải được truyền cùng nhau")
    if body.scope_kind is None:
        _require_any(context, REPORT_READ_PERMISSIONS)
    else:
        _require_resource_any(context, REPORT_READ_PERMISSIONS, (body.scope_kind, body.scope_id))
    return _call(lambda: service.create_report(
        context.site_id, context.user_id, from_day=body.from_day, to_day=body.to_day,
        as_of=context.now,
        scope=(body.scope_kind, body.scope_id) if body.scope_kind and body.scope_id else None,
    ))


@router.get("/reports/jobs/{report_id}", response_model=ReportRead)
def get_report(
    report_id: UUID,
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    report = _call(lambda: service.get_report(context.site_id, report_id))
    if report.scope_kind is None or report.scope_id is None:
        _require_any(context, REPORT_READ_PERMISSIONS)
    else:
        _require_resource_any(context, REPORT_READ_PERMISSIONS, (report.scope_kind, report.scope_id))
    return report


@router.post(
    "/reports/jobs/{report_id}/exports", response_model=ReportExportRead,
    status_code=status.HTTP_201_CREATED,
)
def export_report(
    report_id: UUID,
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    site_wide_access = _require_any_in_scopes(context, ("03.export_report",), ("floor", "zone", "robot"))
    try:
        report = service.get_report(context.site_id, report_id)
    except OperationsNotFoundError as exc:
        if not site_wide_access:
            raise HTTPException(status_code=403, detail="không có quyền xuất báo cáo này") from exc
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    # A report may be read without export rights. P07 must add this dedicated permission.
    if report.scope_kind is None or report.scope_id is None:
        _require_any(context, ("03.export_report",))
    else:
        _require_resource_any(context, ("03.export_report",), (report.scope_kind, report.scope_id))
    export = _call(lambda: service.export_report(
        context.site_id, report_id, context.user_id, at=context.now, format="csv",
    ))
    return ReportExportRead(
        id=export.id, job_id=export.job_id, format=export.format, requested_at=export.requested_at,
        content_url=f"/api/operations/reports/exports/{export.id}/content",
    )


@router.get("/reports/exports/{export_id}/content")
def get_report_export_content(
    export_id: UUID,
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    site_wide_access = _require_any_in_scopes(context, ("03.export_report",), ("floor", "zone", "robot"))
    try:
        export = service.get_report_export(context.site_id, export_id)
    except OperationsNotFoundError as exc:
        if not site_wide_access:
            raise HTTPException(status_code=403, detail="không có quyền tải báo cáo này") from exc
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    try:
        report = service.get_report(context.site_id, export.job_id)
    except OperationsNotFoundError as exc:
        if not site_wide_access:
            raise HTTPException(status_code=403, detail="không có quyền tải báo cáo này") from exc
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if report.scope_kind is None or report.scope_id is None:
        _require_any(context, ("03.export_report",))
    else:
        _require_resource_any(context, ("03.export_report",), (report.scope_kind, report.scope_id))
    return Response(
        export.content, media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="report-{report.id}.csv"'},
    )


@router.get("/overview/multisite", response_model=CrossSiteOverviewRead)
def get_multisite_overview(
    context: OperationsAccessContext = Depends(get_access_context),
    service: OperationsService = Depends(get_operations_service),
):
    session_sites = set(context.session_site_ids)
    visible_sites = tuple(sorted((site_id for site_id in session_sites if any(
        _allowed_at(context, site_id, permission)
        for permission in MAP_READ_PERMISSIONS + ("03.view_summary", "03.view_report")
    )), key=str))
    if not visible_sites:
        raise HTTPException(status_code=403, detail="không có cơ sở trong grant và phiên hiện tại")
    sites = _call(lambda: service.multisite_overview(visible_sites, now=context.now))
    metric_names = ("due", "open_alerts", "stale_sources", "low_stock", "faulty_robots")
    complete_sites = [row for row in sites if not row.missing_sources]
    totals = {
        name: (sum(value for row in complete_sites if (value := getattr(row, name)) is not None)
               if any(getattr(row, name) is not None for row in complete_sites) else None)
        for name in metric_names
    }
    coverage_by_metric = {
        name: sum(getattr(row, name) is not None for row in sites) for name in metric_names
    }
    return CrossSiteOverviewRead(
        sampled_at=context.now,
        assigned_site_count=len(visible_sites),
        complete_site_count=len(complete_sites),
        coverage_ratio=len(complete_sites) / len(visible_sites),
        totals=totals,
        coverage_by_metric=coverage_by_metric,
        sites=[CrossSiteSiteSummaryRead(
            site_id=row.site_id, sampled_at=row.sampled_at, due=row.due,
            open_alerts=row.open_alerts, stale_sources=row.stale_sources, low_stock=row.low_stock,
            faulty_robots=row.faulty_robots, missing_sources=list(row.missing_sources),
        ) for row in sites],
    )


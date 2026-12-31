"""Fail-closed site-scoped API for freshness and alerts (UC 03.03–03.04)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Callable
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.modules.admin.domain import Grant, is_allowed

from .schemas import AlertAckRead, AlertRead, FreshnessRead, SignalCreate
from .service import OperationsNotFoundError, OperationsService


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


def _call(operation):
    try:
        return operation()
    except OperationsNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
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


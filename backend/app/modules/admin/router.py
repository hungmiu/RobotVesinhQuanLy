"""API quản lý grant (UC 07.02, 07.06). Fail closed 503 khi chưa nối service/ngữ cảnh; định danh chỉ từ phiên máy chủ."""
from dataclasses import dataclass
from datetime import datetime
from typing import Callable
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from .domain import (AdminConflictError, AdminError, AdminForbiddenError, AdminInvalidError, AdminNotFoundError,
                     AdminUnavailableError, Grant, is_allowed)
from .schemas import DecisionIn, GrantCreate, GrantRead
from .service import AdminService

router = APIRouter(prefix="/api/admin", tags=["admin"])


@dataclass(frozen=True)
class AdminAccessContext:
    user_id: UUID
    site_id: UUID
    grants: list[Grant]
    now: datetime
    org_id: UUID | None = None


def get_context(request: Request) -> AdminAccessContext:
    provider: Callable[[Request], AdminAccessContext] | None = getattr(
        request.app.state, "admin_access_context_provider", None)
    if provider is None:
        raise HTTPException(status_code=503, detail="admin auth context is not configured")
    return provider(request)


def get_service(request: Request) -> AdminService:
    service = getattr(request.app.state, "admin_service", None)
    if service is None:
        raise HTTPException(status_code=503, detail="admin service is not configured")
    return service


def _require(ctx: AdminAccessContext, *permissions: str) -> None:
    if not any(is_allowed(ctx.grants, ctx.user_id, ctx.site_id, p, ctx.now) for p in permissions):
        raise HTTPException(status_code=403, detail="không có quyền quản lý phân quyền")


def _call(operation):
    try:
        return operation()
    except AdminNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AdminForbiddenError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except AdminConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except AdminInvalidError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except AdminUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc),
                            headers={"Retry-After": "5"} if exc.retryable else None) from exc
    except AdminError as exc:  # lỗi admin chưa phân loại: fail closed, không lộ chi tiết
        raise HTTPException(status_code=500, detail="lỗi phân quyền") from exc


@router.post("/grants", response_model=GrantRead, status_code=201)
def request_grant(body: GrantCreate, ctx: AdminAccessContext = Depends(get_context),
                  service: AdminService = Depends(get_service)) -> GrantRead:
    _require(ctx, "07.manage_grants")
    record = _call(lambda: service.request_grant(
        ctx.site_id, ctx.user_id, body.user_id, body.role, [(s.kind, s.id) for s in body.scopes],
        frozenset(body.explicit_permissions), frozenset(body.denied_permissions), body.valid_from, body.valid_to,
        ctx.now))
    return GrantRead.of(record)


@router.get("/grants", response_model=list[GrantRead])
def list_grants(user_id: UUID | None = Query(None), state: str | None = Query(None),
                ctx: AdminAccessContext = Depends(get_context),
                service: AdminService = Depends(get_service)) -> list[GrantRead]:
    _require(ctx, "07.manage_grants", "07.approve_grant")
    return [GrantRead.of(g) for g in _call(lambda: service.list(ctx.site_id, user_id, state))]


@router.get("/grants/{grant_id}", response_model=GrantRead)
def get_grant(grant_id: UUID, ctx: AdminAccessContext = Depends(get_context),
              service: AdminService = Depends(get_service)) -> GrantRead:
    _require(ctx, "07.manage_grants", "07.approve_grant")
    return GrantRead.of(_call(lambda: service.get(ctx.site_id, grant_id)))


@router.post("/grants/{grant_id}/decision", response_model=GrantRead)
def decide_grant(grant_id: UUID, body: DecisionIn, ctx: AdminAccessContext = Depends(get_context),
                 service: AdminService = Depends(get_service)) -> GrantRead:
    _require(ctx, "07.approve_grant")
    return GrantRead.of(_call(lambda: service.decide(
        ctx.site_id, grant_id, ctx.user_id, ctx.grants, body.decision, body.reason, ctx.now)))


@router.post("/grants/{grant_id}/apply", response_model=GrantRead)
def apply_grant(grant_id: UUID, ctx: AdminAccessContext = Depends(get_context),
                service: AdminService = Depends(get_service)) -> GrantRead:
    _require(ctx, "07.manage_grants")
    return GrantRead.of(_call(lambda: service.apply(ctx.site_id, grant_id, ctx.user_id, ctx.now)))


@router.post("/grants/{grant_id}/revoke", response_model=GrantRead)
def revoke_grant(grant_id: UUID, ctx: AdminAccessContext = Depends(get_context),
                 service: AdminService = Depends(get_service)) -> GrantRead:
    _require(ctx, "07.manage_grants")
    return GrantRead.of(_call(lambda: service.revoke(ctx.site_id, grant_id, ctx.user_id, ctx.now)))

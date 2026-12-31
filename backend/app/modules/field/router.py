"""Fail-closed site and assignment scoped API for mobile field work (UC 04)."""

from __future__ import annotations

from typing import Callable
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request

from .domain import FieldAccessContext
from .schemas import AssignmentRead, AssignmentResponse, CheckinCreate, CheckinRead
from .service import (
    FieldConflictError, FieldDependencyUnavailable, FieldForbiddenError, FieldNotFoundError, FieldService,
)


router = APIRouter(prefix="/api/field", tags=["field"])


def get_access_context(request: Request) -> FieldAccessContext:
    provider: Callable[[Request], FieldAccessContext] | None = getattr(
        request.app.state, "field_access_context_provider", None,
    )
    if provider is None:
        raise HTTPException(status_code=503, detail="field auth context is not configured")
    return provider(request)


def get_field_service(request: Request) -> FieldService:
    service = getattr(request.app.state, "field_service", None)
    if service is None:
        raise HTTPException(status_code=503, detail="field repository is not configured")
    return service


def _call(operation):
    try:
        return operation()
    except FieldNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except FieldForbiddenError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FieldConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except FieldDependencyUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/assignments", response_model=list[AssignmentRead])
def list_assignments(
    context: FieldAccessContext = Depends(get_access_context),
    service: FieldService = Depends(get_field_service),
):
    return _call(lambda: service.list_assignments(context))


@router.post("/assignments/{assignment_id}/response", response_model=AssignmentRead)
def respond_to_assignment(
    assignment_id: UUID,
    body: AssignmentResponse,
    context: FieldAccessContext = Depends(get_access_context),
    service: FieldService = Depends(get_field_service),
):
    return _call(lambda: service.respond_to_assignment(
        context, assignment_id, decision=body.decision, expected_ver=body.expected_ver, reason=body.reason,
    ))


@router.post("/assignments/{assignment_id}/checkins", response_model=CheckinRead, status_code=201)
def check_in(
    assignment_id: UUID,
    body: CheckinCreate,
    context: FieldAccessContext = Depends(get_access_context),
    service: FieldService = Depends(get_field_service),
):
    return _call(lambda: service.check_in(
        context, assignment_id, checkpoint_code=body.checkpoint_code, happened_at=body.happened_at,
    ))


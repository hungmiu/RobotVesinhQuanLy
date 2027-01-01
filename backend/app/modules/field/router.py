"""Fail-closed site and assignment scoped API for mobile field work (UC 04)."""

from __future__ import annotations

from datetime import datetime
from typing import Callable
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.routing import APIRoute
from starlette.concurrency import run_in_threadpool

from .domain import FieldAccessContext, OfflineOperation, SyncResult
from .schemas import (
    AssignmentRead, AssignmentResponse, CheckinCreate, CheckinRead, EvidenceRead, InspectionCreate,
    InspectionOutcomeRead, OfflinePackageRead, OfflineSyncCreate, OfflineSyncRead, SyncResultRead,
)
from .service import (
    FieldConflictError, FieldDependencyUnavailable, FieldForbiddenError, FieldNotFoundError, FieldService,
)


MAX_OFFLINE_SYNC_BODY_BYTES = 20_000_000


def _check_bounded_body_size(
    content_length: str | None, received_bytes: int, max_bytes: int = MAX_OFFLINE_SYNC_BODY_BYTES,
) -> None:
    if content_length is not None and content_length.isdecimal() and int(content_length) > max_bytes:
        raise HTTPException(status_code=413, detail="offline sync payload exceeds size limit")
    if received_bytes > max_bytes:
        raise HTTPException(status_code=413, detail="offline sync payload exceeds size limit")


async def _read_bounded_body(request: Request, max_bytes: int = MAX_OFFLINE_SYNC_BODY_BYTES) -> bytes:
    content_length = request.headers.get("content-length")
    _check_bounded_body_size(content_length, 0, max_bytes)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        _check_bounded_body_size(None, len(body), max_bytes)
    request._body = bytes(body)
    return request._body


class FieldBodyLimitRoute(APIRoute):
    def get_route_handler(self):
        original = super().get_route_handler()
        if not self.path.endswith("/offline/sync"):
            return original

        async def bounded(request: Request):
            await _read_bounded_body(request)
            return await original(request)

        return bounded


router = APIRouter(prefix="/api/field", tags=["field"], route_class=FieldBodyLimitRoute)


def get_access_context(request: Request) -> FieldAccessContext:
    provider: Callable[[Request], FieldAccessContext] | None = getattr(
        request.app.state, "field_access_context_provider", None,
    )
    if provider is None:
        raise HTTPException(status_code=503, detail="field auth context is not configured")
    try:
        return provider(request)
    except HTTPException as exc:
        if exc.status_code not in {401, 403}:
            raise
        message = exc.detail if isinstance(exc.detail, str) else "field access is no longer active"
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": "access_revoked", "message": message},
        ) from exc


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
        raise HTTPException(status_code=403, detail={"code": exc.code, "message": str(exc)}) from exc
    except FieldConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except FieldDependencyUnavailable as exc:
        headers = {"Retry-After": "1"} if exc.retryable else None
        raise HTTPException(status_code=503, detail=str(exc), headers=headers) from exc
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
    return _call(lambda: service.check_in(context, assignment_id, checkpoint_code=body.checkpoint_code))


@router.post("/assignments/{assignment_id}/evidence", response_model=EvidenceRead, status_code=201)
async def submit_evidence(
    assignment_id: UUID,
    request: Request,
    kind: str = Query(min_length=1, max_length=64),
    captured_at: datetime = Query(),
    idempotency_key: UUID = Header(alias="Idempotency-Key"),
    context: FieldAccessContext = Depends(get_access_context),
    service: FieldService = Depends(get_field_service),
):
    content_length = request.headers.get("content-length")
    if content_length is not None and content_length.isdecimal() and int(content_length) > service.max_image_bytes:
        raise HTTPException(status_code=413, detail="dung lượng ảnh vượt giới hạn")
    content = bytearray()
    async for chunk in request.stream():
        content.extend(chunk)
        if len(content) > service.max_image_bytes:
            raise HTTPException(status_code=413, detail="dung lượng ảnh vượt giới hạn")
    content_type = request.headers.get("content-type", "")
    return await run_in_threadpool(_call, lambda: service.submit_evidence(
        context, assignment_id, content=bytes(content), content_type=content_type, kind=kind,
        captured_at=captured_at, idempotency_key=idempotency_key,
    ))


@router.post("/assignments/{assignment_id}/inspection", response_model=InspectionOutcomeRead)
def inspect_assignment(
    assignment_id: UUID,
    body: InspectionCreate,
    context: FieldAccessContext = Depends(get_access_context),
    service: FieldService = Depends(get_field_service),
):
    return _call(lambda: service.inspect_assignment(
        context, assignment_id, verdict=body.verdict, checklist=body.checklist,
    ))


@router.get("/offline/package", response_model=OfflinePackageRead)
def download_offline_package(
    context: FieldAccessContext = Depends(get_access_context),
    service: FieldService = Depends(get_field_service),
):
    return _call(lambda: service.offline_package(context))


@router.post("/offline/sync", response_model=OfflineSyncRead)
def sync_offline_operations(
    body: OfflineSyncCreate,
    request: Request,
    service: FieldService = Depends(get_field_service),
):
    # Resolve once up front so missing server authentication always fails the whole request closed.
    initial_context = get_access_context(request)
    results: list[SyncResultRead] = []
    deferred_assignments: dict[UUID, str] = {}
    for index, item in enumerate(body.operations):
        try:
            # Re-resolve per operation: a grant revoked during a batch blocks later writes.
            context = initial_context if index == 0 else get_access_context(request)
        except HTTPException as exc:
            if exc.status_code == 503:
                raise
            message = exc.detail.get("message") if isinstance(exc.detail, dict) else str(exc.detail)
            results.append(SyncResultRead(
                op_id=item.op_id, state="rejected", reason=message if isinstance(message, str) else None,
                current_ver=None, result=None, replayed=False,
                code="access_revoked" if exc.status_code in {401, 403} else None,
            ))
            continue
        if item.assignment_id in deferred_assignments:
            results.append(SyncResultRead(
                op_id=item.op_id, state="deferred", reason=deferred_assignments[item.assignment_id],
                current_ver=None, result=None, replayed=False, code="dependency_unavailable",
            ))
            continue
        operation = OfflineOperation(
            op_id=item.op_id, assignment_id=item.assignment_id, base_ver=item.base_ver,
            kind=item.kind, payload=item.payload, happened_at=item.happened_at,
        )
        try:
            result: SyncResult = _call(lambda: service.sync_operation(
                context, client_id=body.client_id, operation=operation,
            ))
        except HTTPException as exc:
            if exc.status_code != 503:
                raise
            reason = str(exc.detail)
            deferred_assignments[item.assignment_id] = reason
            results.append(SyncResultRead(
                op_id=item.op_id, state="deferred", reason=reason, current_ver=None,
                result=None, replayed=False, code="dependency_unavailable",
            ))
            continue
        results.append(SyncResultRead(**result.__dict__))
        if result.state == "deferred":
            deferred_assignments[item.assignment_id] = result.reason or "earlier operation was deferred"
    return OfflineSyncRead(client_id=body.client_id, results=results)


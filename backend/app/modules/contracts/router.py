"""Fail-closed site and organization scoped API for UC 05.01–05.05.

P07 supplies the authenticated access context and the application supplies the
ContractsService through app.state. This module never reads identity or site
from client-controlled headers.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Callable
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.modules.admin.domain import Grant, Role, is_allowed

from .domain import (
    ContractsDependencyUnavailable, ContractsNotFoundError, ContractsRuleError,
    Obligation, SettlementView,
)
from .schemas import (
    ConfirmationCreate, ConfirmationRead, ContractCreate, ContractRead, CustomerCreate,
    CustomerRead, ObligationCreate, ObligationRead, OccurrenceRead, SchedulePreviewRead,
    SchedulePreviewRequest, SettlementCreate, SettlementLineRead, SettlementLinesUpdate,
    SettlementRead, SettlementReopen, TermCreate, TermRead,
)
from .service import ContractsService


router = APIRouter(prefix="/api/contracts", tags=["contracts"])


@dataclass(frozen=True)
class ContractsAccessContext:
    user_id: UUID
    site_id: UUID
    grants: list[Grant]
    now: datetime
    org_id: UUID | None = None


def get_access_context(request: Request) -> ContractsAccessContext:
    provider: Callable[[Request], ContractsAccessContext] | None = getattr(
        request.app.state, "contracts_access_context_provider", None,
    )
    if provider is None:
        raise HTTPException(status_code=503, detail="contracts auth context is not configured")
    return provider(request)


def get_contracts_service(request: Request) -> ContractsService:
    service = getattr(request.app.state, "contracts_service", None)
    if service is None:
        raise HTTPException(status_code=503, detail="contracts repository is not configured")
    return service


def _allowed_at(context: ContractsAccessContext, site_id: UUID, permission: str) -> bool:
    # resource=None requires the explicit SITE_WIDE scope in is_allowed().
    return is_allowed(context.grants, context.user_id, site_id, permission, context.now)


def _customer_allowed_for_contract(
    context: ContractsAccessContext, contract_id: UUID, permission: str = "05.respond_sign",
) -> bool:
    """Customer authority is always pinned to an explicit contract grant."""
    resource = ("contract", contract_id)
    customer_grants = [
        grant for grant in context.grants
        if grant.role is Role.KH and resource in grant.scopes
    ]
    return is_allowed(
        customer_grants, context.user_id, context.site_id, permission, context.now, resource=resource,
    )


def _internal_read_allowed(context: ContractsAccessContext, permissions: tuple[str, ...]) -> bool:
    return any(_allowed_at(context, context.site_id, permission) for permission in permissions)


def _require_contract_read(
    contract_id: UUID, context: ContractsAccessContext, *, internal_permissions: tuple[str, ...],
) -> bool:
    """Authorize by an internal site grant or the customer's exact contract grant.

    Returns whether the caller is acting through the customer permission, which controls
    publication filtering and response masking.
    """
    if _internal_read_allowed(context, internal_permissions):
        return False
    if _customer_allowed_for_contract(context, contract_id):
        return True
    raise HTTPException(status_code=404, detail="không tìm thấy tài nguyên trong phạm vi được cấp")


def _require(context: ContractsAccessContext, permission: str, site_id: UUID | None = None) -> None:
    if not _allowed_at(context, site_id or context.site_id, permission):
        raise HTTPException(status_code=403, detail="không có quyền hợp đồng tại cơ sở này")


def _require_any(
    context: ContractsAccessContext, permissions: tuple[str, ...], site_id: UUID | None = None,
) -> None:
    target_site = site_id or context.site_id
    allowed = any(_allowed_at(context, target_site, permission) for permission in permissions)
    if not allowed:
        raise HTTPException(status_code=403, detail="không có quyền xem dữ liệu hợp đồng tại cơ sở này")


def _permission_allowed_for_contract(
    context: ContractsAccessContext, contract_id: UUID, permission: str,
) -> bool:
    return _allowed_at(context, context.site_id, permission) or is_allowed(
        context.grants, context.user_id, context.site_id, permission, context.now,
        resource=("contract", contract_id),
    )


def _require_contract_permission(
    context: ContractsAccessContext, contract_id: UUID, permissions: tuple[str, ...],
) -> None:
    if not any(_permission_allowed_for_contract(context, contract_id, permission) for permission in permissions):
        raise HTTPException(status_code=404, detail="không tìm thấy tài nguyên trong phạm vi được cấp")


def _require_permission_in_any_scope(
    context: ContractsAccessContext, permissions: tuple[str, ...],
) -> None:
    if any(_allowed_at(context, context.site_id, permission) for permission in permissions):
        return
    for grant in context.grants:
        if grant.user_id != context.user_id or grant.site_id != context.site_id:
            continue
        for scope_kind, resource_id in grant.scopes:
            if resource_id is not None and any(is_allowed(
                context.grants, context.user_id, context.site_id, permission, context.now,
                resource=(scope_kind, resource_id),
            ) for permission in permissions):
                return
    raise HTTPException(status_code=404, detail="không tìm thấy tài nguyên trong phạm vi được cấp")


def _require_org(context: ContractsAccessContext) -> UUID:
    if context.org_id is None:
        raise HTTPException(status_code=503, detail="contracts organization context is not configured")
    return context.org_id


def _call(operation):
    try:
        return operation()
    except ContractsDependencyUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ContractsNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ContractsRuleError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _customer_in_org(customer_id: UUID, context: ContractsAccessContext, service: ContractsService):
    customer = _call(lambda: service.get_customer(_require_org(context), customer_id))
    if customer.org_id != context.org_id:
        raise HTTPException(status_code=404, detail="không tìm thấy khách hàng trong tổ chức hiện tại")
    return customer


def _contract_in_context(contract_id: UUID, context: ContractsAccessContext, service: ContractsService):
    contract = _call(lambda: service.get_contract(context.site_id, contract_id))
    _customer_in_org(contract.customer_id, context, service)
    if context.site_id not in contract.site_ids:
        raise HTTPException(status_code=404, detail="không tìm thấy hợp đồng tại cơ sở hiện tại")
    return contract


def _settlement_in_context(settlement_id: UUID, context: ContractsAccessContext, service: ContractsService):
    view = _call(lambda: service.get_settlement_view(site_id=context.site_id, settlement_id=settlement_id))
    _contract_in_context(view.settlement.contract_id, context, service)
    return view


def _obligation_read(row: Obligation) -> ObligationRead:
    return ObligationRead(
        id=row.id, site_id=row.site_id, term_id=row.term_id, zone_version_id=row.zone_version_id,
        service_id=row.service_id, code=row.code, unit=row.unit, qty=row.qty,
        cadence={
            "freq": row.cadence.freq, "times": row.cadence.times,
            "duration_minutes": int(row.cadence.duration.total_seconds() // 60),
            "weekdays": row.cadence.weekdays,
        },
        criteria=row.criteria, maker_id=row.maker_id, state=row.state.value,
        approved_by_id=row.approved_by_id,
    )


def _settlement_read(view: SettlementView, *, customer_view: bool = False) -> SettlementRead:
    lines = []
    for line in view.lines:
        basis = line.basis
        if customer_view:
            basis = {
                "order_count": len(basis.get("order_ids", [])),
                "inspection_count": len(basis.get("inspection_ids", [])),
            }
        lines.append(SettlementLineRead(
            id=line.id, settlement_id=line.settlement_id, occurrence_id=line.occurrence_id,
            due_qty=line.due_qty, accepted_qty=line.accepted_qty, unit=line.unit,
            basis=basis, reason=line.reason,
        ))
    settlement = view.settlement
    return SettlementRead(
        id=settlement.id, site_id=settlement.site_id, contract_id=settlement.contract_id,
        period_start=settlement.period_start, period_end=settlement.period_end,
        revision=settlement.revision, state=settlement.state.value,
        maker_id=None if customer_view else settlement.maker_id,
        submitted_by_id=None if customer_view else settlement.submitted_by_id,
        previous_id=settlement.previous_id,
        reopened_by_id=None if customer_view else settlement.reopened_by_id,
        reopen_reason=None if customer_view else settlement.reopen_reason,
        last_edited_by_id=None if customer_view else settlement.last_edited_by_id, lines=tuple(lines),
        confirmations=tuple(ConfirmationRead(
            id=row.id, settlement_id=row.settlement_id, side=row.side,
            actor_id=None if customer_view else row.actor_id,
            revision=row.revision, decision=row.decision, at=row.at, reason=row.reason,
        ) for row in view.confirmations),
    )


READ_PERMISSIONS = (
    "05.manage_contract", "05.make_settlement", "05.reconcile", "05.view_targets",
    "05.confirm_provider", "05.respond_sign",
)
OBLIGATION_READ_PERMISSIONS = ("05.manage_contract", "05.reconcile", "05.view_targets")
SETTLEMENT_READ_PERMISSIONS = ("05.make_settlement", "05.reconcile", "05.confirm_provider", "05.respond_sign")
INTERNAL_READ_PERMISSIONS = tuple(permission for permission in READ_PERMISSIONS if permission != "05.respond_sign")
INTERNAL_SETTLEMENT_READ_PERMISSIONS = tuple(
    permission for permission in SETTLEMENT_READ_PERMISSIONS if permission != "05.respond_sign"
)


@router.post("/customers", response_model=CustomerRead, status_code=status.HTTP_201_CREATED)
def create_customer(
    body: CustomerCreate,
    context: ContractsAccessContext = Depends(get_access_context),
    service: ContractsService = Depends(get_contracts_service),
):
    _require(context, "05.manage_contract")
    org_id = _require_org(context)
    return _call(lambda: service.create_customer(org_id=org_id, code=body.code, name=body.name))


@router.get("/customers", response_model=list[CustomerRead])
def list_customers(
    context: ContractsAccessContext = Depends(get_access_context),
    service: ContractsService = Depends(get_contracts_service),
):
    org_id = _require_org(context)
    if _internal_read_allowed(context, INTERNAL_READ_PERMISSIONS):
        return _call(lambda: service.list_customers(org_id))

    contracts = _call(lambda: service.list_contracts(org_id=org_id, site_id=context.site_id))
    customer_ids = {
        contract.customer_id for contract in contracts
        if _customer_allowed_for_contract(context, contract.id)
    }
    if customer_ids:
        return _call(lambda: service.list_customers(org_id, customer_ids=customer_ids))

    has_customer_grant = any(
        grant.user_id == context.user_id and grant.site_id == context.site_id and grant.role is Role.KH
        for grant in context.grants
    )
    if has_customer_grant:
        return []
    raise HTTPException(status_code=403, detail="không có quyền xem khách hàng tại cơ sở này")


@router.post("/contracts", response_model=ContractRead, status_code=status.HTTP_201_CREATED)
def create_contract(
    body: ContractCreate,
    context: ContractsAccessContext = Depends(get_access_context),
    service: ContractsService = Depends(get_contracts_service),
):
    _require_org(context)
    _customer_in_org(body.customer_id, context, service)
    for site_id in body.site_ids:
        _require(context, "05.manage_contract", site_id)
    return _call(lambda: service.create_contract(
        org_id=_require_org(context), customer_id=body.customer_id, code=body.code, start=body.start, end=body.end,
        site_ids=body.site_ids,
    ))


@router.get("/contracts", response_model=list[ContractRead])
def list_contracts(
    context: ContractsAccessContext = Depends(get_access_context),
    service: ContractsService = Depends(get_contracts_service),
):
    org_id = _require_org(context)
    rows = _call(lambda: service.list_contracts(org_id=org_id, site_id=context.site_id))
    can_read_internal = _internal_read_allowed(context, INTERNAL_READ_PERMISSIONS)
    result = []
    for row in rows:
        customer_view = _customer_allowed_for_contract(context, row.id)
        if not can_read_internal and not customer_view:
            continue
        if customer_view and (row.state != "active" or not any(
            term.state.value == "approved" for term in service.list_terms(context.site_id, row.id)
        )):
            continue
        result.append(row)
    if not can_read_internal and not any(_customer_allowed_for_contract(context, row.id) for row in rows):
        raise HTTPException(status_code=404, detail="không tìm thấy tài nguyên trong phạm vi được cấp")
    return result


@router.get("/contracts/{contract_id}", response_model=ContractRead)
def get_contract(
    contract_id: UUID,
    context: ContractsAccessContext = Depends(get_access_context),
    service: ContractsService = Depends(get_contracts_service),
):
    customer_view = _require_contract_read(
        contract_id, context, internal_permissions=INTERNAL_READ_PERMISSIONS,
    )
    contract = _contract_in_context(contract_id, context, service)
    if customer_view:
        if contract.state != "active" or not any(
            term.state.value == "approved" for term in service.list_terms(context.site_id, contract.id)
        ):
            raise HTTPException(status_code=404, detail="không tìm thấy hồ sơ đã công bố")
    else:
        _require_any(context, READ_PERMISSIONS)
    return contract


@router.get("/contracts/{contract_id}/terms", response_model=list[TermRead])
def list_terms(
    contract_id: UUID,
    context: ContractsAccessContext = Depends(get_access_context),
    service: ContractsService = Depends(get_contracts_service),
):
    customer_view = _require_contract_read(
        contract_id, context,
        internal_permissions=("05.manage_contract", "05.view_targets", "05.reconcile"),
    )
    contract = _contract_in_context(contract_id, context, service)
    rows = _call(lambda: service.list_terms(context.site_id, contract.id))
    if customer_view:
        rows = [row for row in rows if row.state.value == "approved"]
    return rows


@router.post("/contracts/{contract_id}/terms", response_model=TermRead, status_code=status.HTTP_201_CREATED)
def create_term(
    contract_id: UUID,
    body: TermCreate,
    context: ContractsAccessContext = Depends(get_access_context),
    service: ContractsService = Depends(get_contracts_service),
):
    _require_contract_permission(context, contract_id, ("05.manage_contract",))
    _contract_in_context(contract_id, context, service)
    return _call(lambda: service.add_term(
        site_id=context.site_id, contract_id=contract_id, file_id=body.file_id, valid_from=body.valid_from,
        valid_to=body.valid_to, maker_id=context.user_id,
    ))


@router.post("/contracts/{contract_id}/terms/{term_id}/approve", response_model=TermRead)
def approve_term(
    contract_id: UUID,
    term_id: UUID,
    context: ContractsAccessContext = Depends(get_access_context),
    service: ContractsService = Depends(get_contracts_service),
):
    _require_contract_permission(context, contract_id, ("05.manage_contract",))
    _contract_in_context(contract_id, context, service)
    return _call(lambda: service.approve_term(
        site_id=context.site_id, contract_id=contract_id, term_id=term_id, approver_id=context.user_id,
    ))


@router.post("/obligations", response_model=ObligationRead, status_code=status.HTTP_201_CREATED)
def create_obligation(
    body: ObligationCreate,
    context: ContractsAccessContext = Depends(get_access_context),
    service: ContractsService = Depends(get_contracts_service),
):
    _require_permission_in_any_scope(context, ("05.manage_contract",))
    term = _call(lambda: service.get_term(context.site_id, body.term_id))
    _require_contract_permission(context, term.contract_id, ("05.manage_contract",))
    _contract_in_context(term.contract_id, context, service)
    from datetime import timedelta
    from app.modules.cleaning.domain import Cadence

    cadence = Cadence(
        body.cadence.freq, body.cadence.times, timedelta(minutes=body.cadence.duration_minutes),
        body.cadence.weekdays,
    )
    row = _call(lambda: service.create_obligation(
        site_id=context.site_id, term_id=body.term_id, zone_version_id=body.zone_version_id,
        service_id=body.service_id, code=body.code, unit=body.unit, qty=body.qty,
        cadence=cadence, criteria=body.criteria, maker_id=context.user_id,
    ))
    return _obligation_read(row)


@router.get("/obligations", response_model=list[ObligationRead])
def list_obligations(
    contract_id: UUID | None = Query(default=None),
    context: ContractsAccessContext = Depends(get_access_context),
    service: ContractsService = Depends(get_contracts_service),
):
    if contract_id is not None:
        _require_contract_permission(context, contract_id, OBLIGATION_READ_PERMISSIONS)
        _contract_in_context(contract_id, context, service)
    else:
        _require_permission_in_any_scope(context, OBLIGATION_READ_PERMISSIONS)
    contracts = service.list_contracts(org_id=_require_org(context), site_id=context.site_id)
    contract_ids = {
        contract.id for contract in contracts
        if any(_permission_allowed_for_contract(context, contract.id, permission)
               for permission in OBLIGATION_READ_PERMISSIONS)
    }
    terms_by_id = {
        term.id: contract.id for contract in contracts if contract.id in contract_ids
        for term in service.list_terms(context.site_id, contract.id)
    }
    rows = _call(lambda: service.list_obligations(context.site_id))
    return [_obligation_read(row) for row in rows if row.term_id in terms_by_id
            and (contract_id is None or terms_by_id[row.term_id] == contract_id)]


@router.post("/obligations/{obligation_id}/approve", response_model=ObligationRead)
def approve_obligation(
    obligation_id: UUID,
    context: ContractsAccessContext = Depends(get_access_context),
    service: ContractsService = Depends(get_contracts_service),
):
    _require_permission_in_any_scope(context, ("05.approve_obligation",))
    row = _call(lambda: service.get_obligation(context.site_id, obligation_id))
    term = _call(lambda: service.get_term(context.site_id, row.term_id))
    _require_contract_permission(context, term.contract_id, ("05.approve_obligation",))
    _contract_in_context(term.contract_id, context, service)
    row = _call(lambda: service.approve_obligation(
        site_id=context.site_id, obligation_id=obligation_id, reviewer_id=context.user_id,
    ))
    return _obligation_read(row)


@router.post("/contracts/{contract_id}/occurrences/preview", response_model=SchedulePreviewRead)
def preview_occurrences(
    contract_id: UUID,
    body: SchedulePreviewRequest,
    context: ContractsAccessContext = Depends(get_access_context),
    service: ContractsService = Depends(get_contracts_service),
):
    _require_contract_permission(context, contract_id, ("05.manage_contract", "05.view_targets"))
    _contract_in_context(contract_id, context, service)
    return _call(lambda: service.preview_occurrences(
        site_id=context.site_id, contract_id=contract_id, first_day=body.first_day,
        last_day=body.last_day, now=context.now,
    ))


@router.post("/contracts/{contract_id}/occurrences", response_model=SchedulePreviewRead)
def create_occurrences(
    contract_id: UUID,
    body: SchedulePreviewRequest,
    context: ContractsAccessContext = Depends(get_access_context),
    service: ContractsService = Depends(get_contracts_service),
):
    _require_contract_permission(context, contract_id, ("05.manage_contract",))
    _contract_in_context(contract_id, context, service)
    return _call(lambda: service.create_occurrences(
        site_id=context.site_id, contract_id=contract_id, first_day=body.first_day,
        last_day=body.last_day, now=context.now,
    ))


@router.post("/settlements", response_model=SettlementRead, status_code=status.HTTP_201_CREATED)
def create_settlement(
    body: SettlementCreate,
    context: ContractsAccessContext = Depends(get_access_context),
    service: ContractsService = Depends(get_contracts_service),
):
    _contract_in_context(body.contract_id, context, service)
    _require(context, "05.make_settlement")
    view = _call(lambda: service.create_settlement(
        site_id=context.site_id, contract_id=body.contract_id, period_start=body.period_start,
        period_end=body.period_end, maker_id=context.user_id,
    ))
    return _settlement_read(view)


@router.get("/settlements", response_model=list[SettlementRead])
def list_settlements(
    contract_id: UUID | None = Query(default=None),
    context: ContractsAccessContext = Depends(get_access_context),
    service: ContractsService = Depends(get_contracts_service),
):
    if contract_id is not None:
        customer_view = _require_contract_read(
            contract_id, context, internal_permissions=INTERNAL_SETTLEMENT_READ_PERMISSIONS,
        )
        _contract_in_context(contract_id, context, service)
    else:
        customer_view = not _internal_read_allowed(context, INTERNAL_SETTLEMENT_READ_PERMISSIONS)
        if customer_view and not any(
            grant.role is Role.KH and ("contract", resource_id) in grant.scopes
            for grant in context.grants
            for scope_kind, resource_id in grant.scopes if scope_kind == "contract" and resource_id is not None
        ):
            raise HTTPException(status_code=404, detail="không tìm thấy tài nguyên trong phạm vi được cấp")
    rows = _call(lambda: service.list_settlement_views(site_id=context.site_id, contract_id=contract_id))
    result = []
    for view in rows:
        contract = _call(lambda: service.get_contract(context.site_id, view.settlement.contract_id))
        customer = _call(lambda: service.get_customer(_require_org(context), contract.customer_id))
        if customer.org_id != _require_org(context):
            continue
        row_customer_view = not _internal_read_allowed(context, INTERNAL_SETTLEMENT_READ_PERMISSIONS)
        if row_customer_view and not _customer_allowed_for_contract(context, contract.id):
            continue
        if row_customer_view and view.settlement.state.value == "draft":
            continue
        if row_customer_view and (contract.state != "active" or not any(
            term.state.value == "approved" for term in service.list_terms(context.site_id, contract.id)
        )):
            continue
        result.append(_settlement_read(view, customer_view=row_customer_view))
    if contract_id is not None and customer_view and not result:
        raise HTTPException(status_code=404, detail="không tìm thấy kỳ đối soát đã công bố")
    return result


@router.get("/settlements/{settlement_id}", response_model=SettlementRead)
def get_settlement(
    settlement_id: UUID,
    context: ContractsAccessContext = Depends(get_access_context),
    service: ContractsService = Depends(get_contracts_service),
):
    view = _call(lambda: service.get_settlement_view(site_id=context.site_id, settlement_id=settlement_id))
    contract = _contract_in_context(view.settlement.contract_id, context, service)
    customer_view = _require_contract_read(
        contract.id, context, internal_permissions=INTERNAL_SETTLEMENT_READ_PERMISSIONS,
    )
    if customer_view and (view.settlement.state.value == "draft" or contract.state != "active"
                          or not any(term.state.value == "approved"
                                     for term in service.list_terms(context.site_id, contract.id))):
        raise HTTPException(status_code=404, detail="không tìm thấy kỳ đối soát đã công bố")
    return _settlement_read(view, customer_view=customer_view)


@router.put("/settlements/{settlement_id}/lines", response_model=SettlementRead)
def update_settlement_lines(
    settlement_id: UUID,
    body: SettlementLinesUpdate,
    context: ContractsAccessContext = Depends(get_access_context),
    service: ContractsService = Depends(get_contracts_service),
):
    _settlement_in_context(settlement_id, context, service)
    _require(context, "05.make_settlement")
    view = _call(lambda: service.update_settlement_lines(
        site_id=context.site_id, settlement_id=settlement_id,
        updates=[(row.occurrence_id, row.accepted_qty, row.reason) for row in body.lines],
        edited_by_id=context.user_id,
    ))
    return _settlement_read(view)


@router.post("/settlements/{settlement_id}/submit", response_model=SettlementRead)
def submit_settlement(
    settlement_id: UUID,
    context: ContractsAccessContext = Depends(get_access_context),
    service: ContractsService = Depends(get_contracts_service),
):
    _settlement_in_context(settlement_id, context, service)
    _require(context, "05.make_settlement")
    return _settlement_read(_call(lambda: service.submit_settlement(
        site_id=context.site_id, settlement_id=settlement_id, submitted_by_id=context.user_id,
    )))


@router.post("/settlements/{settlement_id}/confirmations", response_model=SettlementRead)
def confirm_settlement(
    settlement_id: UUID,
    body: ConfirmationCreate,
    context: ContractsAccessContext = Depends(get_access_context),
    service: ContractsService = Depends(get_contracts_service),
):
    view = _call(lambda: service.get_settlement_view(site_id=context.site_id, settlement_id=settlement_id))
    contract = _contract_in_context(view.settlement.contract_id, context, service)
    if body.side == "customer":
        if not _customer_allowed_for_contract(context, contract.id):
            raise HTTPException(status_code=404, detail="không tìm thấy kỳ đối soát trong phạm vi được cấp")
        if view.settlement.state.value == "draft" or contract.state != "active" or not any(
            term.state.value == "approved" for term in service.list_terms(context.site_id, contract.id)
        ):
            raise HTTPException(status_code=404, detail="không tìm thấy kỳ đối soát đã công bố")
    else:
        _require(context, "05.confirm_provider")
    updated = _call(lambda: service.confirm_settlement(
        site_id=context.site_id, settlement_id=settlement_id, side=body.side,
        actor_id=context.user_id, decision=body.decision, reason=body.reason, now=context.now,
    ))
    return _settlement_read(updated, customer_view=(body.side == "customer"))


@router.post("/settlements/{settlement_id}/reopen", response_model=SettlementRead)
def reopen_settlement(
    settlement_id: UUID,
    body: SettlementReopen,
    context: ContractsAccessContext = Depends(get_access_context),
    service: ContractsService = Depends(get_contracts_service),
):
    _settlement_in_context(settlement_id, context, service)
    _require(context, "05.approve_obligation")
    return _settlement_read(_call(lambda: service.reopen_settlement(
        site_id=context.site_id, settlement_id=settlement_id, reviewer_id=context.user_id,
        reason=body.reason,
    )))

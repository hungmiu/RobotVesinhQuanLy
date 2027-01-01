"""Site-scoped API for robot, employee, assignment, and run workflows."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Callable
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.modules.admin.domain import Grant, is_allowed

from .domain import Binding, Employee, Robot, RobotModel, WearableDevice
from .schemas import (
    AssignmentReassign,
    AssignmentCreate,
    AssignmentRead,
    BindingCreate,
    BindingRead,
    BindingReturn,
    DeviceCreate,
    DeviceRead,
    EmployeeCreate,
    EmployeeRead,
    MaintenanceCreate,
    MaintenanceRead,
    MaintenanceTest,
    PlacementCreate,
    PlacementRead,
    PlacementWithdraw,
    PositionIngest,
    PositionRead,
    RobotCreate,
    RobotModelCreate,
    RobotModelRead,
    RobotAvailabilityRead,
    RobotRead,
    RobotStateUpdate,
    ReworkAssign,
    ReworkCreate,
    ReworkRead,
    ReworkVerify,
    RobotCommandCreate,
    RunCreate,
    RunReconcile,
    RunRead,
    ShiftRead,
)
from .service import (
    CommandUnavailableError,
    ResourcesForbiddenError,
    ResourcesNotFoundError,
    ResourcesService,
    ResourcesUnavailableError,
)


router = APIRouter(prefix="/api/resources", tags=["resources"])


@dataclass(frozen=True)
class ResourcesAccessContext:
    user_id: UUID
    site_id: UUID
    grants: list[Grant]
    now: datetime
    org_id: UUID | None = None


def get_access_context(request: Request) -> ResourcesAccessContext:
    provider: Callable[[Request], ResourcesAccessContext] | None = getattr(
        request.app.state, "resources_access_context_provider", None
    )
    if provider is None:
        raise HTTPException(status_code=503, detail="resources auth context is not configured")
    return provider(request)


def get_resources_service(request: Request) -> ResourcesService:
    service = getattr(request.app.state, "resources_service", None)
    if service is None:
        raise HTTPException(status_code=503, detail="resources repository is not configured")
    return service


def _allowed(context: ResourcesAccessContext, permission: str) -> bool:
    return is_allowed(context.grants, context.user_id, context.site_id, permission, context.now)


def _require(context: ResourcesAccessContext, permission: str) -> None:
    if not _allowed(context, permission):
        raise HTTPException(status_code=403, detail="không có quyền thực hiện thao tác nguồn lực này")


def _require_any(context: ResourcesAccessContext, permissions: tuple[str, ...]) -> None:
    if not any(_allowed(context, permission) for permission in permissions):
        raise HTTPException(status_code=403, detail="không có quyền xem dữ liệu nguồn lực này")


def _call(operation):
    try:
        return operation()
    except ResourcesUnavailableError as exc:
        headers = {"Retry-After": "1"} if exc.retryable else None
        raise HTTPException(status_code=503, detail=str(exc), headers=headers) from exc
    except ResourcesNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ResourcesForbiddenError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _actor_employee(context: ResourcesAccessContext, service: ResourcesService) -> Employee:
    if context.org_id is None:
        raise HTTPException(status_code=503, detail="resources organization context is not configured")
    return _call(lambda: service.employee_for_user(context.org_id, context.user_id))


@router.get("/employees", response_model=list[EmployeeRead])
def list_employees(
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require_any(context, ("02.catalog", "02.assign", "02.record_run", "02.accept_part", "02.view_runs", "02.maintain_robot"))
    if context.org_id is None:
        raise HTTPException(status_code=503, detail="resources organization context is not configured")
    if any(_allowed(context, permission) for permission in (
        "02.catalog", "02.assign", "02.view_runs", "02.maintain_robot",
    )):
        return service.list_employees(context.org_id)
    return service.list_employees(context.org_id, site_id=context.site_id, now=context.now)


@router.post("/employees", response_model=EmployeeRead, status_code=status.HTTP_201_CREATED)
def create_employee(
    body: EmployeeCreate,
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require(context, "02.catalog")
    if context.org_id is None:
        raise HTTPException(status_code=503, detail="resources organization context is not configured")
    return _call(lambda: service.add_employee(Employee(uuid4(), context.org_id, body.code, body.name, body.skills)))


@router.get("/models", response_model=list[RobotModelRead])
def list_models(
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require_any(context, ("02.catalog", "02.assign", "02.record_run", "02.view_runs", "02.maintain_robot"))
    return service.list_models()


@router.post("/models", response_model=RobotModelRead, status_code=status.HTTP_201_CREATED)
def create_model(
    body: RobotModelCreate,
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require(context, "02.catalog")
    return _call(lambda: service.add_model(RobotModel(uuid4(), body.vendor_id, body.code, body.machine_type, body.capabilities)))


@router.get("/robots", response_model=list[RobotRead])
def list_robots(
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require_any(context, ("02.catalog", "02.assign", "02.record_run", "02.view_runs", "02.maintain_robot"))
    return service.list_robots(context.site_id)


@router.post("/robots", response_model=RobotRead, status_code=status.HTTP_201_CREATED)
def create_robot(
    body: RobotCreate,
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require(context, "02.catalog")
    return _call(lambda: service.add_robot(
        Robot(uuid4(), body.model_id, body.serial, body.asset_code, body.state), site_id=context.site_id,
    ))


@router.get("/placements", response_model=list[PlacementRead])
def list_placements(
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require_any(context, ("02.catalog", "02.assign", "02.record_run", "02.view_runs", "02.maintain_robot"))
    return service.list_placements(context.site_id)


@router.post("/placements", response_model=PlacementRead, status_code=status.HTTP_201_CREATED)
def create_placement(
    body: PlacementCreate,
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require(context, "02.catalog")
    return _call(lambda: service.place_robot(
        site_id=context.site_id, robot_id=body.robot_id, local_code=body.local_code,
        vendor_ref=body.vendor_ref, at=body.placed_at,
    ))


@router.post("/placements/{placement_id}/withdraw", response_model=PlacementRead)
def withdraw_placement(
    placement_id: UUID,
    body: PlacementWithdraw,
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require(context, "02.catalog")
    return _call(lambda: service.withdraw_placement(context.site_id, placement_id, at=body.removed_at))


@router.get("/shifts", response_model=list[ShiftRead])
def list_shifts(
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require_any(context, ("02.catalog", "02.assign", "02.record_run", "02.view_runs", "02.maintain_robot"))
    return service.list_shifts(context.site_id)


@router.get("/assignments", response_model=list[AssignmentRead])
def list_assignments(
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require_any(context, ("02.assign", "02.record_run", "02.view_runs"))
    return service.list_assignments(context.site_id)


@router.post("/assignments", response_model=AssignmentRead, status_code=status.HTTP_201_CREATED)
def create_assignment(
    body: AssignmentCreate,
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require(context, "02.assign")
    return _call(lambda: service.create_assignment(
        site_id=context.site_id, item_id=body.item_id, employee_id=body.employee_id,
        robot_id=body.robot_id, shift_id=body.shift_id, start_at=body.start_at,
        end_at=body.end_at, required_skill=body.required_skill,
        required_capability=body.required_capability, assigned_by=context.user_id,
        obligation_id=body.obligation_id,
    ))


@router.post("/assignments/{assignment_id}/reassign", response_model=AssignmentRead)
def reassign_assignment(
    assignment_id: UUID,
    body: AssignmentReassign,
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require(context, "02.assign")
    return _call(lambda: service.reassign(
        context.site_id, assignment_id, employee_id=body.employee_id,
        robot_id=body.robot_id, assigned_by=context.user_id,
    ))


@router.get("/runs", response_model=list[RunRead])
def list_runs(
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require_any(context, ("02.record_run", "02.view_runs"))
    return service.list_runs(context.site_id)


@router.post("/runs", response_model=RunRead, status_code=status.HTTP_201_CREATED)
def create_run(
    body: RunCreate,
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require(context, "02.record_run")
    return _call(lambda: service.record_run(
        context.site_id, body.placement_id, body.source_id, body.external_run,
        body.start_at, body.end_at, body.status, body.area_m2, body.minutes,
        body.warning, actor_id=context.user_id, assignment_id=body.assignment_id,
    ))


@router.post("/runs/{run_id}/reconcile", response_model=RunRead)
def reconcile_run(
    run_id: UUID,
    body: RunReconcile,
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require(context, "02.record_run")
    return _call(lambda: service.reconcile_run(
        context.site_id, run_id, body.assignment_id, actor_id=context.user_id,
    ))


@router.get("/reworks", response_model=list[ReworkRead])
def list_reworks(
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require_any(context, ("02.record_run", "02.view_runs", "02.assign", "02.accept_part"))
    return service.list_reworks(context.site_id)


@router.post("/reworks", response_model=ReworkRead, status_code=status.HTTP_201_CREATED)
def create_rework(
    body: ReworkCreate,
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require_any(context, ("02.record_run", "02.view_runs"))
    return _call(lambda: service.open_rework(
        context.site_id, body.assignment_id, body.location, body.reason, created_by=context.user_id,
    ))


@router.post("/reworks/{rework_id}/assign", response_model=ReworkRead)
def assign_rework(
    rework_id: UUID,
    body: ReworkAssign,
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require(context, "02.assign")
    return _call(lambda: service.assign_rework(
        context.site_id, rework_id, handler_id=body.handler_id, assigned_by=context.user_id,
    ))


@router.post("/reworks/{rework_id}/complete", response_model=ReworkRead)
def complete_rework(
    rework_id: UUID,
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require_any(context, ("02.accept_part", "02.record_run"))
    employee = _actor_employee(context, service)
    return _call(lambda: service.complete_rework(
        context.site_id, rework_id, completed_by=employee.id, completed_by_user_id=context.user_id,
    ))


@router.post("/reworks/{rework_id}/verify", response_model=ReworkRead)
def verify_rework(
    rework_id: UUID,
    body: ReworkVerify,
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require(context, "02.view_runs")
    employee = _actor_employee(context, service)
    return _call(lambda: service.verify_rework(
        context.site_id, rework_id, reviewer_id=employee.id, reviewer_user_id=context.user_id, passed=body.passed,
    ))


@router.get("/maintenance", response_model=list[MaintenanceRead])
def list_maintenance(
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require_any(context, ("02.maintain_robot", "02.assign", "02.view_runs"))
    return service.list_maintenance(context.site_id)


@router.post("/maintenance", response_model=MaintenanceRead, status_code=status.HTTP_201_CREATED)
def create_maintenance(
    body: MaintenanceCreate,
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require(context, "02.maintain_robot")
    employee = _actor_employee(context, service)
    return _call(lambda: service.open_maintenance(
        context.site_id, body.placement_id, employee.id, body.reason,
    ))


@router.post("/maintenance/{maintenance_id}/test", response_model=MaintenanceRead)
def test_maintenance(
    maintenance_id: UUID,
    body: MaintenanceTest,
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require(context, "02.maintain_robot")
    employee = _actor_employee(context, service)
    return _call(lambda: service.record_maintenance_test(
        context.site_id, maintenance_id, technician_id=employee.id, result=body.result,
    ))


@router.post("/maintenance/{maintenance_id}/accept", response_model=MaintenanceRead)
def accept_maintenance(
    maintenance_id: UUID,
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require(context, "02.assign")
    return _call(lambda: service.accept_maintenance(
        context.site_id, maintenance_id, accepted_by=context.user_id,
    ))


@router.get("/robots/{robot_id}/availability", response_model=RobotAvailabilityRead)
def robot_availability(
    robot_id: UUID,
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require_any(context, ("02.catalog", "02.assign", "02.view_runs", "02.maintain_robot"))
    return _call(lambda: service.robot_availability(context.site_id, robot_id))


@router.patch("/robots/{robot_id}/state", response_model=RobotRead)
def update_robot_state(
    robot_id: UUID,
    body: RobotStateUpdate,
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require(context, "02.maintain_robot")
    return _call(lambda: service.update_robot_state(context.site_id, robot_id, state=body.state))


@router.get("/robots/{robot_id}/machine-type")
def robot_machine_type(
    robot_id: UUID,
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require_any(context, ("02.catalog", "02.assign", "02.record_run", "02.view_runs", "02.maintain_robot"))
    return {"robot_id": robot_id, "machine_type": _call(lambda: service.machine_type_for_robot(context.site_id, robot_id))}


@router.post("/commands", status_code=status.HTTP_202_ACCEPTED)
def request_robot_command(
    body: RobotCommandCreate,
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require(context, "02.run_robot")
    try:
        return _call(lambda: service.request_robot_command(
            site_id=context.site_id, assignment_id=body.assignment_id,
            actor_id=context.user_id, request_id=body.request_id or uuid4(), action=body.action,
        ))
    except CommandUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/commands/{request_id}")
def get_robot_command(
    request_id: UUID,
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require_any(context, ("02.run_robot", "02.view_runs"))
    command = service.get_command(context.site_id, request_id)
    if command is None:
        raise HTTPException(status_code=404, detail="không tìm thấy lệnh trong cơ sở")
    return command


@router.post("/devices", response_model=DeviceRead, status_code=status.HTTP_201_CREATED)
def create_device(
    body: DeviceCreate,
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require(context, "02.catalog")
    if context.org_id is None:
        raise HTTPException(status_code=503, detail="resources organization context is not configured")
    return _call(lambda: service.add_device(WearableDevice(uuid4(), context.org_id, body.serial, kind=body.kind)))


@router.get("/bindings", response_model=list[BindingRead])
def list_bindings(
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require_any(context, ("02.assign", "02.accept_part"))
    if _allowed(context, "02.assign"):
        return service.list_bindings(context.site_id)
    employee = _actor_employee(context, service)
    return service.list_bindings(context.site_id, employee_id=employee.id)


@router.post("/bindings", response_model=BindingRead, status_code=status.HTTP_201_CREATED)
def create_binding(
    body: BindingCreate,
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require(context, "02.assign")
    return _call(lambda: service.bind_device(
        site_id=context.site_id, device_id=body.device_id, employee_id=body.employee_id,
        shift_id=body.shift_id, start_at=body.start_at, end_at=body.end_at,
        issued_by=context.user_id,
    ))


@router.post("/bindings/{binding_id}/return", response_model=BindingRead)
def return_binding(
    binding_id: UUID,
    body: BindingReturn,
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require_any(context, ("02.assign", "02.accept_part"))
    return _call(lambda: service.return_device(
        context.site_id, binding_id, actor_id=context.user_id,
        returned_at=body.returned_at, lost=body.lost, allow_any=_allowed(context, "02.assign"),
    ))


@router.post("/positions", response_model=PositionRead | None, status_code=status.HTTP_202_ACCEPTED)
def ingest_position(
    body: PositionIngest,
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require_any(context, ("02.record_run", "02.accept_part"))
    return _call(lambda: service.ingest_position(
        site_id=context.site_id, binding_id=body.binding_id, source_id=body.source_id,
        floor_id=body.floor_id, zone_id=body.zone_id, map_id=body.map_id,
        calibrated=body.calibrated, precision=body.precision, measured_at=body.measured_at,
        received_at=context.now, expires_at=body.expires_at, actor_id=context.user_id,
    ))


@router.get("/positions/{employee_id}", response_model=PositionRead | None)
def get_position(
    employee_id: UUID,
    context: ResourcesAccessContext = Depends(get_access_context),
    service: ResourcesService = Depends(get_resources_service),
):
    _require_any(context, ("02.assign", "02.view_runs"))
    return service.get_position(context.site_id, employee_id, now=context.now)

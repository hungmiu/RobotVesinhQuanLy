"""Pydantic contracts for the resources API."""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ApiModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class EmployeeCreate(ApiModel):
    code: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=240)
    skills: frozenset[str] = frozenset()


class EmployeeRead(EmployeeCreate):
    id: UUID
    org_id: UUID
    state: str


class RobotModelCreate(ApiModel):
    vendor_id: UUID
    code: str = Field(min_length=1, max_length=100)
    machine_type: str = Field(min_length=1, max_length=100)
    capabilities: frozenset[str] = frozenset()


class RobotModelRead(RobotModelCreate):
    id: UUID


class RobotCreate(ApiModel):
    model_id: UUID
    serial: str = Field(min_length=1, max_length=160)
    asset_code: str = Field(min_length=1, max_length=100)
    state: str = "ready"


class RobotRead(RobotCreate):
    id: UUID


class PlacementCreate(ApiModel):
    robot_id: UUID
    local_code: str = Field(min_length=1, max_length=100)
    vendor_ref: str = Field(min_length=1, max_length=160)
    placed_at: datetime


class PlacementWithdraw(ApiModel):
    removed_at: datetime


class PlacementRead(PlacementCreate):
    id: UUID
    site_id: UUID
    removed_at: datetime | None


class ShiftRead(ApiModel):
    id: UUID
    site_id: UUID
    start_at: datetime
    end_at: datetime


class AssignmentCreate(ApiModel):
    item_id: UUID
    employee_id: UUID
    robot_id: UUID | None = None
    shift_id: UUID
    start_at: datetime
    end_at: datetime
    required_skill: str | None = None
    required_capability: str | None = None
    obligation_id: UUID | None = None


class AssignmentRead(AssignmentCreate):
    id: UUID
    site_id: UUID
    assigned_by: UUID
    state: str


class AssignmentReassign(ApiModel):
    employee_id: UUID
    robot_id: UUID | None = None


class RunCreate(ApiModel):
    placement_id: UUID
    source_id: UUID
    external_run: str = Field(min_length=1, max_length=200)
    start_at: datetime
    end_at: datetime | None = None
    status: str = Field(min_length=1, max_length=80)
    area_m2: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    minutes: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    warning: bool = False
    assignment_id: UUID | None = None


class RunRead(RunCreate):
    id: UUID
    site_id: UUID
    needs_reconciliation: bool
    obligation_recorded: bool


class RunReconcile(ApiModel):
    assignment_id: UUID


class RobotCommandCreate(ApiModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    assignment_id: UUID
    action: Literal["start", "pause", "resume", "stop"]
    request_id: UUID | None = None


class ReworkCreate(ApiModel):
    assignment_id: UUID
    location: str = Field(min_length=1, max_length=240)
    reason: str = Field(min_length=1, max_length=2000)


class ReworkAssign(ApiModel):
    handler_id: UUID


class ReworkVerify(ApiModel):
    passed: bool


class ReworkRead(ReworkCreate):
    id: UUID
    site_id: UUID
    created_by: UUID
    state: str
    handler_id: UUID | None
    completed_by: UUID | None
    reviewer_id: UUID | None


class MaintenanceCreate(ApiModel):
    placement_id: UUID
    reason: str = Field(min_length=1, max_length=2000)


class MaintenanceTest(ApiModel):
    result: str = Field(min_length=1, max_length=40)


class MaintenanceRead(MaintenanceCreate):
    id: UUID
    site_id: UUID
    technician_id: UUID
    state: str
    test_result: str | None
    returned_at: datetime | None
    accepted_by: UUID | None


class RobotStateUpdate(ApiModel):
    state: str = Field(min_length=1, max_length=40)


class RobotAvailabilityRead(ApiModel):
    robot_id: UUID
    state: str
    available: bool
    blocked_reason: str | None
    maintenance_id: UUID | None


class DeviceCreate(ApiModel):
    serial: str = Field(min_length=1, max_length=160)
    kind: str = Field(min_length=1, max_length=80)


class DeviceRead(DeviceCreate):
    id: UUID
    org_id: UUID
    state: str


class BindingCreate(ApiModel):
    device_id: UUID
    employee_id: UUID
    shift_id: UUID
    start_at: datetime
    end_at: datetime


class BindingRead(BindingCreate):
    id: UUID
    site_id: UUID
    issued_by: UUID
    state: str
    returned_at: datetime | None


class BindingReturn(ApiModel):
    returned_at: datetime
    lost: bool = False


class PositionIngest(ApiModel):
    """Already-coarsened location identifiers; raw coordinates are not accepted."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    binding_id: UUID
    source_id: UUID
    floor_id: UUID
    zone_id: UUID | None = None
    map_id: UUID | None = None
    calibrated: bool
    precision: str = Field(min_length=1, max_length=40)
    measured_at: datetime
    expires_at: datetime


class PositionRead(ApiModel):
    id: UUID
    site_id: UUID
    binding_id: UUID
    employee_id: UUID
    source_id: UUID
    floor_id: UUID
    zone_id: UUID | None
    map_id: UUID | None
    calibrated: bool
    precision: str
    measured_at: datetime
    received_at: datetime
    expires_at: datetime

"""Resource, assignment, run and location rules for UC 02."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID


class ResourcesRuleError(ValueError):
    """A resource operation violates a domain invariant."""


class ResourcesConflictError(ResourcesRuleError):
    """A resource write conflicts with an existing durable value."""


class ReworkState(StrEnum):
    OPEN = "open"
    ASSIGNED = "assigned"
    WAITING_REVIEW = "waiting_review"
    VERIFIED = "verified"


class BindingState(StrEnum):
    ACTIVE = "active"
    RETURNED = "returned"
    LOST = "lost"


def _aware(value: datetime, name: str) -> None:
    if value.utcoffset() is None:
        raise ResourcesRuleError(f"{name} phải có múi giờ")


def _valid_window(start_at: datetime, end_at: datetime, name: str) -> None:
    _aware(start_at, "thời điểm bắt đầu")
    _aware(end_at, "thời điểm kết thúc")
    if end_at <= start_at:
        raise ResourcesRuleError(f"khoảng thời gian {name} không hợp lệ")


def overlaps(a_start: datetime, a_end: datetime, b_start: datetime, b_end: datetime) -> bool:
    return a_start < b_end and b_start < a_end


@dataclass(frozen=True)
class Employee:
    id: UUID
    org_id: UUID
    code: str
    name: str
    skills: frozenset[str] = frozenset()
    state: str = "active"
    user_id: UUID | None = None


@dataclass(frozen=True)
class RobotModel:
    id: UUID
    vendor_id: UUID
    code: str
    machine_type: str
    capabilities: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Robot:
    id: UUID
    model_id: UUID
    serial: str
    asset_code: str
    state: str = "ready"


@dataclass(frozen=True)
class Placement:
    id: UUID
    site_id: UUID
    robot_id: UUID
    local_code: str
    vendor_ref: str
    placed_at: datetime
    removed_at: datetime | None = None


@dataclass(frozen=True)
class Shift:
    id: UUID
    site_id: UUID
    start_at: datetime
    end_at: datetime

    def __post_init__(self) -> None:
        _valid_window(self.start_at, self.end_at, "ca")


@dataclass(frozen=True)
class Roster:
    id: UUID
    site_id: UUID
    employee_id: UUID
    shift_id: UUID
    start_at: datetime
    end_at: datetime
    state: str = "active"


@dataclass(frozen=True)
class Assignment:
    id: UUID
    site_id: UUID
    item_id: UUID
    employee_id: UUID
    robot_id: UUID | None
    shift_id: UUID
    start_at: datetime
    end_at: datetime
    required_skill: str | None
    required_capability: str | None
    assigned_by: UUID
    obligation_id: UUID | None = None
    state: str = "assigned"


@dataclass(frozen=True)
class Run:
    id: UUID
    site_id: UUID
    placement_id: UUID
    source_id: UUID
    external_run: str
    start_at: datetime
    end_at: datetime | None
    status: str
    area_m2: Decimal | None
    minutes: Decimal | None
    warning: bool
    assignment_id: UUID | None = None
    needs_reconciliation: bool = True
    obligation_recorded: bool = False


@dataclass(frozen=True)
class Rework:
    id: UUID
    site_id: UUID
    assignment_id: UUID
    location: str
    reason: str
    created_by: UUID
    state: ReworkState = ReworkState.OPEN
    handler_id: UUID | None = None
    completed_by: UUID | None = None
    reviewer_id: UUID | None = None


@dataclass(frozen=True)
class Maintenance:
    id: UUID
    site_id: UUID
    placement_id: UUID
    technician_id: UUID
    reason: str
    state: str = "open"
    test_result: str | None = None
    returned_at: datetime | None = None
    accepted_by: UUID | None = None


@dataclass(frozen=True)
class WearableDevice:
    id: UUID
    org_id: UUID
    serial: str
    state: str = "ready"
    kind: str = "wristband"


@dataclass(frozen=True)
class Binding:
    id: UUID
    site_id: UUID
    device_id: UUID
    employee_id: UUID
    shift_id: UUID
    start_at: datetime
    end_at: datetime
    issued_by: UUID
    state: BindingState = BindingState.ACTIVE
    returned_at: datetime | None = None


@dataclass(frozen=True)
class Position:
    """Coarse current location only. Raw coordinates are deliberately absent."""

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


@dataclass(frozen=True)
class RobotCommand:
    id: UUID
    site_id: UUID
    assignment_id: UUID
    placement_id: UUID
    actor_id: UUID
    request_id: UUID
    action: str
    state: str = "disabled"

"""Domain records for central monitoring (UC 03)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from uuid import UUID


class OperationsRuleError(ValueError):
    pass


class IncidentKind(StrEnum):
    CLEANING = "cleaning"
    HYGIENE = "hygiene"
    DEVICE = "device"

    @classmethod
    def _missing_(cls, value: object):
        if isinstance(value, str):
            normalized = value.strip().casefold()
            return next((member for member in cls if member.value == normalized), None)
        return None


def _aware(value: datetime, name: str) -> None:
    if value.utcoffset() is None:
        raise OperationsRuleError(f"{name} phải có múi giờ")


@dataclass(frozen=True)
class FreshnessSource:
    id: UUID
    site_id: UUID
    code: str
    name: str
    period_s: int
    grace_s: int
    alert_rule_id: UUID | None
    last_measured_at: datetime | None = None
    last_received_at: datetime | None = None
    last_finalized_at: datetime | None = None
    endpoint_id: UUID | None = None
    kind: str = "operations"

    def __post_init__(self) -> None:
        if self.period_s <= 0 or self.grace_s < 0:
            raise OperationsRuleError("chu kỳ phải lớn hơn 0 và thời gian ân hạn không được âm")
        for value, name in (
            (self.last_measured_at, "thời điểm đo"), (self.last_received_at, "thời điểm nhận"),
            (self.last_finalized_at, "thời điểm chốt"),
        ):
            if value is not None:
                _aware(value, name)


@dataclass(frozen=True)
class FreshnessCheck:
    id: UUID
    site_id: UUID
    source_id: UUID
    expected_at: datetime
    last_measure: datetime | None
    result: str
    alert_suppressed: bool = False
    suppression_reason: str | None = None


@dataclass(frozen=True)
class Freshness:
    source_id: UUID
    code: str
    name: str
    state: str
    checked_at: datetime
    last_measured_at: datetime | None
    last_received_at: datetime | None
    last_finalized_at: datetime | None
    alert_suppressed: bool = False
    alert_suppression_reason: str | None = None


@dataclass(frozen=True)
class AlertRule:
    id: UUID
    site_id: UUID
    code: str
    source_kind: str
    severity: str
    ack_seconds: int
    recipients: frozenset[UUID]
    enabled: bool = True
    threshold: dict[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.ack_seconds <= 0:
            raise OperationsRuleError("hạn xác nhận phải lớn hơn 0")
        if self.enabled and not self.recipients:
            raise OperationsRuleError("quy tắc đang bật phải có ít nhất một người nhận")


@dataclass(frozen=True)
class Alert:
    id: UUID
    site_id: UUID
    rule_id: UUID
    fingerprint: str
    first_at: datetime
    last_at: datetime
    count: int
    state: str
    ack_due: datetime
    owner_id: UUID | None = None


@dataclass(frozen=True)
class Signal:
    id: UUID
    site_id: UUID
    alert_id: UUID
    event_key: str
    at: datetime
    source_id: UUID | None
    summary: str


@dataclass(frozen=True)
class Receipt:
    id: UUID
    site_id: UUID
    alert_id: UUID
    recipient_id: UUID
    state: str = "pending"
    received_at: datetime | None = None


@dataclass(frozen=True)
class Incident:
    id: UUID
    site_id: UUID
    code: str
    kind: str
    assignee_id: UUID
    due_at: datetime
    state: str = "assigned"
    alert_id: UUID | None = None
    order_id: UUID | None = None
    placement_id: UUID | None = None
    requires_confirmation: bool = False
    confirmed_by_id: UUID | None = None
    confirmed_at: datetime | None = None
    closed_by_id: UUID | None = None
    closed_at: datetime | None = None


@dataclass(frozen=True)
class IncidentAction:
    id: UUID
    site_id: UUID
    incident_id: UUID
    actor_id: UUID
    at: datetime
    action: str
    note: str
    file_id: UUID | None = None


@dataclass(frozen=True)
class DashboardSnapshot:
    site_id: UUID
    sampled_at: datetime
    tickets: dict[str, int]
    open_alerts: int
    stale_sources: int
    low_stock: int
    faulty_robots: int = 0


@dataclass(frozen=True)
class ReportComparison:
    id: UUID
    site_id: UUID
    as_of: datetime
    metrics: dict[str, int | float | None]


@dataclass(frozen=True)
class ReportJob:
    id: UUID
    site_id: UUID
    creator_id: UUID
    from_day: date
    to_day: date
    as_of: datetime
    scope_kind: str | None
    scope_id: UUID | None
    actual: dict[str, int | float | None]
    comparison: dict[str, int | float | None]
    differences: dict[str, int | float | None]
    units: dict[str, str]


@dataclass(frozen=True)
class ReportExport:
    id: UUID
    job_id: UUID
    requester_id: UUID
    format: str
    requested_at: datetime
    content: str


@dataclass(frozen=True)
class CrossSiteSiteSummary:
    site_id: UUID
    sampled_at: datetime
    due: int | None
    open_alerts: int | None
    stale_sources: int | None
    low_stock: int | None
    faulty_robots: int | None
    missing_sources: tuple[str, ...]


@dataclass(frozen=True)
class StaffLocation:
    site_id: UUID
    employee_id: UUID
    floor_id: UUID
    zone_id: UUID | None
    measured_at: datetime
    expires_at: datetime


@dataclass(frozen=True)
class EmployeeDetail:
    site_id: UUID
    employee_id: UUID
    code: str
    name: str
    state: str


@dataclass(frozen=True)
class RobotDetail:
    site_id: UUID
    robot_id: UUID
    placement_id: UUID
    local_code: str
    state: str
    available: bool
    blocked_reason: str | None


@dataclass(frozen=True)
class ZoneMapSource:
    zone_id: UUID
    name: str
    state: str
    polygon: tuple[tuple[float, float], ...] | None = None


@dataclass(frozen=True)
class FloorMapSource:
    site_id: UUID
    floor_id: UUID
    revision: int
    calibrated: bool
    zones: tuple[ZoneMapSource, ...]


@dataclass(frozen=True)
class ZoneMap:
    zone_id: UUID
    name: str
    state: str
    polygon: tuple[tuple[float, float], ...] | None


@dataclass(frozen=True)
class FloorMap:
    site_id: UUID
    floor_id: UUID
    revision: int
    calibrated: bool
    zones: tuple[ZoneMap, ...]
    markers_available: bool
    markers_reason: str | None


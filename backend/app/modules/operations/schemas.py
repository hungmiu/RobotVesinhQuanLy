"""HTTP schemas for the operations module."""

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, Field

from .domain import IncidentKind


class FreshnessRead(BaseModel):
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


class SignalCreate(BaseModel):
    rule_id: UUID
    event_key: str = Field(min_length=1, max_length=200)
    fingerprint: str = Field(min_length=1, max_length=200)
    summary: str = Field(min_length=1, max_length=1000)
    source_id: UUID | None = None


class AlertRead(BaseModel):
    id: UUID
    site_id: UUID
    rule_id: UUID
    fingerprint: str
    first_at: datetime
    last_at: datetime
    count: int
    state: str
    ack_due: datetime
    owner_id: UUID | None
    ack_overdue: bool


class AlertAckRead(AlertRead):
    received_at: datetime


class DashboardRead(BaseModel):
    site_id: UUID
    sampled_at: datetime
    tickets: dict[str, int]
    open_alerts: int
    stale_sources: int
    low_stock: int
    faulty_robots: int


class IncidentCreate(BaseModel):
    code: str = Field(min_length=1, max_length=80)
    kind: IncidentKind
    assignee_id: UUID
    due_at: datetime
    alert_id: UUID | None = None
    order_id: UUID | None = None
    placement_id: UUID | None = None


class IncidentActionCreate(BaseModel):
    action: str = Field(min_length=1, max_length=80)
    note: str = Field(min_length=1, max_length=2000)
    file_id: UUID | None = None


class IncidentRead(BaseModel):
    id: UUID
    site_id: UUID
    code: str
    kind: IncidentKind
    assignee_id: UUID
    due_at: datetime
    state: str
    alert_id: UUID | None
    order_id: UUID | None
    placement_id: UUID | None
    requires_confirmation: bool
    confirmed_by_id: UUID | None
    confirmed_at: datetime | None
    closed_by_id: UUID | None
    closed_at: datetime | None


class IncidentActionRead(BaseModel):
    id: UUID
    site_id: UUID
    incident_id: UUID
    actor_id: UUID
    at: datetime
    action: str
    note: str
    file_id: UUID | None


class StaffLocationRead(BaseModel):
    site_id: UUID
    employee_id: UUID
    floor_id: UUID
    zone_id: UUID | None
    measured_at: datetime
    expires_at: datetime


class EmployeeDetailRead(BaseModel):
    site_id: UUID
    employee_id: UUID
    code: str
    name: str
    state: str


class RobotDetailRead(BaseModel):
    site_id: UUID
    robot_id: UUID
    placement_id: UUID
    local_code: str
    state: str
    available: bool
    blocked_reason: str | None


class ZoneMapRead(BaseModel):
    zone_id: UUID
    name: str
    state: str
    polygon: list[tuple[float, float]] | None


class FloorMapRead(BaseModel):
    site_id: UUID
    floor_id: UUID
    revision: int
    calibrated: bool
    zones: list[ZoneMapRead]
    markers_available: bool
    markers_reason: str | None


class ReportCreate(BaseModel):
    from_day: date
    to_day: date
    scope_kind: str | None = Field(default=None, pattern="^(floor|zone|robot)$")
    scope_id: UUID | None = None


class ReportRead(BaseModel):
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


class ReportExportRead(BaseModel):
    id: UUID
    job_id: UUID
    format: str
    requested_at: datetime
    content_url: str


class CrossSiteSiteSummaryRead(BaseModel):
    site_id: UUID
    sampled_at: datetime
    due: int | None
    open_alerts: int | None
    stale_sources: int | None
    low_stock: int | None
    faulty_robots: int | None
    missing_sources: list[str]


class CrossSiteOverviewRead(BaseModel):
    sampled_at: datetime
    assigned_site_count: int
    complete_site_count: int
    coverage_ratio: float
    totals: dict[str, int | None]
    coverage_by_metric: dict[str, int]
    sites: list[CrossSiteSiteSummaryRead]


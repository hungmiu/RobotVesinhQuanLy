"""Pydantic request/response models for cleaning endpoints."""

from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ZoneVersionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    area_m2: Decimal = Field(gt=0)
    surface: str = Field(min_length=1, max_length=40)
    valid_from: datetime
    valid_to: datetime | None = None
    hours: list[tuple[time, time]] = []
    polygon: list[tuple[Decimal, Decimal]] | None = None


class ZoneVersionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    zone_id: UUID
    name: str
    area_m2: Decimal
    surface: str
    valid_from: datetime
    valid_to: datetime | None
    hours: list[tuple[time, time]]


class PlanCreate(BaseModel):
    zone_id: UUID
    freq: Literal["daily", "weekly"]
    times: list[time] = Field(min_length=1)
    duration_minutes: int = Field(gt=0, le=1440)
    weekdays: list[int] = []
    first_day: date
    last_day: date
    exclusions: list[date] = []


class PlanRead(BaseModel):
    id: UUID
    zone_id: UUID
    owner_id: UUID
    state: str
    approver_id: UUID | None
    first_day: date
    last_day: date


class PublishRead(BaseModel):
    created: int
    skipped: int
    conflicts: list[str]


class OrderCreate(BaseModel):
    zone_id: UUID
    source: Literal["adhoc", "complaint"]
    start_at: datetime
    due_at: datetime
    required_evidence: int = Field(default=0, ge=0, le=50)


class OrderRead(BaseModel):
    id: UUID
    zone_id: UUID
    source: str
    state: str
    start_at: datetime
    due_at: datetime
    plan_id: UUID | None
    assignees: list[UUID]
    required_evidence: int
    pending_receiver: UUID | None = None
    ver: int


class ItemCreate(BaseModel):
    mandatory: bool = True


class ItemRead(BaseModel):
    id: UUID
    order_id: UUID
    mandatory: bool
    progress: Decimal
    ver: int
    rework_open: bool
    evidence_count: int


class VerifyComplaint(BaseModel):
    valid: bool


class AssignBody(BaseModel):
    assignees: list[UUID] = Field(min_length=1)


class ProgressUpdate(BaseModel):
    expected_ver: int
    progress: Decimal = Field(ge=0, le=1)


class InspectBody(BaseModel):
    accepted: bool
    rework_item_ids: list[UUID] = []


class HandoverBody(BaseModel):
    receiver_id: UUID | None = None


class HandoverResult(BaseModel):
    order: OrderRead
    pending: bool  # đã ghi nhận đề xuất, chờ người nhận xác nhận
    notify_manager: bool


class ComplaintCreate(BaseModel):
    zone_id: UUID


class ProgressRead(BaseModel):
    order_id: UUID
    progress: Decimal


HandoverSummary = dict[str, list[OrderRead]]

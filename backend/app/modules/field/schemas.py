"""API schemas for field assignments and check-ins."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class AssignmentRead(BaseModel):
    id: UUID
    order_id: UUID
    zone_id: UUID
    ver: int
    state: str
    response_note: str | None
    due_at: datetime | None
    title: str


class AssignmentResponse(BaseModel):
    decision: Literal["accepted", "rejected"]
    expected_ver: int = Field(ge=1)
    reason: str | None = Field(default=None, max_length=1000)


class CheckinCreate(BaseModel):
    checkpoint_code: str = Field(min_length=1, max_length=128)
    happened_at: datetime | None = None


class CheckinRead(BaseModel):
    id: UUID
    assignment_id: UUID
    checkpoint_id: UUID
    actor_user_id: UUID
    device_id: UUID
    method: str
    at: datetime
    ver: int


class EvidenceRead(BaseModel):
    id: UUID
    assignment_id: UUID
    zone_id: UUID
    file_id: UUID
    kind: str
    captured_at: datetime
    uploaded_by_id: UUID
    digest: str
    size_bytes: int
    mime: str
    idempotency_key: UUID
    state: str
    ver: int


class InspectionCreate(BaseModel):
    verdict: Literal["passed", "failed"]
    checklist: dict[str, object]


class InspectionRead(BaseModel):
    id: UUID
    order_id: UUID
    attempt: int
    inspector_id: UUID
    verdict: str
    checklist: dict[str, object]
    at: datetime


class InspectionOutcomeRead(BaseModel):
    inspection: InspectionRead
    first_inspection: InspectionRead


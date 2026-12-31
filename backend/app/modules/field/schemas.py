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


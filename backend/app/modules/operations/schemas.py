"""HTTP schemas for the operations module."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class FreshnessRead(BaseModel):
    source_id: UUID
    code: str
    name: str
    state: str
    checked_at: datetime
    last_measured_at: datetime | None
    last_received_at: datetime | None
    last_finalized_at: datetime | None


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


class AlertAckRead(AlertRead):
    received_at: datetime


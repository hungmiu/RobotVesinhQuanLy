"""Pydantic request and response models for contract endpoints."""

from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ApiModel(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class CustomerCreate(ApiModel):
    code: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=240)


class CustomerRead(CustomerCreate):
    id: UUID
    org_id: UUID


class ContractCreate(ApiModel):
    customer_id: UUID
    code: str = Field(min_length=1, max_length=100)
    start: date
    end: date
    site_ids: frozenset[UUID] = Field(min_length=1)


class ContractRead(ContractCreate):
    id: UUID
    state: str


class TermCreate(ApiModel):
    file_id: UUID
    valid_from: datetime
    valid_to: datetime | None = None


class TermRead(TermCreate):
    id: UUID
    contract_id: UUID
    revision: int
    state: Literal["draft", "approved"]
    maker_id: UUID | None = None
    approved_by_id: UUID | None = None


class CadenceCreate(ApiModel):
    freq: Literal["daily", "weekly"]
    times: tuple[time, ...] = Field(min_length=1)
    duration_minutes: int = Field(gt=0, le=1440)
    weekdays: tuple[int, ...] = ()

    @model_validator(mode="after")
    def validate_weekdays(self):
        if self.freq == "weekly" and (not self.weekdays or any(day not in range(7) for day in self.weekdays)):
            raise ValueError("lịch tuần cần ít nhất một ngày hợp lệ (0..6)")
        return self


class ObligationCreate(ApiModel):
    term_id: UUID
    zone_version_id: UUID
    service_id: UUID
    code: str = Field(min_length=1, max_length=100)
    unit: str = Field(min_length=1, max_length=40)
    qty: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    cadence: CadenceCreate
    criteria: dict[str, object] = Field(default_factory=dict)


class ObligationRead(ApiModel):
    id: UUID
    site_id: UUID
    term_id: UUID
    zone_version_id: UUID
    service_id: UUID
    code: str
    unit: str
    qty: Decimal
    cadence: CadenceCreate
    criteria: dict[str, object]
    maker_id: UUID
    state: Literal["draft", "approved"]
    approved_by_id: UUID | None = None


class ObligationDecision(ApiModel):
    approve: Literal[True] = True


class SchedulePreviewRequest(ApiModel):
    first_day: date
    last_day: date


class OccurrenceRead(ApiModel):
    id: UUID
    site_id: UUID
    obligation_id: UUID
    slot_at: datetime
    due_at: datetime
    qty: Decimal
    state: str


class SchedulePreviewRead(ApiModel):
    created: int
    existing: int
    needs_change: int
    conflicts: tuple[str, ...]
    occurrences: tuple[OccurrenceRead, ...]
    obsolete_occurrence_ids: tuple[UUID, ...]


class SettlementCreate(ApiModel):
    contract_id: UUID
    period_start: date
    period_end: date


class SettlementLineUpdate(ApiModel):
    occurrence_id: UUID
    accepted_qty: Decimal = Field(ge=0, max_digits=18, decimal_places=4)
    reason: str | None = Field(default=None, max_length=1000)


class SettlementLinesUpdate(ApiModel):
    lines: tuple[SettlementLineUpdate, ...]


class SettlementLineRead(ApiModel):
    id: UUID
    settlement_id: UUID
    occurrence_id: UUID
    due_qty: Decimal
    accepted_qty: Decimal
    unit: str
    basis: dict[str, object]
    reason: str | None = None


class ConfirmationCreate(ApiModel):
    side: Literal["customer", "provider"]
    decision: Literal["confirm", "return"]
    reason: str | None = Field(default=None, max_length=1000)


class ConfirmationRead(ApiModel):
    id: UUID
    settlement_id: UUID
    side: str
    actor_id: UUID
    revision: int
    decision: str
    at: datetime
    reason: str | None = None


class SettlementRead(ApiModel):
    id: UUID
    site_id: UUID
    contract_id: UUID
    period_start: date
    period_end: date
    revision: int
    state: str
    maker_id: UUID
    previous_id: UUID | None = None
    lines: tuple[SettlementLineRead, ...] = ()
    confirmations: tuple[ConfirmationRead, ...] = ()


class SettlementReopen(ApiModel):
    reason: str = Field(min_length=1, max_length=1000)

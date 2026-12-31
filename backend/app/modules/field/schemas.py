"""API schemas for field assignments and check-ins."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

MAX_SYNC_EVIDENCE_OPERATIONS = 8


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


class CheckinRead(BaseModel):
    id: UUID
    assignment_id: UUID
    checkpoint_id: UUID
    actor_user_id: UUID
    device_id: UUID
    method: str
    at: datetime
    received_at: datetime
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


class OfflineOperationCreate(BaseModel):
    op_id: UUID
    assignment_id: UUID
    base_ver: int = Field(ge=1)
    kind: str = Field(min_length=1, max_length=32)
    payload: dict[str, object] = Field(default_factory=dict)
    happened_at: datetime


class OfflineSyncCreate(BaseModel):
    client_id: UUID
    operations: list[OfflineOperationCreate] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def limit_evidence_count(self):
        if sum(operation.kind == "evidence" for operation in self.operations) > MAX_SYNC_EVIDENCE_OPERATIONS:
            raise ValueError(f"offline sync allows at most {MAX_SYNC_EVIDENCE_OPERATIONS} evidence operations")
        return self


class OfflinePackageRead(BaseModel):
    site_id: UUID
    user_id: UUID
    client_id: UUID
    generated_at: datetime
    assignments: list[AssignmentRead]


class SyncResultRead(BaseModel):
    op_id: UUID
    state: str
    reason: str | None
    current_ver: int | None
    result: dict[str, object] | None
    replayed: bool
    code: str | None = None


class OfflineSyncRead(BaseModel):
    client_id: UUID
    results: list[SyncResultRead]


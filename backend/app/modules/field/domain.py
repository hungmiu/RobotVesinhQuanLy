"""Domain records for mobile field work (UC 04)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.modules.admin.domain import Grant


class FieldConflictError(ValueError):
    """A field-work idempotency key or immutable row identity conflicts."""


class FieldRuleError(ValueError):
    """A stored value or reference violates a field-work rule."""


@dataclass(frozen=True)
class FieldAccessContext:
    """Identity and authorization data loaded from the authenticated server session."""

    user_id: UUID
    site_id: UUID
    grants: list[Grant]
    now: datetime
    session_site_ids: frozenset[UUID]
    org_id: UUID | None = None
    device_id: UUID | None = None


@dataclass(frozen=True)
class FieldAssignment:
    id: UUID
    site_id: UUID
    order_id: UUID
    zone_id: UUID
    ver: int
    owner_employee_id: UUID
    owner_user_id: UUID
    team_user_ids: frozenset[UUID] = frozenset()
    state: str = "assigned"
    response_note: str | None = None
    due_at: datetime | None = None
    title: str = "Phần việc vệ sinh"


@dataclass(frozen=True)
class Checkpoint:
    id: UUID
    site_id: UUID
    zone_id: UUID
    code: str
    valid_from: datetime
    valid_to: datetime
    state: str


@dataclass(frozen=True)
class FieldCheckin:
    id: UUID
    site_id: UUID
    assignment_id: UUID
    checkpoint_id: UUID
    actor_user_id: UUID
    device_id: UUID
    method: str
    at: datetime
    received_at: datetime
    ver: int = 1


@dataclass(frozen=True)
class FieldEvidence:
    id: UUID
    site_id: UUID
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
    state: str = "ready"
    ver: int = 1


@dataclass(frozen=True)
class FieldInspection:
    id: UUID
    site_id: UUID
    order_id: UUID
    attempt: int
    inspector_id: UUID
    verdict: str
    checklist: dict[str, object]
    at: datetime


@dataclass(frozen=True)
class InspectionOutcome:
    inspection: FieldInspection
    first_inspection: FieldInspection


@dataclass(frozen=True)
class StoredFile:
    id: UUID
    mime: str
    size_bytes: int
    digest: str


@dataclass(frozen=True)
class SyncReceipt:
    site_id: UUID
    actor_id: UUID
    client_id: UUID
    op_id: UUID
    assignment_id: UUID
    base_ver: int
    kind: str
    body_hash: str
    happened_at: datetime
    received_at: datetime
    state: str
    result: dict[str, object]


@dataclass(frozen=True)
class OfflineOperation:
    op_id: UUID
    assignment_id: UUID
    base_ver: int
    kind: str
    payload: dict[str, object]
    happened_at: datetime


@dataclass(frozen=True)
class SyncResult:
    op_id: UUID
    state: str
    reason: str | None = None
    current_ver: int | None = None
    result: dict[str, object] | None = None
    replayed: bool = False
    code: str | None = None


@dataclass(frozen=True)
class OfflinePackage:
    site_id: UUID
    user_id: UUID
    client_id: UUID
    generated_at: datetime
    assignments: tuple[FieldAssignment, ...]


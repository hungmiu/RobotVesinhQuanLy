from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from .domain import GrantRecord


class ScopeIn(BaseModel):
    kind: str
    id: UUID | None = None


class GrantCreate(BaseModel):
    user_id: UUID
    role: str
    scopes: list[ScopeIn] = Field(min_length=1)
    explicit_permissions: list[str] = []
    denied_permissions: list[str] = []
    valid_from: datetime | None = None
    valid_to: datetime | None = None

    @field_validator("valid_from", "valid_to")
    @classmethod
    def _aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("thời điểm phải có múi giờ")
        return value


class DecisionIn(BaseModel):
    decision: str
    reason: str | None = None


class ScopeRead(BaseModel):
    kind: str
    id: UUID | None


class GrantRead(BaseModel):
    id: UUID
    site_id: UUID
    user_id: UUID
    role: str
    state: str
    policy_ver: int
    valid_from: datetime
    valid_to: datetime | None
    scopes: list[ScopeRead]
    explicit_permissions: list[str]
    denied_permissions: list[str]
    maker_id: UUID
    decision: str
    reviewer_id: UUID | None
    reason: str | None

    @classmethod
    def of(cls, g: GrantRecord) -> "GrantRead":
        return cls(id=g.id, site_id=g.site_id, user_id=g.user_id, role=g.role.value, state=g.state,
                   policy_ver=g.policy_ver, valid_from=g.valid_from, valid_to=g.valid_to,
                   scopes=[ScopeRead(kind=k, id=i) for k, i in sorted(g.scopes, key=lambda s: (s[0], str(s[1])))],
                   explicit_permissions=sorted(g.explicit), denied_permissions=sorted(g.denied),
                   maker_id=g.maker_id, decision=g.decision, reviewer_id=g.reviewer_id, reason=g.reason)

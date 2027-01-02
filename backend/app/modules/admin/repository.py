"""Kho grant: Protocol + bản bộ nhớ. Mọi phương thức có site_id; thao tác ghi chạy trọn vẹn dưới khóa (cơ sở, người hưởng)
để kiểm tra loại trừ quyền và đổi trạng thái không thể chạy đua."""
from collections.abc import Callable
from datetime import datetime
from threading import RLock
from typing import Protocol
from uuid import UUID

from .domain import AdminConflictError, AdminNotFoundError, GrantRecord

Validate = Callable[[frozenset[str]], None]
Mutate = Callable[[GrantRecord, frozenset[str]], GrantRecord]


class AdminRepository(Protocol):
    def user_state(self, user_id: UUID) -> str | None: ...

    def create_request(self, record: GrantRecord, now: datetime, validate: Validate) -> GrantRecord:
        """Chèn grant pending + phiếu duyệt; validate(held_explicit của người hưởng tại cơ sở) chạy dưới khóa."""

    def mutate(self, site_id: UUID, grant_id: UUID, now: datetime, fn: Mutate, actor_id: UUID,
               action: str) -> GrantRecord:
        """Đọc grant dưới khóa, fn(record, held_explicit của các grant khác cùng người/cơ sở) trả bản ghi mới rồi lưu
        và ghi audit (actor_id, action) cùng giao dịch."""

    def get(self, site_id: UUID, grant_id: UUID) -> GrantRecord | None: ...

    def list(self, site_id: UUID, user_id: UUID | None = None, state: str | None = None) -> list[GrantRecord]: ...


class InMemoryAdminRepository:
    def __init__(self) -> None:
        self._grants: dict[UUID, GrantRecord] = {}
        self._order: list[UUID] = []
        self._users: dict[UUID, str] = {}
        self._lock = RLock()
        self.audit: list[tuple] = []  # (site_id, actor_id, action, grant_id, result)

    def add_user(self, user_id: UUID, state: str = "active") -> None:
        self._users[user_id] = state

    def user_state(self, user_id: UUID) -> str | None:
        return self._users.get(user_id)

    def _held(self, site_id: UUID, user_id: UUID, now: datetime, exclude: UUID | None) -> frozenset[str]:
        held: set[str] = set()
        for g in self._grants.values():
            if g.site_id == site_id and g.user_id == user_id and g.id != exclude and g.holds_now(now):
                held |= g.explicit
        return frozenset(held)

    def create_request(self, record: GrantRecord, now: datetime, validate: Validate) -> GrantRecord:
        with self._lock:
            if record.id in self._grants:
                raise AdminConflictError("grant đã tồn tại")
            validate(self._held(record.site_id, record.user_id, now, None))
            self._grants[record.id] = record
            self._order.append(record.id)
            self.audit.append((record.site_id, record.maker_id, "grant.request", record.id, record.state))
            return record

    def mutate(self, site_id: UUID, grant_id: UUID, now: datetime, fn: Mutate, actor_id: UUID,
               action: str) -> GrantRecord:
        with self._lock:
            current = self._grants.get(grant_id)
            if current is None or current.site_id != site_id:
                raise AdminNotFoundError("không tìm thấy grant")
            updated = fn(current, self._held(site_id, current.user_id, now, grant_id))
            self._grants[grant_id] = updated
            self.audit.append((site_id, actor_id, action, grant_id, updated.state))
            return updated

    def get(self, site_id: UUID, grant_id: UUID) -> GrantRecord | None:
        g = self._grants.get(grant_id)
        return g if g is not None and g.site_id == site_id else None

    def list(self, site_id: UUID, user_id: UUID | None = None, state: str | None = None) -> list[GrantRecord]:
        return [self._grants[i] for i in self._order
                if self._grants[i].site_id == site_id and (user_id is None or self._grants[i].user_id == user_id)
                and (state is None or self._grants[i].state == state)]

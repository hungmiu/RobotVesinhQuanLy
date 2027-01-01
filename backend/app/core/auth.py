"""Xác thực phía server (UC 07.02): danh tính chỉ lấy từ phiên lưu ở máy chủ.

Client chỉ gửi token phiên (Authorization: Bearer) và cơ sở muốn làm việc (X-Site-Id). Cơ sở phải nằm trong
site_ids của phiên; vai trò/quyền luôn lấy từ grants ở kho, không bao giờ từ header của client.
"""
import hashlib
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.admin.domain import Grant, Session, session_valid


class AuthError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


@dataclass(frozen=True)
class SessionRecord:
    session: Session
    org_id: UUID | None = None  # chỉ dùng cho bản in-memory; bản PostgreSQL tra theo cơ sở (org_for_site)


@dataclass(frozen=True)
class AccessContext:
    user_id: UUID
    org_id: UUID
    site_id: UUID
    grants: list[Grant]
    now: datetime
    session_site_ids: frozenset[UUID] = frozenset()  # cơ sở mà phiên này được phép (từ grant còn hiệu lực)


class AuthRepository(Protocol):
    def get_session(self, token_hash: str) -> SessionRecord | None: ...

    def grants_for(self, user_id: UUID) -> list[Grant]: ...

    def org_for_site(self, site_id: UUID) -> UUID | None: ...


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class InMemoryAuthRepository:
    """Dùng cho test; bản PostgreSQL (iam.sessions, iam.grants) thay thế khi có DB."""

    def __init__(self) -> None:
        self._sessions: dict[str, SessionRecord] = {}
        self._grants: list[Grant] = []
        self._site_orgs: dict[UUID, UUID] = {}
        self._users: dict[tuple[str, str], tuple[UUID, str]] = {}

    def add_user(self, issuer: str, subject: str, user_id: UUID, state: str = "active") -> None:
        self._users[(issuer, subject)] = (user_id, state)

    def find_active_user(self, issuer: str, subject: str) -> UUID | None:
        found = self._users.get((issuer, subject))
        return found[0] if found and found[1] == "active" else None

    def create_session(self, user_id: UUID, token_hash: str, expires_at: datetime) -> None:
        # Như bản PostgreSQL: cơ sở của phiên = grant còn hiệu lực tại thời điểm tra cứu (ở đây chụp lúc cấp).
        sites = {g.site_id for g in self._grants if g.user_id == user_id and g.state == "active"}
        self._sessions[token_hash] = SessionRecord(Session(user_id, expires_at, None, sites))

    def revoke_session(self, token_hash: str, now: datetime) -> bool:
        record = self._sessions.get(token_hash)
        if record is None or record.session.revoked_at is not None:
            return False
        record.session.revoked_at = now
        return True

    def revoke_user_sessions(self, user_id: UUID, now: datetime) -> int:
        n = 0
        for record in self._sessions.values():
            if record.session.user_id == user_id and record.session.revoked_at is None:
                record.session.revoked_at = now
                n += 1
        return n

    def add_session(self, token: str, record: SessionRecord) -> None:
        self._sessions[hash_token(token)] = record
        if record.org_id is not None:
            for site in record.session.site_ids:
                self._site_orgs[site] = record.org_id

    def add_grant(self, grant: Grant) -> None:
        self._grants.append(grant)

    def get_session(self, token_hash: str) -> SessionRecord | None:
        return self._sessions.get(token_hash)

    def grants_for(self, user_id: UUID) -> list[Grant]:
        return [g for g in self._grants if g.user_id == user_id]

    def org_for_site(self, site_id: UUID) -> UUID | None:
        return self._site_orgs.get(site_id)


def resolve_access(repo: AuthRepository, authorization: str | None, site_header: str | None,
                   now: datetime) -> AccessContext:
    if not authorization or not authorization.startswith("Bearer ") or not authorization[7:].strip():
        raise AuthError(401, "thiếu token phiên")
    record = repo.get_session(hash_token(authorization[7:].strip()))
    if record is None or not session_valid(record.session, now):
        raise AuthError(401, "phiên không hợp lệ hoặc đã bị thu hồi")
    try:
        site_id = UUID(site_header or "")
    except ValueError:
        raise AuthError(400, "thiếu hoặc sai X-Site-Id") from None
    if not session_valid(record.session, now, site_id):
        raise AuthError(403, "phiên không có quyền ở cơ sở này")
    org_id = repo.org_for_site(site_id)
    if org_id is None:
        raise AuthError(403, "cơ sở không thuộc tổ chức nào")
    return AccessContext(record.session.user_id, org_id, site_id, repo.grants_for(record.session.user_id), now,
                         frozenset(record.session.site_ids))

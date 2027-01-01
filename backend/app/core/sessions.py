"""Cấp và thu hồi phiên phía máy chủ (UC 07.02).

Máy chủ không lưu mật khẩu: danh tính do một IdentityVerifier (OIDC/SSO, cắm vào sau) xác minh thành (issuer, subject)
khớp iam.users. Token phiên là chuỗi ngẫu nhiên 256 bit, chỉ lưu SHA-256; tập cơ sở của phiên luôn suy ra từ grant
còn hiệu lực, client không chọn được.
"""
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol
from uuid import UUID

from app.core.auth import AuthError, AuthRepository, hash_token

DEFAULT_TTL = timedelta(hours=8)
MAX_TTL = timedelta(hours=24)


class IdentityVerifier(Protocol):
    def verify(self, credential: str) -> tuple[str, str] | None:
        """Trả (issuer, subject) nếu thông tin xác thực hợp lệ, ngược lại None."""


class SessionStore(AuthRepository, Protocol):
    def find_active_user(self, issuer: str, subject: str) -> UUID | None: ...

    def create_session(self, user_id: UUID, token_hash: str, expires_at: datetime) -> None: ...

    def revoke_session(self, token_hash: str, now: datetime) -> bool: ...

    def revoke_user_sessions(self, user_id: UUID, now: datetime) -> int: ...


@dataclass(frozen=True)
class IssuedSession:
    token: str
    expires_at: datetime
    site_ids: frozenset[UUID]


def _active_sites(store: AuthRepository, user_id: UUID, now: datetime) -> frozenset[UUID]:
    return frozenset(
        g.site_id for g in store.grants_for(user_id)
        if g.state == "active" and g.valid_from <= now and (g.valid_to is None or now < g.valid_to)
    )


def issue_session(store: SessionStore, verifier: IdentityVerifier, credential: str, now: datetime,
                  ttl: timedelta = DEFAULT_TTL) -> IssuedSession:
    if ttl <= timedelta(0) or ttl > MAX_TTL:
        raise ValueError("thời hạn phiên phải trong (0, 24h]")
    identity = verifier.verify(credential)
    if identity is None:
        raise AuthError(401, "thông tin xác thực không hợp lệ")
    user_id = store.find_active_user(*identity)
    if user_id is None:  # không phân biệt "không có tài khoản" với "bị khóa" để không lộ tài khoản
        raise AuthError(401, "thông tin xác thực không hợp lệ")
    sites = _active_sites(store, user_id, now)
    if not sites:
        raise AuthError(403, "tài khoản chưa có quyền tại cơ sở nào")
    token = secrets.token_urlsafe(32)
    expires_at = now + ttl
    store.create_session(user_id, hash_token(token), expires_at)
    return IssuedSession(token, expires_at, sites)

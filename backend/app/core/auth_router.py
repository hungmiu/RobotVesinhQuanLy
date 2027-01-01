"""Endpoint đăng nhập/đăng xuất: cấp phiên phía máy chủ từ danh tính đã được IdentityVerifier xác minh.

Chưa cấu hình verifier hoặc kho phiên thì fail closed 503 (không có đường đăng nhập mặc định).
"""
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.core.auth import AuthError, hash_token
from app.core.sessions import DEFAULT_TTL, IssuedSession, issue_session

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginBody(BaseModel):
    credential: str = Field(min_length=1, max_length=8192)


class LoginResult(BaseModel):
    token: str
    expires_at: datetime
    site_ids: list[str]
    token_type: str = "Bearer"


def _deps(request: Request):
    store = getattr(request.app.state, "session_store", None)
    verifier = getattr(request.app.state, "identity_verifier", None)
    if store is None or verifier is None:
        raise HTTPException(status_code=503, detail="đăng nhập chưa được cấu hình")
    return store, verifier


@router.post("/login", response_model=LoginResult)
def login(body: LoginBody, request: Request) -> LoginResult:
    store, verifier = _deps(request)
    try:
        issued: IssuedSession = issue_session(store, verifier, body.credential, datetime.now(timezone.utc), DEFAULT_TTL)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    except Exception as exc:  # lỗi hạ tầng/verifier: fail closed, không lộ chi tiết
        logger.exception("login backend failure")
        raise HTTPException(status_code=503, detail="dịch vụ đăng nhập tạm thời không khả dụng") from exc
    return LoginResult(token=issued.token, expires_at=issued.expires_at,
                       site_ids=sorted(str(s) for s in issued.site_ids))


@router.post("/logout", status_code=204)
def logout(request: Request) -> None:
    store, _ = _deps(request)
    header = request.headers.get("Authorization") or ""
    if not header.startswith("Bearer ") or not header[7:].strip():
        raise HTTPException(status_code=401, detail="thiếu token phiên")
    store.revoke_session(hash_token(header[7:].strip()), datetime.now(timezone.utc))

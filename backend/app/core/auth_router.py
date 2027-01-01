"""Endpoint đăng nhập/đăng xuất: cấp phiên phía máy chủ từ danh tính đã được IdentityVerifier xác minh.

Chưa cấu hình verifier hoặc kho phiên thì fail closed 503 (không có đường đăng nhập mặc định).
"""
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.core.auth import AuthError, hash_token
from app.core.sessions import DEFAULT_TTL, IssuedSession, issue_session

logger = logging.getLogger(__name__)
MAX_BODY_BYTES = 16 * 1024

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


async def _bounded_json(request: Request) -> LoginBody:
    """Đọc body theo từng khối và dừng ngay khi vượt giới hạn (không tin Content-Length)."""
    declared = request.headers.get("content-length")
    if declared is not None and (not declared.isdigit() or int(declared) > MAX_BODY_BYTES):
        raise HTTPException(status_code=413, detail="nội dung yêu cầu quá lớn")
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > MAX_BODY_BYTES:
            raise HTTPException(status_code=413, detail="nội dung yêu cầu quá lớn")
    try:
        return LoginBody.model_validate_json(bytes(data))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="yêu cầu đăng nhập không hợp lệ") from exc


@router.post("/login", response_model=LoginResult)
async def login(request: Request) -> LoginResult:
    body = await _bounded_json(request)
    store, verifier = _deps(request)
    try:
        issued: IssuedSession = await run_in_threadpool(
            issue_session, store, verifier, body.credential, datetime.now(timezone.utc), DEFAULT_TTL)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    except Exception as exc:  # lỗi hạ tầng/verifier: fail closed, không lộ chi tiết
        # Chỉ ghi kiểu lỗi, không ghi thông điệp/traceback: verifier có thể đưa credential vào thông điệp.
        logger.error("login backend failure: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="dịch vụ đăng nhập tạm thời không khả dụng") from exc
    return LoginResult(token=issued.token, expires_at=issued.expires_at,
                       site_ids=sorted(str(s) for s in issued.site_ids))


@router.post("/logout", status_code=204)
def logout(request: Request) -> None:
    store, _ = _deps(request)
    header = request.headers.get("Authorization") or ""
    if not header.startswith("Bearer ") or not header[7:].strip():
        raise HTTPException(status_code=401, detail="thiếu token phiên")
    try:
        store.revoke_session(hash_token(header[7:].strip()), datetime.now(timezone.utc))
    except Exception as exc:
        logger.error("logout backend failure: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="dịch vụ đăng nhập tạm thời không khả dụng") from exc

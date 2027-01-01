"""Đăng nhập CHỈ DÙNG CHO PHÁT TRIỂN: thay nhà cung cấp định danh thật (OIDC/SSO) khi chạy thử cục bộ.

Bật khi và chỉ khi VCLEAN_ENV=dev và có VCLEAN_DEV_LOGIN_SECRET (xem main.create_app_from_env). Credential có dạng
"<secret>:<subject>" và ánh xạ sang (issuer "dev", subject). Người dùng vẫn phải tồn tại và còn grant (tools/seed_dev.py)
nên toàn bộ phân quyền, phiên máy chủ và cách ly cơ sở giữ nguyên; không có ngoại lệ nào cho vai trò nào.
"""
import hmac

DEV_ISSUER = "dev"


class DevIdentityVerifier:
    def __init__(self, secret: str) -> None:
        if len(secret) < 8:
            raise ValueError("VCLEAN_DEV_LOGIN_SECRET phải dài ít nhất 8 ký tự")
        self._secret = secret.encode()

    def verify(self, credential: str) -> tuple[str, str] | None:
        secret, sep, subject = credential.partition(":")
        if not sep or not subject or not hmac.compare_digest(secret.encode(), self._secret):
            return None
        return DEV_ISSUER, subject

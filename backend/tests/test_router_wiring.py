from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.auth import InMemoryAuthRepository, SessionRecord, resolve_access
from app.main import create_app
from app.modules.admin.domain import SITE_WIDE, Grant, Role, Session

NOW = datetime.now(timezone.utc)
SITE, OTHER_SITE, ORG, USER = uuid4(), uuid4(), uuid4(), uuid4()
PATHS = ("/api/resources/employees", "/api/operations/freshness", "/api/field/assignments",
         "/api/cleaning/orders", "/api/inventory/balances", "/api/contracts/customers")


def repo():
    auth = InMemoryAuthRepository()
    auth.add_session("tok", SessionRecord(Session(USER, NOW + timedelta(hours=1), site_ids={SITE}), ORG))
    auth.add_grant(Grant(USER, SITE, Role.QL, NOW - timedelta(days=1), None, "active", 1, frozenset({SITE_WIDE})))
    return auth


@pytest.mark.parametrize("path", PATHS)
def test_every_module_requires_a_real_session(path):
    client = TestClient(create_app(repo()))
    assert client.get(path).status_code == 401
    assert client.get(path, headers={"Authorization": "Bearer nope", "X-Site-Id": str(SITE)}).status_code == 401
    # vai trò/định danh tự khai bằng header không thay được phiên
    forged = {"X-User-Id": str(uuid4()), "X-Role": "QT", "X-Site-Id": str(SITE)}
    assert client.get(path, headers=forged).status_code == 401


@pytest.mark.parametrize("path", PATHS)
def test_valid_session_but_unconfigured_service_fails_closed(path):
    client = TestClient(create_app(repo()))
    r = client.get(path, headers={"Authorization": "Bearer tok", "X-Site-Id": str(SITE)})
    assert r.status_code == 503


@pytest.mark.parametrize("path", PATHS)
def test_site_outside_session_is_rejected_before_service(path):
    client = TestClient(create_app(repo()))
    r = client.get(path, headers={"Authorization": "Bearer tok", "X-Site-Id": str(OTHER_SITE)})
    assert r.status_code == 403


def test_access_context_carries_session_sites_from_the_server_session():
    ctx = resolve_access(repo(), "Bearer tok", str(SITE), NOW)
    assert ctx.session_site_ids == frozenset({SITE})


def _request(auth, site=SITE, token="tok"):
    from starlette.requests import Request

    class _State:
        pass

    class _App:
        state = _State()

    _App.state.auth_repo = auth
    headers = [(b"authorization", f"Bearer {token}".encode()), (b"x-site-id", str(site).encode())]
    return Request({"type": "http", "headers": headers, "app": _App})


def test_operations_and_field_context_adapters_use_server_session_sites():
    from app.main import _field_context, _operations_context

    ops = _operations_context(_request(repo()))
    fld = _field_context(_request(repo()))
    assert ops.user_id == fld.user_id == USER and ops.org_id == fld.org_id == ORG
    assert ops.session_site_ids == fld.session_site_ids == frozenset({SITE})
    assert fld.device_id is None  # không gửi X-Device-Id: các luồng ngoại tuyến fail closed


def test_auth_backend_failure_is_503_not_500():
    from fastapi import HTTPException

    from app.main import _access

    class Broken(InMemoryAuthRepository):
        def get_session(self, token_hash):
            raise ConnectionError("db down")

    with pytest.raises(HTTPException) as err:
        _access(_request(Broken()))
    assert err.value.status_code == 503 and "db" not in err.value.detail


def test_device_id_header_is_a_validated_uuid_and_never_changes_identity():
    from fastapi import HTTPException

    from app.main import _field_context

    device = uuid4()
    req = _request(repo())
    req.scope["headers"].append((b"x-device-id", str(device).encode()))
    ctx = _field_context(req)
    assert ctx.device_id == device and ctx.user_id == USER  # chỉ là mã tách hàng đợi, không đổi danh tính
    bad = _request(repo())
    bad.scope["headers"].append((b"x-device-id", b"not-a-uuid"))
    with pytest.raises(HTTPException) as err:
        _field_context(bad)
    assert err.value.status_code == 400


def test_contracts_context_adapter_uses_server_session_values():
    from app.main import _contracts_context

    ctx = _contracts_context(_request(repo()))
    assert ctx.user_id == USER and ctx.site_id == SITE and ctx.org_id == ORG
    assert [g.user_id for g in ctx.grants] == [USER] and ctx.now is not None

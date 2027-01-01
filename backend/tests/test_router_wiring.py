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
         "/api/cleaning/orders", "/api/inventory/balances")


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

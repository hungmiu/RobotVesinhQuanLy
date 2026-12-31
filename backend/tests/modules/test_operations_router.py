from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.modules.admin.domain import Grant, Role
from app.modules.operations.domain import AlertRule
from app.modules.operations.repository import InMemoryOperationsRepository
from app.modules.operations.router import (
    OperationsAccessContext,
    get_access_context,
    get_dashboard,
    get_operations_service,
    list_alerts,
)
from app.modules.operations.service import OperationsService


NOW = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)


def make_context(role: Role, permission: str | None = None) -> OperationsAccessContext:
    user_id, site_id = uuid4(), uuid4()
    grant = Grant(
        user_id, site_id, role, NOW - timedelta(days=1), None, "active", 1,
        scopes=frozenset({("site", None)}),
        explicit=frozenset({permission}) if permission else frozenset(),
    )
    return OperationsAccessContext(user_id, site_id, [grant], NOW)


def test_router_fails_closed_without_auth_context_or_repository():
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    with pytest.raises(HTTPException) as missing_context:
        get_access_context(request)
    assert missing_context.value.status_code == 503

    with pytest.raises(HTTPException) as missing_service:
        get_operations_service(request)
    assert missing_service.value.status_code == 503


def test_router_uses_server_context_and_scopes_results_to_server_site():
    context = make_context(Role.GS)
    repo = InMemoryOperationsRepository()
    service = OperationsService(repo)
    rule = AlertRule(uuid4(), context.site_id, "robot", "robot", "high", 30, frozenset())
    repo.put_rule(rule)
    service.publish_signal(
        context.site_id, rule.id, event_key="e1", fingerprint="fault", summary="local fault", at=NOW,
    )

    rows = list_alerts(context=context, service=service)

    assert len(rows) == 1
    assert rows[0].site_id == context.site_id
    # Request headers are not arguments to the handler; only the server-resolved context controls scope.
    assert repo.list_alerts(uuid4()) == []


def test_router_checks_is_allowed_grant_before_reading_site_data():
    context = make_context(Role.TK)
    with pytest.raises(HTTPException) as denied:
        list_alerts(context=context, service=OperationsService(InMemoryOperationsRepository()))
    assert denied.value.status_code == 403


def test_context_dependency_returns_only_configured_server_provider_result():
    context = make_context(Role.GS)
    request = SimpleNamespace(app=SimpleNamespace(
        state=SimpleNamespace(operations_access_context_provider=lambda _request: context),
    ))
    assert get_access_context(request) is context


def test_dashboard_route_returns_503_if_owner_service_protocols_are_unavailable():
    context = make_context(Role.GS)
    with pytest.raises(HTTPException) as unavailable:
        get_dashboard(
            floor_id=None, day=None, shift_id=None, context=context,
            service=OperationsService(InMemoryOperationsRepository()),
        )
    assert unavailable.value.status_code == 503

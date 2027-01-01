from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.modules.field.domain import SyncResult
from app.modules.field.router import (
    _call, _check_bounded_body_size, get_access_context, get_field_service, sync_offline_operations,
)
from app.modules.field.schemas import CheckinCreate, OfflineOperationCreate, OfflineSyncCreate
from app.modules.field.service import FieldDependencyUnavailable, FieldForbiddenError


pytestmark = pytest.mark.usefixtures("field_repo_backend")


def test_router_dependencies_fail_closed_when_context_or_service_is_missing():
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    with pytest.raises(HTTPException) as missing_context:
        get_access_context(request)
    with pytest.raises(HTTPException) as missing_service:
        get_field_service(request)

    assert missing_context.value.status_code == 503
    assert missing_service.value.status_code == 503


def test_access_context_comes_from_server_provider_not_client_headers():
    trusted = object()
    request = SimpleNamespace(
        headers={"X-User-ID": "attacker", "X-Site-ID": "other-site"},
        app=SimpleNamespace(state=SimpleNamespace(
            field_access_context_provider=lambda _request: trusted,
        )),
    )

    assert get_access_context(request) is trusted


def test_auth_provider_forbidden_error_has_access_revoked_code():
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
        field_access_context_provider=lambda _request: (_ for _ in ()).throw(
            HTTPException(status_code=403, detail="grant expired"),
        ),
    )))

    with pytest.raises(HTTPException) as error:
        get_access_context(request)

    assert error.value.status_code == 403
    assert error.value.detail["code"] == "access_revoked"


def test_forbidden_http_error_exposes_machine_readable_code():
    with pytest.raises(HTTPException) as error:
        _call(lambda: (_ for _ in ()).throw(FieldForbiddenError("QR sai vùng", code="qr_wrong_zone")))

    assert error.value.status_code == 403
    assert error.value.detail == {"code": "qr_wrong_zone", "message": "QR sai vùng"}


@pytest.mark.parametrize("client_time", ["2025-12-31T09:00:00Z", "2027-12-31T09:00:00Z"])
def test_direct_checkin_request_ignores_client_controlled_happened_at(client_time):
    body = CheckinCreate.model_validate({"checkpoint_code": "QR-A", "happened_at": client_time})

    assert "happened_at" not in CheckinCreate.model_fields
    assert not hasattr(body, "happened_at")


def test_offline_sync_rejects_oversized_content_length_before_reading_body():
    with pytest.raises(HTTPException) as error:
        _check_bounded_body_size("20000001", 0)

    assert error.value.status_code == 413


def test_offline_sync_caps_chunked_body_without_content_length():
    with pytest.raises(HTTPException) as error:
        _check_bounded_body_size(None, 12, max_bytes=10)

    assert error.value.status_code == 413


def test_offline_sync_defers_one_provider_failure_and_keeps_other_results():
    first_id, deferred_id, last_id = uuid4(), uuid4(), uuid4()

    class Service:
        def sync_operation(self, _context, *, client_id, operation):
            if operation.op_id == deferred_id:
                raise FieldDependencyUnavailable("cleaning provider temporarily unavailable")
            return SyncResult(operation.op_id, "accepted")

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
        field_access_context_provider=lambda _request: object(),
    )))
    body = OfflineSyncCreate(client_id=uuid4(), operations=[
        OfflineOperationCreate(
            op_id=op_id, assignment_id=uuid4(), base_ver=1, kind="checkin",
            happened_at=datetime(2026, 12, 31, 9, tzinfo=timezone.utc),
        ) for op_id in (first_id, deferred_id, last_id)
    ])

    response = sync_offline_operations(body, request, Service())

    assert [result.state for result in response.results] == ["accepted", "deferred", "accepted"]
    assert response.results[1].code == "dependency_unavailable"


def test_offline_sync_defers_later_operations_for_an_assignment_after_a_dependency_failure():
    assignment_id, other_assignment_id = uuid4(), uuid4()
    deferred_id, blocked_id, unrelated_id = uuid4(), uuid4(), uuid4()
    calls = []

    class Service:
        def sync_operation(self, _context, *, client_id, operation):
            calls.append(operation.op_id)
            if operation.op_id == deferred_id:
                raise FieldDependencyUnavailable("cleaning provider temporarily unavailable")
            return SyncResult(operation.op_id, "accepted")

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
        field_access_context_provider=lambda _request: object(),
    )))
    body = OfflineSyncCreate(client_id=uuid4(), operations=[
        OfflineOperationCreate(
            op_id=op_id, assignment_id=assignment_id if op_id != unrelated_id else other_assignment_id,
            base_ver=1, kind="checkin", happened_at=datetime(2026, 12, 31, 9, tzinfo=timezone.utc),
        ) for op_id in (deferred_id, blocked_id, unrelated_id)
    ])

    response = sync_offline_operations(body, request, Service())

    assert [result.state for result in response.results] == ["deferred", "deferred", "accepted"]
    assert response.results[1].code == "dependency_unavailable"
    assert calls == [deferred_id, unrelated_id]


def test_auth_expiry_during_sync_batch_marks_later_operation_access_revoked():
    contexts = iter([object(), HTTPException(status_code=401, detail="expired")])

    def provide(_request):
        value = next(contexts)
        if isinstance(value, HTTPException):
            raise value
        return value

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(field_access_context_provider=provide)))
    body = OfflineSyncCreate(client_id=uuid4(), operations=[
        OfflineOperationCreate(
            op_id=uuid4(), assignment_id=uuid4(), base_ver=1, kind="checkin",
            happened_at=datetime(2026, 12, 31, 9, tzinfo=timezone.utc),
        ) for _ in range(2)
    ])

    class Service:
        def sync_operation(self, _context, *, client_id, operation):
            return SyncResult(operation.op_id, "accepted")

    response = sync_offline_operations(body, request, Service())

    assert [result.state for result in response.results] == ["accepted", "rejected"]
    assert response.results[1].code == "access_revoked"


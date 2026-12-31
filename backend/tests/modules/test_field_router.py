from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.modules.field.router import _call, _check_bounded_body_size, get_access_context, get_field_service
from app.modules.field.schemas import CheckinCreate
from app.modules.field.service import FieldForbiddenError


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


from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.modules.field.router import _call, get_access_context, get_field_service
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


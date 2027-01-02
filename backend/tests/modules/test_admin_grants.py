"""Quản lý grant (UC 07.02/07.06): quy tắc loại trừ 05.approve_obligation/05.confirm_provider, maker-checker, router."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.admin.domain import (SITE_WIDE, AdminConflictError, AdminForbiddenError, AdminInvalidError,
                                      AdminNotFoundError, AuthzError, Grant, Role, check_grant_request, is_allowed)
from app.modules.admin.repository import InMemoryAdminRepository
from app.modules.admin.router import AdminAccessContext, router
from app.modules.admin.service import AdminService

NOW = datetime(2026, 12, 31, 8, 0, tzinfo=timezone.utc)
SITE, OTHER_SITE = uuid4(), uuid4()
QT_MAKER, QT_REVIEWER, QL_USER = uuid4(), uuid4(), uuid4()
OBLIGATION, PROVIDER = "05.approve_obligation", "05.confirm_provider"


def g(user, role, site=SITE, explicit=(), **kw):
    base = dict(user_id=user, site_id=site, role=role, valid_from=NOW - timedelta(days=1), valid_to=None,
                state="active", policy_ver=1, scopes=frozenset({SITE_WIDE}), explicit=frozenset(explicit))
    return Grant(**{**base, **kw})


def service():
    repo = InMemoryAdminRepository()
    for u in (QT_MAKER, QT_REVIEWER, QL_USER):
        repo.add_user(u)
    return AdminService(repo)


def request(svc, *, user=QL_USER, role="QL", explicit=(), maker=QT_MAKER, site=SITE, valid_from=None, valid_to=None,
            scopes=None):
    return svc.request_grant(site, maker, user, role, scopes if scopes is not None else [("site", None)],
                             frozenset(explicit), frozenset(), valid_from, valid_to, NOW)


def reviewer_grants(site=SITE):
    return [g(QT_REVIEWER, Role.QT, site=site, explicit={"07.approve_grant"})]


def approve(svc, grant_id, *, reviewer=QT_REVIEWER, grants=None, site=SITE):
    return svc.decide(site, grant_id, reviewer, reviewer_grants(site) if grants is None else grants, "approved", None,
                      NOW)


# --- domain -------------------------------------------------------------------------------------------------------
def test_check_grant_request_rejects_the_exclusive_pair_and_bad_permissions():
    with pytest.raises(AuthzError):
        check_grant_request(Role.QL, frozenset({OBLIGATION, PROVIDER}), frozenset())
    with pytest.raises(AuthzError):
        check_grant_request(Role.QL, frozenset({PROVIDER}), frozenset(), frozenset({OBLIGATION}))
    with pytest.raises(AuthzError):
        check_grant_request(Role.QL, frozenset({"01.approve_schedule"}), frozenset())  # không phải CONDITIONAL
    with pytest.raises(AuthzError):
        check_grant_request(Role.VH, frozenset({OBLIGATION}), frozenset())  # ngoài tập quyền của vai trò
    with pytest.raises(AuthzError):
        check_grant_request(Role.QL, frozenset({OBLIGATION}), frozenset({OBLIGATION}))
    check_grant_request(Role.QL, frozenset({OBLIGATION}), frozenset())


def test_is_allowed_fails_closed_when_legacy_data_holds_both_exclusive_permissions():
    both = g(QL_USER, Role.QL, explicit={OBLIGATION, PROVIDER})
    assert not is_allowed([both], QL_USER, SITE, OBLIGATION, NOW)
    assert not is_allowed([both], QL_USER, SITE, PROVIDER, NOW)
    split = [g(QL_USER, Role.QL, explicit={OBLIGATION}), g(QL_USER, Role.QL, explicit={PROVIDER})]
    assert not is_allowed(split, QL_USER, SITE, OBLIGATION, NOW)
    assert not is_allowed(split, QL_USER, SITE, PROVIDER, NOW)
    assert is_allowed([g(QL_USER, Role.QL, explicit={OBLIGATION})], QL_USER, SITE, OBLIGATION, NOW)
    assert is_allowed([both], QL_USER, SITE, "01.approve_schedule", NOW)  # quyền khác không bị ảnh hưởng


def test_exclusion_is_per_site():
    grants = [g(QL_USER, Role.QL, explicit={OBLIGATION}), g(QL_USER, Role.QL, site=OTHER_SITE, explicit={PROVIDER})]
    assert is_allowed(grants, QL_USER, SITE, OBLIGATION, NOW)
    assert is_allowed(grants, QL_USER, OTHER_SITE, PROVIDER, NOW)


# --- service ------------------------------------------------------------------------------------------------------
def test_second_exclusive_grant_is_refused_even_as_a_separate_pending_request():
    svc = service()
    request(svc, explicit=[OBLIGATION])
    with pytest.raises(AdminInvalidError):
        request(svc, explicit=[PROVIDER])  # cùng người, cơ sở, grant khác, đang pending


def test_exclusive_grant_allowed_on_another_site_and_after_revoke():
    svc = service()
    first = request(svc, explicit=[OBLIGATION])
    assert request(svc, explicit=[PROVIDER], site=OTHER_SITE).state == "pending"
    svc.revoke(SITE, first.id, NOW)
    assert request(svc, explicit=[PROVIDER]).state == "pending"


def test_rejected_request_no_longer_blocks_the_other_permission():
    svc = service()
    first = request(svc, explicit=[OBLIGATION])
    svc.decide(SITE, first.id, QT_REVIEWER, reviewer_grants(), "rejected", "không cần", NOW)
    assert request(svc, explicit=[PROVIDER]).state == "pending"


def test_expired_grant_does_not_block():
    svc = service()
    request(svc, explicit=[OBLIGATION], valid_from=NOW - timedelta(days=2), valid_to=NOW - timedelta(days=1))
    assert request(svc, explicit=[PROVIDER]).state == "pending"


def test_maker_checker_and_beneficiary_rules():
    svc = service()
    rec = request(svc, explicit=[OBLIGATION])
    assert rec.state == "pending" and rec.maker_id == QT_MAKER
    with pytest.raises(AdminForbiddenError):  # người lập không tự duyệt
        approve(svc, rec.id, reviewer=QT_MAKER, grants=[g(QT_MAKER, Role.QT, explicit={"07.approve_grant"})])
    with pytest.raises(AdminForbiddenError):  # người hưởng không tự duyệt
        approve(svc, rec.id, reviewer=QL_USER, grants=[g(QL_USER, Role.QT, explicit={"07.approve_grant"})])
    with pytest.raises(AdminForbiddenError):  # người duyệt thiếu tư cách PD (QT chưa được cấp rõ)
        approve(svc, rec.id, grants=[g(QT_REVIEWER, Role.QT)])
    with pytest.raises(AdminForbiddenError):  # không tự lập cho chính mình
        request(svc, user=QT_MAKER, role="QT", maker=QT_MAKER)
    assert approve(svc, rec.id).state == "active"
    with pytest.raises(AdminConflictError):  # đã quyết định
        approve(svc, rec.id)


def test_approved_grant_takes_effect_and_revoke_is_immediate():
    svc = service()
    rec = approve(svc, request(svc, explicit=[OBLIGATION]).id)
    assert is_allowed([rec.as_grant()], QL_USER, SITE, OBLIGATION, NOW)
    revoked = svc.revoke(SITE, rec.id, NOW)
    assert revoked.state == "revoked" and revoked.policy_ver == 2
    assert not is_allowed([revoked.as_grant()], QL_USER, SITE, OBLIGATION, NOW)
    with pytest.raises(AdminConflictError):
        svc.revoke(SITE, rec.id, NOW)


def test_request_validation():
    svc = service()
    with pytest.raises(AdminInvalidError):
        request(svc, role="XX")
    with pytest.raises(AdminInvalidError):
        request(svc, user=uuid4())  # người hưởng không tồn tại
    with pytest.raises(AdminInvalidError):
        request(svc, scopes=[])
    with pytest.raises(AdminInvalidError):
        request(svc, scopes=[("zone", None)])  # phạm vi tài nguyên thiếu mã
    with pytest.raises(AdminInvalidError):
        request(svc, scopes=[("galaxy", uuid4())])
    with pytest.raises(AdminInvalidError):
        request(svc, valid_from=NOW, valid_to=NOW - timedelta(hours=1))
    with pytest.raises(AdminInvalidError):
        svc.decide(SITE, uuid4(), QT_REVIEWER, reviewer_grants(), "rejected", None, NOW)  # từ chối cần lý do
    with pytest.raises(AdminInvalidError):
        svc.decide(SITE, uuid4(), QT_REVIEWER, reviewer_grants(), "maybe", None, NOW)


def test_cross_site_isolation():
    svc = service()
    rec = request(svc, explicit=[OBLIGATION])
    with pytest.raises(AdminNotFoundError):
        svc.get(OTHER_SITE, rec.id)
    with pytest.raises(AdminNotFoundError):
        svc.revoke(OTHER_SITE, rec.id, NOW)
    with pytest.raises(AdminNotFoundError):
        approve(svc, rec.id, site=OTHER_SITE)
    assert svc.list(OTHER_SITE) == [] and len(svc.list(SITE)) == 1


# --- router -------------------------------------------------------------------------------------------------------
def client_for(svc, user, grants, site=SITE):
    app = FastAPI()
    app.state.admin_service = svc
    app.state.admin_access_context_provider = lambda request: AdminAccessContext(user, site, grants, NOW)
    app.include_router(router)
    return TestClient(app)


def body(user=QL_USER, **kw):
    return {"user_id": str(user), "role": "QL", "scopes": [{"kind": "site"}],
            "explicit_permissions": [OBLIGATION], **kw}


def test_router_fails_closed_without_wiring():
    app = FastAPI()
    app.include_router(router)
    assert TestClient(app).get("/api/admin/grants").status_code == 503


def test_router_permissions_and_flow():
    svc = service()
    maker = client_for(svc, QT_MAKER, [g(QT_MAKER, Role.QT)])  # QT có 07.manage_grants, KHÔNG có 07.approve_grant
    created = maker.post("/api/admin/grants", json=body())
    assert created.status_code == 201, created.text
    gid = created.json()["id"]
    assert created.json()["state"] == "pending" and created.json()["explicit_permissions"] == [OBLIGATION]
    assert maker.post(f"/api/admin/grants/{gid}/decision", json={"decision": "approved"}).status_code == 403
    assert maker.post("/api/admin/grants",
                      json=body(explicit_permissions=[OBLIGATION, PROVIDER])).status_code == 422
    assert maker.get(f"/api/admin/grants?user_id={QL_USER}").json()[0]["id"] == gid

    reviewer = client_for(svc, QT_REVIEWER, reviewer_grants())
    assert reviewer.post(f"/api/admin/grants/{gid}/decision", json={"decision": "approved"}).json()["state"] == "active"
    assert reviewer.post(f"/api/admin/grants/{gid}/decision", json={"decision": "approved"}).status_code == 409
    assert maker.post(f"/api/admin/grants/{gid}/revoke").json()["state"] == "revoked"
    assert maker.get(f"/api/admin/grants/{uuid4()}").status_code == 404


def test_router_rejects_naive_datetime_and_unprivileged_roles():
    svc = service()
    maker = client_for(svc, QT_MAKER, [g(QT_MAKER, Role.QT)])
    assert maker.post("/api/admin/grants", json=body(valid_from="2027-01-01T00:00:00")).status_code == 422
    stranger = uuid4()
    for role in (Role.VH, Role.QL, Role.HT, Role.HD):
        denied = client_for(svc, stranger, [g(stranger, role)])
        assert denied.get("/api/admin/grants").status_code == 403
        assert denied.post("/api/admin/grants", json=body()).status_code == 403

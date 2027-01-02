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


def approve_and_apply(svc, grant_id, applier=QT_MAKER, site=SITE):
    approve(svc, grant_id, site=site)
    return svc.apply(site, grant_id, applier, NOW)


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


def test_exclusion_cannot_be_dodged_with_a_narrower_scope():
    wide = g(QL_USER, Role.QL, explicit={OBLIGATION})
    contract = ("contract", uuid4())
    narrow = g(QL_USER, Role.QL, explicit={PROVIDER}, scopes=frozenset({contract}))
    for perm in (OBLIGATION, PROVIDER):
        assert not is_allowed([wide, narrow], QL_USER, SITE, perm, NOW)
        assert not is_allowed([wide, narrow], QL_USER, SITE, perm, NOW, contract)
    denied = g(QL_USER, Role.QL, explicit={PROVIDER}, denied=frozenset({PROVIDER}))
    assert is_allowed([wide, denied], QL_USER, SITE, OBLIGATION, NOW)  # quyền bị deny không tính là đang giữ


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
    svc.revoke(SITE, first.id, QT_MAKER, NOW)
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
    decided = approve(svc, rec.id)
    assert decided.state == "approved" and decided.reviewer_id == QT_REVIEWER  # chưa hiệu lực cho tới khi QT áp dụng
    assert not is_allowed([decided.as_grant()], QL_USER, SITE, OBLIGATION, NOW)
    with pytest.raises(AdminConflictError):  # đã quyết định
        approve(svc, rec.id)
    with pytest.raises(AdminForbiddenError):  # người hưởng không tự áp dụng
        svc.apply(SITE, rec.id, QL_USER, NOW)
    assert svc.apply(SITE, rec.id, QT_MAKER, NOW).state == "active"
    with pytest.raises(AdminConflictError):  # áp dụng hai lần
        svc.apply(SITE, rec.id, QT_MAKER, NOW)


def test_apply_requires_approval_and_rechecks_expiry():
    svc = service()
    pending = request(svc, explicit=[OBLIGATION])
    with pytest.raises(AdminConflictError):  # chưa duyệt
        svc.apply(SITE, pending.id, QT_MAKER, NOW)
    other = request(svc)
    svc.decide(SITE, other.id, QT_REVIEWER, reviewer_grants(), "rejected", "no", NOW)
    with pytest.raises(AdminConflictError):  # đã bị từ chối
        svc.apply(SITE, other.id, QT_MAKER, NOW)
    expiring = svc.request_grant(SITE, QT_MAKER, QL_USER, "QL", [("site", None)], frozenset(), frozenset(), NOW,
                                 NOW + timedelta(hours=1), NOW)
    approve(svc, expiring.id)
    with pytest.raises(AdminConflictError):  # hết hạn trước khi áp dụng
        svc.apply(SITE, expiring.id, QT_MAKER, NOW + timedelta(hours=2))


def test_approved_but_unapplied_grant_still_blocks_the_exclusive_partner():
    svc = service()
    approve(svc, request(svc, explicit=[OBLIGATION]).id)  # approved, chưa áp dụng
    with pytest.raises(AdminInvalidError):
        request(svc, explicit=[PROVIDER])


def test_every_change_is_audited_with_its_actor():
    repo = InMemoryAdminRepository()
    for u in (QT_MAKER, QT_REVIEWER, QL_USER):
        repo.add_user(u)
    svc = AdminService(repo)
    rec = request(svc, explicit=[OBLIGATION])
    approve(svc, rec.id)
    svc.apply(SITE, rec.id, QT_MAKER, NOW)
    svc.revoke(SITE, rec.id, QT_MAKER, NOW)
    assert [(a[1], a[2], a[4]) for a in repo.audit] == [
        (QT_MAKER, "grant.request", "pending"), (QT_REVIEWER, "grant.decide", "approved"),
        (QT_MAKER, "grant.apply", "active"), (QT_MAKER, "grant.revoke", "revoked")]


def test_approved_grant_takes_effect_and_revoke_is_immediate():
    svc = service()
    rec = approve_and_apply(svc, request(svc, explicit=[OBLIGATION]).id)
    assert is_allowed([rec.as_grant()], QL_USER, SITE, OBLIGATION, NOW)
    revoked = svc.revoke(SITE, rec.id, QT_MAKER, NOW)
    assert revoked.state == "revoked" and revoked.policy_ver == 2
    assert not is_allowed([revoked.as_grant()], QL_USER, SITE, OBLIGATION, NOW)
    with pytest.raises(AdminConflictError):
        svc.revoke(SITE, rec.id, QT_MAKER, NOW)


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
        svc.revoke(OTHER_SITE, rec.id, QT_MAKER, NOW)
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
    assert reviewer.post(f"/api/admin/grants/{gid}/decision", json={"decision": "approved"}).json()["state"] == "approved"
    assert reviewer.post(f"/api/admin/grants/{gid}/decision", json={"decision": "approved"}).status_code == 409
    assert maker.post(f"/api/admin/grants/{gid}/apply").json()["state"] == "active"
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


def test_pd_designation_cannot_be_granted_through_the_api():
    svc = service()
    with pytest.raises(AdminInvalidError):
        request(svc, user=QT_REVIEWER, role="QT", explicit=["07.approve_grant"])
    client = client_for(svc, QT_MAKER, [g(QT_MAKER, Role.QT)])
    res = client.post("/api/admin/grants", json={"user_id": str(QT_REVIEWER), "role": "QT", "scopes": [{"kind": "site"}],
                                                  "explicit_permissions": ["07.approve_grant"]})
    assert res.status_code == 422
    assert svc.list(SITE) == []

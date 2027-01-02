"""Quản lý grant trên PostgreSQL thật: luồng lập/duyệt/thu hồi qua HTTP + phiên thật, loại trừ quyền dưới tranh chấp,
cách ly cơ sở và trạng thái ghi trong iam.grants / iam.approvals."""
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.bootstrap import build_app
from app.core.auth import hash_token
from app.core.auth_pg import PgAuthRepository
from app.core.pg import DatabaseUnavailableError, connect_from_dsn
from app.modules.admin.domain import AdminConflictError, AdminInvalidError, AdminUnavailableError, is_allowed
from app.modules.admin.repository_pg import PgAdminRepository
from app.modules.admin.service import AdminService
from tests.db.test_auth_pg import new, seed

OBLIGATION, PROVIDER = "05.approve_obligation", "05.confirm_provider"


def headers(token, site):
    return {"Authorization": f"Bearer {token}", "X-Site-Id": str(site)}


def add_user(conn, site, role=None, allow=(), tag=None):
    """Thêm người dùng (tùy chọn có grant toàn cơ sở + quyền cấp rõ) và một phiên; trả (user_id, token)."""
    tag = tag or uuid.uuid4().hex[:8]
    user = new(conn, "insert into iam.users(issuer,subject,display_name,state) values ('i',%s,'u','active')",
               (f"x{tag}",))
    token = f"tok-{tag}"
    conn.execute("insert into iam.sessions(user_id,expires_at,token_hash) values (%s,%s,%s)",
                 (user, datetime.now(timezone.utc) + timedelta(hours=1), hash_token(token)))
    if role:
        role_id = conn.execute("select id from iam.roles where code=%s", (role,)).fetchone()
        role_id = role_id[0] if role_id else new(conn, "insert into iam.roles(code,name) values (%s,%s)", (role, role))
        maker = new(conn, "insert into iam.users(issuer,subject,display_name,state) values ('i',%s,'m','active')",
                    (f"m{tag}",))
        reviewer = new(conn, "insert into iam.users(issuer,subject,display_name,state) values ('i',%s,'r','active')",
                       (f"r{tag}",))
        approval = new(conn, "insert into iam.approvals(site_id,kind,target_type,target_id,revision,maker_id,"
                             "reviewer_id,decision) values (%s,'grant','grant',%s,1,%s,%s,'approved')",
                       (site, uuid.uuid4(), maker, reviewer))
        grant = new(conn, "insert into iam.grants(site_id,user_id,role_id,valid,approval_id,state,policy_ver) values "
                          "(%s,%s,%s,tstzrange(now() - interval '1 day', null),%s,'active',1)",
                    (site, user, role_id, approval))
        conn.execute("insert into iam.grant_scopes(site_id,grant_id,scope_kind) values (%s,%s,'site')", (site, grant))
        for code in allow:
            pid = conn.execute("select id from iam.permissions where code=%s", (code,)).fetchone()
            pid = pid[0] if pid else new(conn, "insert into iam.permissions(code,description) values (%s,%s)",
                                         (code, code))
            conn.execute("insert into iam.grant_permissions(site_id,grant_id,permission_id,effect) "
                         "values (%s,%s,%s,'allow')", (site, grant, pid))
    conn.commit()
    return user, token


@pytest.fixture()
def world(conn, pg_uri):
    s = seed(conn, role="QT")  # s["user"]/s["token"]: QT (có 07.manage_grants) tại cơ sở s["site"]
    reviewer, reviewer_token = add_user(conn, s["site"], "QT", allow=["07.approve_grant"])
    beneficiary, beneficiary_token = add_user(conn, s["site"])
    client = TestClient(build_app(pg_uri))
    return dict(s, client=client, reviewer=reviewer, reviewer_token=reviewer_token, beneficiary=beneficiary,
                beneficiary_token=beneficiary_token, pg_uri=pg_uri)


def grant_body(user, *perms, role="QL", **kw):
    return {"user_id": str(user), "role": role, "scopes": [{"kind": "site"}],
            "explicit_permissions": list(perms), **kw}


def create(w, *perms, user=None, role="QL"):
    return w["client"].post("/api/admin/grants", headers=headers(w["token"], w["site"]),
                            json=grant_body(user or w["beneficiary"], *perms, role=role))


def decide(w, gid, decision="approved", reason=None, token=None):
    return w["client"].post(f"/api/admin/grants/{gid}/decision",
                            headers=headers(token or w["reviewer_token"], w["site"]),
                            json={"decision": decision, "reason": reason})


def apply(w, gid):
    return w["client"].post(f"/api/admin/grants/{gid}/apply", headers=headers(w["token"], w["site"]))


def effective(w, user):
    return PgAuthRepository(connect_from_dsn(w["pg_uri"])).grants_for(user)


def test_full_flow_request_approve_use_revoke_on_postgres(conn, world):
    w = world
    created = create(w, OBLIGATION)
    assert created.status_code == 201, created.text
    gid = created.json()["id"]
    now = datetime.now(timezone.utc)
    assert not is_allowed(effective(w, w["beneficiary"]), w["beneficiary"], w["site"], OBLIGATION, now)  # còn pending

    assert decide(w, gid, token=w["token"]).status_code == 403  # QT chưa được cấp rõ 07.approve_grant
    approved = decide(w, gid)
    assert approved.status_code == 200 and approved.json()["state"] == "approved"
    assert not is_allowed(effective(w, w["beneficiary"]), w["beneficiary"], w["site"], OBLIGATION, now)  # chờ áp dụng
    assert apply(w, gid).json()["state"] == "active"
    assert is_allowed(effective(w, w["beneficiary"]), w["beneficiary"], w["site"], OBLIGATION, now)

    approval = conn.execute("select decision, reviewer_id, maker_id, decided_at, revision from iam.approvals "
                            "where kind='grant' and target_id=%s", (uuid.UUID(gid),)).fetchone()
    assert approval[0] == "approved" and approval[1] == w["reviewer"] and approval[2] == w["user"]
    assert approval[3] is not None and approval[4] == 1
    audit = conn.execute("select actor_id, action, result from sys.audit_log where target_id=%s "
                         "order by created_at", (uuid.UUID(gid),)).fetchall()
    assert [tuple(a) for a in audit] == [
        (w["user"], "grant.request", "pending"), (w["reviewer"], "grant.decide", "approved"),
        (w["user"], "grant.apply", "active")]

    assert decide(w, gid).status_code == 409  # đã quyết định
    revoked = w["client"].post(f"/api/admin/grants/{gid}/revoke", headers=headers(w["token"], w["site"]))
    assert revoked.status_code == 200 and revoked.json()["state"] == "revoked" and revoked.json()["policy_ver"] == 2
    last = conn.execute("select actor_id, action, result from sys.audit_log where target_id=%s and "
                        "action='grant.revoke'", (uuid.UUID(gid),)).fetchone()
    assert tuple(last) == (w["user"], "grant.revoke", "revoked")
    assert not is_allowed(effective(w, w["beneficiary"]), w["beneficiary"], w["site"], OBLIGATION, now)
    listed = w["client"].get("/api/admin/grants", headers=headers(w["token"], w["site"]),
                             params={"user_id": str(w["beneficiary"])}).json()
    assert [g["state"] for g in listed] == ["revoked"]


def test_exclusive_pair_is_refused_across_separate_grants_and_unblocked_after_revoke(world):
    w = world
    first = create(w, OBLIGATION)
    assert first.status_code == 201
    assert create(w, PROVIDER).status_code == 422  # grant pending đã giữ 05.approve_obligation
    assert create(w, OBLIGATION, PROVIDER).status_code == 422
    assert decide(w, first.json()["id"]).status_code == 200
    assert create(w, PROVIDER).status_code == 422  # approved (chờ áp dụng) vẫn chặn
    assert apply(w, first.json()["id"]).status_code == 200
    assert create(w, PROVIDER).status_code == 422  # active cũng chặn
    assert w["client"].post(f"/api/admin/grants/{first.json()['id']}/revoke",
                            headers=headers(w["token"], w["site"])).status_code == 200
    assert create(w, PROVIDER).status_code == 201


def test_rejected_and_expired_grants_do_not_block(world):
    w = world
    gid = create(w, OBLIGATION).json()["id"]
    assert decide(w, gid, "rejected", reason=None).status_code == 422
    assert decide(w, gid, "rejected", reason="không cần").json()["state"] == "rejected"
    past = w["client"].post("/api/admin/grants", headers=headers(w["token"], w["site"]), json=grant_body(
        w["beneficiary"], OBLIGATION, valid_from=(datetime.now(timezone.utc) - timedelta(days=3)).isoformat(),
        valid_to=(datetime.now(timezone.utc) - timedelta(days=1)).isoformat()))
    assert past.status_code == 201
    assert create(w, PROVIDER).status_code == 201


def test_concurrent_exclusive_requests_allow_exactly_one(world):
    w = world
    service = AdminService(PgAdminRepository(connect_from_dsn(w["pg_uri"])))
    now = datetime.now(timezone.utc)

    def attempt(perm):
        try:
            service.request_grant(w["site"], w["user"], w["beneficiary"], "QL", [("site", None)], frozenset({perm}),
                                  frozenset(), None, None, now)
            return "ok"
        except AdminInvalidError:
            return "refused"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(attempt, [OBLIGATION, PROVIDER]))
    assert results == ["ok", "refused"]


def test_concurrent_decisions_apply_once(world):
    w = world
    gid = uuid.UUID(create(w, OBLIGATION).json()["id"])
    service = AdminService(PgAdminRepository(connect_from_dsn(w["pg_uri"])))
    reviewer_grants = effective(w, w["reviewer"])
    now = datetime.now(timezone.utc)

    def attempt(_):
        try:
            return service.decide(w["site"], gid, w["reviewer"], reviewer_grants, "approved", None, now).state
        except AdminConflictError:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt, range(2))) == ["approved", "conflict"]


def test_sites_are_isolated(conn, world):
    w = world
    gid = create(w, OBLIGATION).json()["id"]
    other = seed(conn, role="QT")  # cơ sở khác, QT khác
    h = headers(other["token"], other["site"])
    assert w["client"].get(f"/api/admin/grants/{gid}", headers=h).status_code == 404
    assert w["client"].post(f"/api/admin/grants/{gid}/revoke", headers=h).status_code == 404
    listed = w["client"].get("/api/admin/grants", headers=h).json()
    assert gid not in {g["id"] for g in listed} and {g["site_id"] for g in listed} == {str(other["site"])}
    # phiên của cơ sở này không dùng được ở cơ sở khác
    assert w["client"].get("/api/admin/grants", headers=headers(w["token"], other["site"])).status_code == 403


def test_grant_persists_scopes_denials_and_reads_back(world):
    w = world
    body = {"user_id": str(w["beneficiary"]), "role": "HD", "scopes": [{"kind": "site"}],
            "denied_permissions": ["05.make_settlement"]}
    created = w["client"].post("/api/admin/grants", headers=headers(w["token"], w["site"]), json=body)
    assert created.status_code == 201, created.text
    got = w["client"].get(f"/api/admin/grants/{created.json()['id']}", headers=headers(w["token"], w["site"])).json()
    assert got["denied_permissions"] == ["05.make_settlement"] and got["scopes"] == [{"kind": "site", "id": None}]
    assert decide(w, got["id"]).status_code == 200 and apply(w, got["id"]).status_code == 200
    now = datetime.now(timezone.utc)
    grants = effective(w, w["beneficiary"])
    assert not is_allowed(grants, w["beneficiary"], w["site"], "05.make_settlement", now)  # deny thắng
    assert is_allowed(grants, w["beneficiary"], w["site"], "05.manage_contract", now)


def test_resource_scope_pointing_at_unknown_resource_is_a_clean_422(conn, world):
    w = world
    before = conn.execute("select count(*) from iam.grants where site_id=%s", (w["site"],)).fetchone()[0]
    res = w["client"].post("/api/admin/grants", headers=headers(w["token"], w["site"]), json={
        "user_id": str(w["beneficiary"]), "role": "HD", "scopes": [{"kind": "contract", "id": str(uuid.uuid4())}]})
    assert res.status_code == 422, res.text  # FK iam.grant_scopes -> hợp đồng: lỗi nghiệp vụ, không phải 500
    assert conn.execute("select count(*) from iam.grants where site_id=%s", (w["site"],)).fetchone()[0] == before
    assert conn.execute("select count(*) from iam.approvals where site_id=%s and decision='pending'",
                        (w["site"],)).fetchone()[0] == 0  # giao dịch hoàn tác trọn vẹn, không để phiếu mồ côi


def test_unknown_or_inactive_beneficiary_is_422(conn, world):
    w = world
    assert create(w, user=uuid.uuid4()).status_code == 422
    locked = new(conn, "insert into iam.users(issuer,subject,display_name,state) values ('i',%s,'l','locked')",
                 (uuid.uuid4().hex,))
    conn.commit()
    assert create(w, user=locked).status_code == 422
    assert create(w, user=w["user"], role="QT").status_code == 403  # không tự cấp cho chính mình


def test_unavailable_database_maps_to_admin_unavailable():
    class Down:
        def __call__(self):
            raise DatabaseUnavailableError(retryable=True)

        def transaction(self):
            raise DatabaseUnavailableError(retryable=True)

    with pytest.raises(AdminUnavailableError) as err:
        PgAdminRepository(Down()).list(uuid.uuid4())
    assert err.value.retryable


def test_migration_seeds_exactly_the_ten_roles(conn):
    from app.modules.admin.domain import Role

    codes = {r[0] for r in conn.execute("select code from iam.roles")}
    assert codes == {r.value for r in Role}

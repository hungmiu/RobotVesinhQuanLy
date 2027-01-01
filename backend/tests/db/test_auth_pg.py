"""Xác thực + phân quyền trên PostgreSQL thật: iam.sessions, iam.grants, grant_scopes, grant_permissions."""
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.core.auth import hash_token
from app.core.auth_pg import PgAuthRepository
from app.main import create_app
from app.modules.admin.domain import Role, is_allowed
from app.modules.inventory.repository import InMemoryInventoryRepository
from app.modules.inventory.service import InventoryService

NOW = datetime.now(timezone.utc)


def new(conn, sql, params=()):
    return conn.execute(sql + " returning id", params).fetchone()[0]


def seed(conn, *, role="TK", valid=None, state="active", scope_kind="site", session_expires=None,
         session_revoked=None, deny=(), allow=()):
    """Một tổ chức, một cơ sở, một người dùng, một grant, một phiên. Trả về ids và token."""
    tag = uuid.uuid4().hex[:8]
    org = new(conn, "insert into org.organizations(code,name) values (%s,'o')", (tag,))
    grp = new(conn, "insert into org.site_groups(org_id,code,name) values (%s,%s,'g')", (org, tag))
    site = new(conn, "insert into org.sites(group_id,code,name,timezone,active) values (%s,%s,'s','UTC',true)",
               (grp, tag))
    maker = new(conn, "insert into iam.users(issuer,subject,display_name,state) values ('i',%s,'m','active')",
                (f"m{tag}",))
    user = new(conn, "insert into iam.users(issuer,subject,display_name,state) values ('i',%s,'u','active')",
               (f"u{tag}",))
    role_id = conn.execute("select id from iam.roles where code=%s", (role,)).fetchone()
    role_id = role_id[0] if role_id else new(conn, "insert into iam.roles(code,name) values (%s,%s)", (role, role))
    appr = new(conn, "insert into iam.approvals(site_id,kind,target_type,target_id,revision,maker_id,reviewer_id,"
                     "decision) values (%s,'grant','grant',%s,1,%s,%s,'approved')",
               (site, uuid.uuid4(), maker, user))
    lo, hi = valid or (NOW - timedelta(days=1), None)
    grant = new(conn, "insert into iam.grants(site_id,user_id,role_id,valid,approval_id,state,policy_ver) "
                      "values (%s,%s,%s,tstzrange(%s,%s),%s,%s,1)", (site, user, role_id, lo, hi, appr, state))
    conn.execute("insert into iam.grant_scopes(site_id,grant_id,scope_kind) values (%s,%s,%s)",
                 (site, grant, scope_kind))
    for code, effect in [(c, "deny") for c in deny] + [(c, "allow") for c in allow]:
        pid = conn.execute("select id from iam.permissions where code=%s", (code,)).fetchone()
        pid = pid[0] if pid else new(conn, "insert into iam.permissions(code,description) values (%s,%s)", (code, code))
        conn.execute("insert into iam.grant_permissions(site_id,grant_id,permission_id,effect) values (%s,%s,%s,%s)",
                     (site, grant, pid, effect))
    token = f"tok-{tag}"
    conn.execute("insert into iam.sessions(user_id,expires_at,revoked_at,token_hash) values (%s,%s,%s,%s)",
                 (user, session_expires or NOW + timedelta(hours=1), session_revoked, hash_token(token)))
    conn.commit()
    return dict(org=org, site=site, user=user, grant=grant, token=token)


@pytest.fixture()
def repo(pg_uri):
    @contextmanager
    def connect():
        with psycopg.connect(pg_uri) as c:
            yield c
    return PgAuthRepository(connect)


def get(client, s, token=None, site=None):
    h = {"Authorization": f"Bearer {token or s['token']}", "X-Site-Id": str(site or s["site"])}
    return client.get("/api/inventory/balances", headers=h)


def client_for(repo):
    return TestClient(create_app(repo, InventoryService(InMemoryInventoryRepository())))


def test_valid_session_resolves_org_site_and_role_grant(conn, repo):
    s = seed(conn)
    session = repo.get_session(hash_token(s["token"]))
    assert session.session.user_id == s["user"] and session.session.site_ids == {s["site"]}
    assert repo.org_for_site(s["site"]) == s["org"]
    (grant,) = repo.grants_for(s["user"])
    assert grant.role == Role.TK and grant.site_id == s["site"] and ("site", None) in grant.scopes
    assert is_allowed([grant], s["user"], s["site"], "06.post_ledger", NOW)
    assert not is_allowed([grant], s["user"], uuid.uuid4(), "06.post_ledger", NOW)


def test_api_with_postgres_session_is_200_and_unknown_token_401(conn, repo):
    s = seed(conn)
    c = client_for(repo)
    assert get(c, s).status_code == 200
    assert get(c, s, token="no-such-token").status_code == 401


def test_revoked_and_expired_sessions_are_401(conn, repo):
    c = client_for(repo)
    assert get(c, s := seed(conn, session_revoked=NOW - timedelta(minutes=1))).status_code == 401
    assert get(c, seed(conn, session_expires=NOW - timedelta(minutes=1))).status_code == 401
    assert s  # dùng biến


def test_session_cannot_reach_a_site_without_active_grant(conn, repo):
    a, b = seed(conn), seed(conn)
    assert get(client_for(repo), a, site=b["site"]).status_code == 403  # token của A, cơ sở của B


def test_revoking_grant_blocks_open_session_immediately(conn, repo):
    s = seed(conn)
    c = client_for(repo)
    assert get(c, s).status_code == 200
    conn.execute("update iam.grants set state='revoked', policy_ver=policy_ver+1 where id=%s", (s["grant"],))
    conn.commit()
    assert get(c, s).status_code == 403  # phiên còn hạn nhưng cơ sở đã bị thu hồi


def test_expired_grant_window_blocks_site(conn, repo):
    s = seed(conn, valid=(NOW - timedelta(days=2), NOW - timedelta(days=1)))
    assert get(client_for(repo), s).status_code == 403


def test_deny_and_explicit_permission_rows_map_to_grant(conn, repo):
    s = seed(conn, role="QL", deny=("03.dispatch",), allow=("06.approve_diff",))
    (grant,) = repo.grants_for(s["user"])
    assert grant.denied == {"03.dispatch"} and grant.explicit == {"06.approve_diff"}
    assert is_allowed([grant], s["user"], s["site"], "06.approve_diff", NOW)  # quyền có điều kiện nhờ dòng allow
    assert not is_allowed([grant], s["user"], s["site"], "03.dispatch", NOW)  # dòng deny chặn quyền của vai trò


def test_db_forbids_allow_and_deny_for_same_permission(conn):
    with pytest.raises(psycopg.errors.UniqueViolation):
        seed(conn, role="QL", deny=("06.approve_diff",), allow=("06.approve_diff",))
    conn.rollback()


def test_grant_without_site_scope_row_has_no_site_wide_access(conn, repo):
    s = seed(conn, scope_kind="warehouse")  # scope_kind khác site nhưng không có đích => rỗng
    (grant,) = repo.grants_for(s["user"])
    assert grant.scopes == frozenset()
    assert not is_allowed([grant], s["user"], s["site"], "06.post_ledger", NOW)


def test_locked_user_session_is_rejected_even_if_session_and_grant_are_valid(conn, repo):
    s = seed(conn)
    c = client_for(repo)
    assert get(c, s).status_code == 200
    conn.execute("update iam.users set state='locked' where id=%s", (s["user"],))
    conn.commit()
    assert get(c, s).status_code == 401  # khóa tài khoản có hiệu lực ngay, không cần thu hồi từng phiên


@pytest.mark.parametrize("role", [r.value for r in Role])
def test_every_one_of_the_ten_roles_maps_from_postgres(conn, repo, role):
    s = seed(conn, role=role)
    (grant,) = repo.grants_for(s["user"])
    assert grant.role == Role(role) and ("site", None) in grant.scopes


class _Verifier:
    def __init__(self, identity):
        self.identity = identity

    def verify(self, credential):
        return self.identity if credential == "good" else None


def _identity(conn, s):
    return conn.execute("select issuer, subject from iam.users where id=%s", (s["user"],)).fetchone()


def test_login_logout_and_account_lock_on_real_postgres(conn, repo):
    s = seed(conn)
    app = create_app(repo, InventoryService(InMemoryInventoryRepository()), session_store=repo,
                     identity_verifier=_Verifier(tuple(_identity(conn, s))))
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"credential": "good"})
    assert r.status_code == 200 and r.json()["site_ids"] == [str(s["site"])]
    token = r.json()["token"]
    row = conn.execute("select token_hash, revoked_at from iam.sessions where token_hash=%s",
                       (hash_token(token),)).fetchone()
    assert row and row[1] is None
    assert conn.execute("select count(*) from iam.sessions where token_hash=%s", (token,)).fetchone()[0] == 0
    assert get(c, s, token=token).status_code == 200
    assert c.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"}).status_code == 204
    assert get(c, s, token=token).status_code == 401
    # khóa tài khoản: đăng nhập bị từ chối và mọi phiên còn lại bị hủy
    t2 = c.post("/api/auth/login", json={"credential": "good"}).json()["token"]
    assert repo.revoke_user_sessions(s["user"], NOW) >= 1
    assert get(c, s, token=t2).status_code == 401
    conn.execute("update iam.users set state='locked' where id=%s", (s["user"],))
    conn.commit()
    assert c.post("/api/auth/login", json={"credential": "good"}).status_code == 401


def test_unlocking_account_does_not_resurrect_old_sessions(conn, repo):
    s = seed(conn)
    c = client_for(repo)
    assert get(c, s).status_code == 200
    conn.execute("update iam.users set state='locked' where id=%s", (s["user"],))  # không gọi revoke_* thủ công
    conn.commit()
    assert get(c, s).status_code == 401
    conn.execute("update iam.users set state='active' where id=%s", (s["user"],))
    conn.commit()
    assert get(c, s).status_code == 401  # phiên cũ đã bị trigger hủy, không sống lại
    assert conn.execute("select revoked_at is not null from iam.sessions where token_hash=%s",
                        (hash_token(s["token"]),)).fetchone()[0]


def test_create_session_refuses_a_user_locked_after_lookup(conn, repo):
    s = seed(conn)
    conn.execute("update iam.users set state='locked' where id=%s", (s["user"],))
    conn.commit()
    from app.core.auth import AuthError

    with pytest.raises(AuthError):
        repo.create_session(s["user"], hash_token("late"), NOW + timedelta(hours=1))
    assert conn.execute("select count(*) from iam.sessions where token_hash=%s", (hash_token("late"),)).fetchone()[0] == 0

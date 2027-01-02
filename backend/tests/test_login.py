from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from app.core.auth import InMemoryAuthRepository, hash_token
from app.main import create_app
from app.modules.admin.domain import SITE_WIDE, Grant, Role

NOW = datetime.now(timezone.utc)
SITE, USER, ORG = uuid4(), uuid4(), uuid4()


class FakeVerifier:
    def __init__(self, known):
        self.known = known

    def verify(self, credential):
        return self.known.get(credential)


def build(state="active", with_grant=True):
    store = InMemoryAuthRepository()
    store.add_user("idp", "alice", USER, state)
    store._site_orgs[SITE] = ORG  # cơ sở thuộc tổ chức (bản PostgreSQL tra org.sites)
    if with_grant:
        store.add_grant(Grant(USER, SITE, Role.QL, NOW - timedelta(days=1), None, "active", 1, frozenset({SITE_WIDE})))
    app = create_app(store, session_store=store, identity_verifier=FakeVerifier({"good": ("idp", "alice"),
                                                                                  "ghost": ("idp", "nobody")}))
    return TestClient(app), store


def test_login_without_config_fails_closed():
    client = TestClient(create_app(InMemoryAuthRepository()))
    assert client.post("/api/auth/login", json={"credential": "x"}).status_code == 503
    assert client.post("/api/auth/logout", headers={"Authorization": "Bearer x"}).status_code == 503


def test_login_issues_random_token_stored_hashed_and_usable():
    client, store = build()
    r = client.post("/api/auth/login", json={"credential": "good"})
    assert r.status_code == 200
    body = r.json()
    assert len(body["token"]) >= 43 and body["site_ids"] == [str(SITE)]
    assert store.get_session(body["token"]) is None  # lưu băm, không lưu token thô
    assert store.get_session(hash_token(body["token"])) is not None
    second = client.post("/api/auth/login", json={"credential": "good"}).json()["token"]
    assert second != body["token"]
    # token dùng được cho API có xác thực
    h = {"Authorization": f"Bearer {body['token']}", "X-Site-Id": str(SITE)}
    assert client.get("/api/cleaning/orders", headers=h).status_code == 503  # qua xác thực, chưa cấu hình service


def test_bad_credential_unknown_or_locked_user_all_look_the_same():
    client, _ = build()
    for cred in ("bad", "ghost"):
        r = client.post("/api/auth/login", json={"credential": cred})
        assert r.status_code == 401 and r.json()["detail"] == "thông tin xác thực không hợp lệ"
    locked, _ = build(state="locked")
    r = locked.post("/api/auth/login", json={"credential": "good"})
    assert r.status_code == 401 and r.json()["detail"] == "thông tin xác thực không hợp lệ"


def test_user_without_any_active_grant_gets_no_session():
    client, store = build(with_grant=False)
    assert client.post("/api/auth/login", json={"credential": "good"}).status_code == 403


def test_logout_revokes_only_that_session():
    client, _ = build()
    t1 = client.post("/api/auth/login", json={"credential": "good"}).json()["token"]
    t2 = client.post("/api/auth/login", json={"credential": "good"}).json()["token"]
    assert client.post("/api/auth/logout", headers={"Authorization": f"Bearer {t1}"}).status_code == 204
    h1 = {"Authorization": f"Bearer {t1}", "X-Site-Id": str(SITE)}
    h2 = {"Authorization": f"Bearer {t2}", "X-Site-Id": str(SITE)}
    assert client.get("/api/cleaning/orders", headers=h1).status_code == 401
    assert client.get("/api/cleaning/orders", headers=h2).status_code == 503
    assert client.post("/api/auth/logout").status_code == 401


def test_verifier_crash_is_503_without_details():
    class Boom:
        def verify(self, credential):
            raise RuntimeError("idp secret stack")

    store = InMemoryAuthRepository()
    client = TestClient(create_app(store, session_store=store, identity_verifier=Boom()))
    r = client.post("/api/auth/login", json={"credential": "x"})
    assert r.status_code == 503 and "secret" not in r.text


def test_lock_account_revokes_every_session():
    client, store = build()
    token = client.post("/api/auth/login", json={"credential": "good"}).json()["token"]
    assert store.revoke_user_sessions(USER, NOW) == 1
    h = {"Authorization": f"Bearer {token}", "X-Site-Id": str(SITE)}
    assert client.get("/api/cleaning/orders", headers=h).status_code == 401


def test_oversized_body_rejected_and_logout_backend_failure_is_503():
    client, store = build()
    assert client.post("/api/auth/login", content=b"x" * 20000,
                       headers={"content-type": "application/json"}).status_code == 413

    def boom(token_hash, now):
        raise ConnectionError("db down with secret")

    store.revoke_session = boom
    r = client.post("/api/auth/logout", headers={"Authorization": "Bearer abc"})
    assert r.status_code == 503 and "secret" not in r.text


def test_me_reports_identity_roles_and_effective_permissions_only_for_the_session_site():
    client, store = build()
    token = client.post("/api/auth/login", json={"credential": "good"}).json()["token"]
    h = {"Authorization": f"Bearer {token}", "X-Site-Id": str(SITE)}
    me = client.get("/api/auth/me", headers=h)
    assert me.status_code == 200, me.text
    body = me.json()
    assert body["user_id"] == str(USER) and body["site_id"] == str(SITE) and body["roles"] == ["QL"]
    assert "01.approve_schedule" in body["permissions"]
    assert "05.approve_obligation" not in body["permissions"]  # có điều kiện, chưa cấp rõ
    assert "07.approve_grant" not in body["permissions"]
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}", "X-Site-Id": str(uuid4())}).status_code == 403
    store.add_grant(Grant(USER, SITE, Role.QL, NOW - timedelta(days=1), None, "active", 1, frozenset({SITE_WIDE}),
                          frozenset({"05.approve_obligation", "05.confirm_provider"})))
    after = client.get("/api/auth/me", headers=h).json()["permissions"]
    assert "05.approve_obligation" not in after and "05.confirm_provider" not in after  # loại trừ fail closed


def test_me_ignores_pending_expired_denied_other_site_grants_and_spoofed_identity():
    client, store = build()
    other_site = uuid4()
    store._site_orgs[other_site] = ORG
    full = frozenset({SITE_WIDE})
    store.add_grant(Grant(USER, SITE, Role.TK, NOW - timedelta(days=1), None, "pending", 1, full))
    store.add_grant(Grant(USER, SITE, Role.GS, NOW - timedelta(days=2), NOW - timedelta(days=1), "active", 1, full))
    store.add_grant(Grant(USER, SITE, Role.VH, NOW - timedelta(days=1), None, "active", 1, full,
                          denied=frozenset({"01.update_task"})))
    store.add_grant(Grant(USER, other_site, Role.HD, NOW - timedelta(days=1), None, "active", 1, full))
    token = client.post("/api/auth/login", json={"credential": "good"}).json()["token"]
    h = {"Authorization": f"Bearer {token}", "X-Site-Id": str(SITE), "X-User-Id": str(uuid4()), "X-Role": "QT"}
    body = client.get("/api/auth/me", headers=h).json()
    assert body["user_id"] == str(USER) and body["roles"] == ["QL", "VH"]  # pending/hết hạn/cơ sở khác không có mặt
    assert "06.post_ledger" not in body["permissions"] and "01.confirm_task" not in body["permissions"]
    assert "01.update_task" not in body["permissions"]  # deny thắng
    assert "05.manage_contract" not in body["permissions"]  # quyền của cơ sở khác
    assert "07.manage_grants" not in body["permissions"]  # header giả vai trò bị bỏ qua
    assert set(body["site_ids"]) == {str(SITE), str(other_site)}


def test_me_lists_resource_scoped_permissions_separately_from_site_wide():
    client, store = build()
    contract = uuid4()
    kh = uuid4()
    store.add_user("idp", "kh", kh)
    store.add_grant(Grant(kh, SITE, Role.KH, NOW - timedelta(days=1), None, "active", 1,
                          frozenset({("contract", contract)}), frozenset({"05.respond_sign"})))
    store.add_grant(Grant(USER, SITE, Role.GS, NOW - timedelta(days=1), None, "active", 1,
                          frozenset({("zone", contract)})))
    client.app.state.identity_verifier.known["kh"] = ("idp", "kh")
    token = client.post("/api/auth/login", json={"credential": "kh"}).json()["token"]
    body = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}", "X-Site-Id": str(SITE)}).json()
    assert body["permissions"] == []  # không có quyền toàn cơ sở
    assert {"permission": "05.respond_sign", "scope_kind": "contract", "scope_id": str(contract)} in body["scoped_permissions"]
    assert all(p["permission"] != "05.approve_obligation" for p in body["scoped_permissions"])  # chưa cấp rõ
    ql_token = client.post("/api/auth/login", json={"credential": "good"}).json()["token"]
    ql = client.get("/api/auth/me", headers={"Authorization": f"Bearer {ql_token}", "X-Site-Id": str(SITE)}).json()
    assert {"permission": "03.inspect", "scope_kind": "zone", "scope_id": str(contract)} in ql["scoped_permissions"]
    assert all(p["permission"] not in ql["permissions"] for p in ql["scoped_permissions"])  # không lặp quyền toàn cơ sở


def test_me_scoped_permissions_are_deduplicated_and_ignore_pending_denied_expired_grants():
    client, store = build()
    res = uuid4()
    person = uuid4()
    store.add_user("idp", "scoped", person)
    scope = frozenset({("contract", res)})
    past = NOW - timedelta(days=2)
    store.add_grant(Grant(person, SITE, Role.KH, NOW - timedelta(days=1), None, "active", 1, scope,
                          frozenset({"05.respond_sign"})))
    store.add_grant(Grant(person, SITE, Role.KH, NOW - timedelta(days=1), None, "active", 1, scope,
                          frozenset({"05.respond_sign"})))  # trùng hệt: chỉ một mục
    store.add_grant(Grant(person, SITE, Role.KH, NOW - timedelta(days=1), None, "pending", 1,
                          frozenset({("contract", uuid4())}), frozenset({"05.respond_sign"})))
    store.add_grant(Grant(person, SITE, Role.KH, past, NOW - timedelta(days=1), "active", 1,
                          frozenset({("contract", uuid4())}), frozenset({"05.respond_sign"})))
    store.add_grant(Grant(person, SITE, Role.KH, NOW - timedelta(days=1), None, "active", 1, scope,
                          denied=frozenset({"01.view_result"})))
    client.app.state.identity_verifier.known["scoped"] = ("idp", "scoped")
    token = client.post("/api/auth/login", json={"credential": "scoped"}).json()["token"]
    body = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}", "X-Site-Id": str(SITE)}).json()
    entries = body["scoped_permissions"]
    assert entries.count({"permission": "05.respond_sign", "scope_kind": "contract", "scope_id": str(res)}) == 1
    assert all(e["scope_id"] == str(res) for e in entries)  # pending/hết hạn không lộ tài nguyên khác
    assert all(e["permission"] != "01.view_result" for e in entries)  # deny thắng
    assert entries == sorted(entries, key=lambda e: (e["permission"], e["scope_kind"], e["scope_id"]))

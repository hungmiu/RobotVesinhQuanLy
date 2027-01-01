from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from fastapi.testclient import TestClient

from app.core.auth import InMemoryAuthRepository, SessionRecord
from app.main import create_app
from app.modules.admin.domain import SITE_WIDE, Grant, Role, Session, revoke_user_sessions
from app.modules.inventory.domain import Balance, Lot, Material, Warehouse
from app.modules.inventory.repository import InMemoryInventoryRepository
from app.modules.inventory.service import InventoryService

NOW = datetime.now(timezone.utc)
SITE_A, SITE_B, ORG, USER = uuid4(), uuid4(), uuid4(), uuid4()


def build():
    inv = InMemoryInventoryRepository()
    material = Material(uuid4(), ORG, "SOAP", "Soap", "L", frozenset())
    lot = Lot(uuid4(), material.id, "L1")
    inv.bind_site_org(SITE_A, ORG)
    inv.bind_site_org(SITE_B, ORG)
    inv.put_material(ORG, material)
    inv.put_lot(SITE_A, lot)
    for site, code in ((SITE_A, "A"), (SITE_B, "B")):
        w = Warehouse(uuid4(), site, code, code)
        inv.put_warehouse(w)
        inv.put_balance(Balance(site, w.id, lot.id, Decimal("5")))
    auth = InMemoryAuthRepository()
    session = Session(USER, NOW + timedelta(hours=1), site_ids={SITE_A})
    auth.add_session("tok", SessionRecord(session, ORG))
    auth.add_grant(Grant(USER, SITE_A, Role.TK, NOW - timedelta(days=1), None, "active", 1, frozenset({SITE_WIDE})))
    auth.add_grant(Grant(USER, SITE_B, Role.TK, NOW - timedelta(days=1), None, "active", 1, frozenset({SITE_WIDE})))
    app = create_app(auth, InventoryService(inv))
    return TestClient(app), session


def get(client, token="tok", site=SITE_A):
    h = {}
    if token:
        h["Authorization"] = f"Bearer {token}"
    if site:
        h["X-Site-Id"] = str(site)
    return client.get("/api/inventory/balances", headers=h)


def test_valid_session_reads_own_site_only():
    client, _ = build()
    r = get(client)
    assert r.status_code == 200 and len(r.json()) == 1
    assert r.json()[0]["site_id"] == str(SITE_A)


def test_no_token_or_bad_token_is_401():
    client, _ = build()
    assert get(client, token=None).status_code == 401
    assert get(client, token="nope").status_code == 401


def test_site_outside_session_is_403_even_if_grant_exists():
    client, _ = build()
    assert get(client, site=SITE_B).status_code == 403


def test_missing_site_header_is_400():
    client, _ = build()
    assert get(client, site=None).status_code == 400


def test_revoked_session_blocked_while_open():
    client, session = build()
    assert get(client).status_code == 200
    revoke_user_sessions([session], USER, NOW)
    assert get(client).status_code == 401


def test_client_cannot_inject_role_by_header():
    client, _ = build()
    r = client.get("/api/inventory/balances", headers={"X-Role": "QT", "X-User": str(USER), "X-Site-Id": str(SITE_A)})
    assert r.status_code == 401


def test_unconfigured_app_fails_closed():
    r = TestClient(create_app()).get("/api/inventory/balances")
    assert r.status_code == 503


def test_forged_role_headers_do_not_change_identity_with_valid_token():
    client, _ = build()
    h = {"Authorization": "Bearer tok", "X-Site-Id": str(SITE_A), "X-Role": "QT", "X-User": str(uuid4())}
    r = client.get("/api/inventory/balances", headers=h)
    assert r.status_code == 200  # vẫn là phiên của USER (TK); header giả bị bỏ qua
    # TK không có 06.catalog: nếu header X-Role=QT có tác dụng thì tạo vật tư sẽ lọt, ở đây phải bị từ chối
    r2 = client.post("/api/inventory/materials", headers=h,
                     json={"code": "X", "name": "X", "base_unit": "L"})
    assert r2.status_code == 403

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from app.core.auth import InMemoryAuthRepository, SessionRecord
from app.main import create_app
from app.modules.admin.domain import SITE_WIDE, Grant, Role, Session
from app.modules.cleaning.repository import InMemoryCleaningRepository
from app.modules.cleaning.service import CleaningService

NOW = datetime.now(timezone.utc)
SITE, ORG, ZONE, OTHER_ZONE = uuid4(), uuid4(), uuid4(), uuid4()
USERS = {role: uuid4() for role in ("QT", "QL", "QL2", "VH", "VH2", "GS", "KH")}
ROLES = {"QT": Role.QT, "QL": Role.QL, "QL2": Role.QL, "VH": Role.VH, "VH2": Role.VH, "GS": Role.GS, "KH": Role.KH}


def build(scoped_vh2=None, cleaning_repo=None):
    auth = InMemoryAuthRepository()
    for name, uid in USERS.items():
        auth.add_session(name, SessionRecord(Session(uid, NOW + timedelta(hours=1), site_ids={SITE}), ORG))
        scopes = frozenset({SITE_WIDE})
        if name == "VH2" and scoped_vh2:
            scopes = frozenset({("zone", scoped_vh2)})
        auth.add_grant(Grant(uid, SITE, ROLES[name], NOW - timedelta(days=1), None, "active", 1, scopes))
    service = CleaningService(cleaning_repo or InMemoryCleaningRepository(), lambda site: "UTC")
    return TestClient(create_app(auth, cleaning_service=service))


def call(client, who, method, path, **kw):
    headers = {"Authorization": f"Bearer {who}", "X-Site-Id": str(SITE)}
    return client.request(method, f"/api/cleaning{path}", headers=headers, **kw)


def zone_version(client):
    r = call(client, "QT", "POST", f"/zones/{ZONE}/versions",
             json={"name": "Sảnh", "area_m2": "16", "surface": "tile", "valid_from": "2026-01-01T00:00:00Z"})
    assert r.status_code == 201, r.text


def test_unconfigured_service_fails_closed():
    r = TestClient(create_app(InMemoryAuthRepository())).get("/api/cleaning/orders")
    assert r.status_code in (401, 503)


def test_roles_gate_zone_plan_and_publish(cleaning_repository_backend):
    c = build(cleaning_repo=cleaning_repository_backend[1])
    zone_version(c)
    body = {"zone_id": str(ZONE), "freq": "daily", "times": ["08:00:00"], "duration_minutes": 60,
            "first_day": "2026-06-01", "last_day": "2026-06-03"}
    assert call(c, "VH", "POST", "/plans", json=body).status_code == 403
    assert call(c, "QT", "POST", "/plans", json=body).status_code == 403  # QT khai báo vùng, không lập lịch
    assert call(c, "QL", "POST", "/plans", json={**body, "freq": "weekly"}).status_code == 422  # thiếu thứ trong tuần
    plan = call(c, "QL", "POST", "/plans", json=body)
    assert plan.status_code == 201
    pid = plan.json()["id"]
    assert call(c, "QL", "POST", f"/plans/{pid}/publish").status_code == 409  # chưa duyệt
    assert call(c, "QL", "POST", f"/plans/{pid}/approve").status_code == 409  # người lập không tự duyệt
    assert call(c, "QL2", "POST", f"/plans/{pid}/approve").status_code == 200
    assert call(c, "QL", "POST", f"/plans/{pid}/publish").json()["created"] == 3
    assert call(c, "QL", "POST", f"/plans/{pid}/publish").json()["skipped"] == 3


def test_order_lifecycle_over_http_with_assignment_and_independent_inspection(cleaning_repository_backend):
    c = build(cleaning_repo=cleaning_repository_backend[1])
    zone_version(c)
    slot = {"start_at": "2026-06-10T08:00:00Z", "due_at": "2026-06-10T09:00:00Z"}
    o = call(c, "QL", "POST", "/orders", json={"zone_id": str(ZONE), "source": "adhoc", **slot}).json()
    oid = o["id"]
    item = call(c, "QL", "POST", f"/orders/{oid}/items", json={"mandatory": True}).json()
    assert call(c, "VH", "POST", f"/orders/{oid}/assign", json={"assignees": [str(USERS["VH"])]}).status_code == 403
    assert call(c, "QL", "POST", f"/orders/{oid}/assign", json={"assignees": [str(USERS["VH"])]}).status_code == 200
    path = f"/orders/{oid}/items/{item['id']}/progress"
    assert call(c, "VH2", "POST", path, json={"expected_ver": 1, "progress": "1"}).status_code == 403  # không được giao
    assert call(c, "VH", "POST", path, json={"expected_ver": 9, "progress": "1"}).status_code == 409  # sai phiên bản
    assert call(c, "VH", "POST", path, json={"expected_ver": 1, "progress": "1"}).status_code == 200
    assert call(c, "VH", "POST", f"/orders/{oid}/inspect", json={"accepted": True}).status_code == 403
    assert call(c, "VH", "POST", f"/orders/{oid}/request-inspection").status_code == 200
    assert call(c, "GS", "POST", f"/orders/{oid}/inspect", json={"accepted": True}).json()["state"] == "closed"


def test_zone_scoped_grant_hides_other_zones_and_unknown_site_orders(cleaning_repository_backend):
    c = build(scoped_vh2=OTHER_ZONE, cleaning_repo=cleaning_repository_backend[1])
    zone_version(c)
    slot = {"start_at": "2026-06-10T08:00:00Z", "due_at": "2026-06-10T09:00:00Z"}
    o = call(c, "QL", "POST", "/orders", json={"zone_id": str(ZONE), "source": "adhoc", **slot}).json()
    assert call(c, "VH2", "GET", f"/orders/{o['id']}").status_code == 403
    assert call(c, "VH2", "GET", "/orders").json() == []
    assert len(call(c, "QL", "GET", "/orders").json()) == 1
    assert call(c, "QL", "GET", f"/orders/{uuid4()}").status_code == 404


def test_handover_by_unassigned_worker_is_forbidden_and_missing_receiver_notifies(cleaning_repository_backend):
    c = build(cleaning_repo=cleaning_repository_backend[1])
    zone_version(c)
    slot = {"start_at": "2026-06-10T08:00:00Z", "due_at": "2026-06-10T09:00:00Z"}
    oid = call(c, "QL", "POST", "/orders", json={"zone_id": str(ZONE), "source": "adhoc", **slot}).json()["id"]
    call(c, "QL", "POST", f"/orders/{oid}/assign", json={"assignees": [str(USERS["VH"])]})
    assert call(c, "VH2", "POST", f"/orders/{oid}/handover", json={}).status_code == 403
    assert call(c, "VH", "POST", f"/orders/{oid}/handover", json={}).status_code == 403  # chỉ QL bàn giao
    r = call(c, "QL", "POST", f"/orders/{oid}/handover", json={}).json()
    assert r["pending"] is False and r["notify_manager"] is True
    # người nhận không có grant ở vùng: bị từ chối dù client gửi ID hợp lệ bất kỳ
    r = call(c, "QL", "POST", f"/orders/{oid}/handover", json={"receiver_id": str(uuid4())}).json()
    assert r["pending"] is False
    r = call(c, "QL", "POST", f"/orders/{oid}/handover", json={"receiver_id": str(USERS["VH2"])}).json()
    assert r["pending"] is True and r["order"]["assignees"] == [str(USERS["VH"])]  # chưa đổi cho đến khi nhận
    assert call(c, "VH", "POST", f"/orders/{oid}/handover/accept").status_code == 403
    assert call(c, "VH2", "POST", f"/orders/{oid}/handover/accept").json()["assignees"] == [str(USERS["VH2"])]


def test_read_scope_worker_sees_only_assigned_and_customer_only_closed_without_assignees(cleaning_repository_backend):
    c = build(cleaning_repo=cleaning_repository_backend[1])
    zone_version(c)
    slot = {"start_at": "2026-06-10T08:00:00Z", "due_at": "2026-06-10T09:00:00Z"}
    mine = call(c, "QL", "POST", "/orders", json={"zone_id": str(ZONE), "source": "adhoc", **slot}).json()["id"]
    slot2 = {"start_at": "2026-06-11T08:00:00Z", "due_at": "2026-06-11T09:00:00Z"}
    other = call(c, "QL", "POST", "/orders", json={"zone_id": str(ZONE), "source": "adhoc", **slot2}).json()["id"]
    call(c, "QL", "POST", f"/orders/{mine}/assign", json={"assignees": [str(USERS["VH"])]})
    assert [o["id"] for o in call(c, "VH", "GET", "/orders").json()] == [mine]
    assert call(c, "VH", "GET", f"/orders/{other}").status_code == 404
    assert call(c, "QT", "GET", "/orders").json() == []  # QT cấu hình vùng, không xem phiếu
    assert call(c, "KH", "GET", "/orders").json() == []
    item = call(c, "QL", "POST", f"/orders/{mine}/items", json={"mandatory": True}).json()
    call(c, "VH", "POST", f"/orders/{mine}/items/{item['id']}/progress", json={"expected_ver": 1, "progress": "1"})
    call(c, "VH", "POST", f"/orders/{mine}/request-inspection")
    call(c, "GS", "POST", f"/orders/{mine}/inspect", json={"accepted": True})
    assert call(c, "KH", "GET", "/orders").json() == []  # chưa có liên kết khách hàng/hợp đồng: fail closed
    assert call(c, "KH", "GET", f"/orders/{mine}").status_code == 404


def test_customer_can_submit_complaint_server_side_time_and_pending_verification(cleaning_repository_backend):
    c = build(cleaning_repo=cleaning_repository_backend[1])
    zone_version(c)
    r = call(c, "KH", "POST", "/complaints", json={"zone_id": str(ZONE)})
    assert r.status_code == 201 and r.json()["state"] == "pending_verification" and r.json()["source"] == "complaint"
    assert call(c, "VH", "POST", "/complaints", json={"zone_id": str(ZONE)}).status_code == 403

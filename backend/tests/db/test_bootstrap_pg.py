"""Khói toàn ngăn xếp: build_app nối PostgreSQL thật cho mọi module; phiên PG thật đi qua router tới repository Pg."""
import uuid

import pytest
from fastapi.testclient import TestClient

from app.bootstrap import build_app, site_timezone_lookup
from app.core.pg import connect_from_dsn
from tests.db.test_auth_pg import seed


def headers(s):
    return {"Authorization": f"Bearer {s['token']}", "X-Site-Id": str(s["site"])}


@pytest.fixture()
def client(pg_uri):
    return TestClient(build_app(pg_uri))


def test_health_and_unauthenticated_requests(client):
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/inventory/balances").status_code == 401


def test_inventory_route_reads_postgres_through_real_session(conn, client):
    s = seed(conn, role="TK")
    response = client.get("/api/inventory/balances", headers=headers(s))
    assert response.status_code == 200 and response.json() == []


def test_cleaning_and_contracts_routes_use_postgres_repositories(conn, client):
    s = seed(conn, role="QL")
    assert client.get("/api/cleaning/orders", headers=headers(s)).status_code == 200
    assert client.get("/api/contracts/contracts", headers=headers(s)).status_code == 200


def test_role_without_permission_is_still_403(conn, client):
    s = seed(conn, role="KH")
    assert client.get("/api/inventory/balances", headers=headers(s)).status_code == 403


def test_site_timezone_comes_from_org_sites(conn, pg_uri):
    s = seed(conn)
    lookup = site_timezone_lookup(connect_from_dsn(pg_uri))
    assert lookup(s["site"]) == "UTC"
    with pytest.raises(LookupError):
        lookup(uuid.uuid4())


def test_database_unavailable_escaping_a_service_is_503_not_500(pg_uri):
    from app.core.pg import DatabaseUnavailableError

    app = build_app(pg_uri)

    @app.get("/api/_probe_db_down")
    def probe():
        raise DatabaseUnavailableError(retryable=True)

    response = TestClient(app, raise_server_exceptions=False).get("/api/_probe_db_down")
    assert response.status_code == 503 and response.headers["Retry-After"] == "5"
    assert "Traceback" not in response.text

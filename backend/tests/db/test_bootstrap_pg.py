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


def test_dev_login_seed_and_real_session_end_to_end(pg_uri, monkeypatch, capsys):
    """seed_dev -> POST /api/auth/login (dev verifier) -> phiên PG -> route thật; quyền vẫn theo vai trò."""
    import importlib.util
    import pathlib

    from app.core.dev_login import DevIdentityVerifier

    path = pathlib.Path(__file__).resolve().parents[3] / "tools" / "seed_dev.py"
    spec = importlib.util.spec_from_file_location("seed_dev", path)
    seed_dev = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(seed_dev)
    monkeypatch.setenv("VCLEAN_DATABASE_URL", pg_uri)
    monkeypatch.setenv("VCLEAN_ENV", "dev")
    assert seed_dev.main() == 0 and seed_dev.main() == 0  # chạy lại an toàn
    site = next(line for line in capsys.readouterr().out.splitlines() if line.startswith("site_id=")).split()[0][8:]
    client = TestClient(build_app(pg_uri, identity_verifier=DevIdentityVerifier("dev-secret-123")))

    assert client.post("/api/auth/login", json={"credential": "wrong:dev-tk"}).status_code == 401
    assert client.post("/api/auth/login", json={"credential": "dev-secret-123:nobody"}).status_code == 401
    login = client.post("/api/auth/login", json={"credential": "dev-secret-123:dev-tk"})
    assert login.status_code == 200, login.text
    auth = {"Authorization": f"Bearer {login.json()['token']}", "X-Site-Id": site}
    assert client.get("/api/inventory/balances", headers=auth).status_code == 200
    kh = client.post("/api/auth/login", json={"credential": "dev-secret-123:dev-kh"}).json()["token"]
    assert client.get("/api/inventory/balances",
                      headers={"Authorization": f"Bearer {kh}", "X-Site-Id": site}).status_code == 403


def test_dev_verifier_rejects_short_secret_and_bad_format():
    from app.core.dev_login import DevIdentityVerifier

    with pytest.raises(ValueError):
        DevIdentityVerifier("short")
    verifier = DevIdentityVerifier("dev-secret-123")
    assert verifier.verify("dev-secret-123:u") == ("dev", "u")
    assert verifier.verify("dev-secret-123:") is None and verifier.verify("nocolon") is None
    assert verifier.verify("other:u") is None


def test_seed_grants_are_never_self_approved(pg_uri, monkeypatch, conn):
    import importlib.util
    import pathlib

    path = pathlib.Path(__file__).resolve().parents[3] / "tools" / "seed_dev.py"
    spec = importlib.util.spec_from_file_location("seed_dev2", path)
    seed_dev = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(seed_dev)
    monkeypatch.setenv("VCLEAN_DATABASE_URL", pg_uri)
    monkeypatch.setenv("VCLEAN_ENV", "dev")
    assert seed_dev.main() == 0
    bad = conn.execute("select count(*) from iam.approvals a join iam.grants g on g.approval_id=a.id "
                       "join iam.users u on u.id = g.user_id where u.issuer = 'dev' "
                       "and (a.reviewer_id = g.user_id or a.maker_id = a.reviewer_id)").fetchone()[0]
    assert bad == 0
    assert conn.execute("select count(*) from iam.grants g join iam.users u on u.id=g.user_id where u.issuer='dev'").fetchone()[0] >= 10


def test_dev_login_gate_requires_env_dev_and_secret(pg_uri, monkeypatch):
    from app.main import create_app_from_env

    monkeypatch.setenv("VCLEAN_DATABASE_URL", pg_uri)
    monkeypatch.setenv("VCLEAN_DEV_LOGIN_SECRET", "dev-secret-123")
    monkeypatch.delenv("VCLEAN_ENV", raising=False)
    assert create_app_from_env().state.identity_verifier is None
    monkeypatch.setenv("VCLEAN_ENV", "prod")
    assert create_app_from_env().state.identity_verifier is None
    monkeypatch.setenv("VCLEAN_ENV", "dev")
    assert create_app_from_env().state.identity_verifier is not None
    monkeypatch.delenv("VCLEAN_DEV_LOGIN_SECRET")
    assert create_app_from_env().state.identity_verifier is None


def test_seed_refuses_to_run_outside_dev_environment(pg_uri, monkeypatch, conn):
    import importlib.util
    import pathlib

    path = pathlib.Path(__file__).resolve().parents[3] / "tools" / "seed_dev.py"
    spec = importlib.util.spec_from_file_location("seed_dev3", path)
    seed_dev = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(seed_dev)
    monkeypatch.setenv("VCLEAN_DATABASE_URL", pg_uri)
    before = conn.execute("select count(*) from iam.users where issuer='dev'").fetchone()[0]
    for env in (None, "prod", "Dev"):
        monkeypatch.delenv("VCLEAN_ENV", raising=False) if env is None else monkeypatch.setenv("VCLEAN_ENV", env)
        assert seed_dev.main() == 2
    assert conn.execute("select count(*) from iam.users where issuer='dev'").fetchone()[0] == before

"""PostgreSQL tạm (pgserver) đã chạy migration; bỏ qua toàn bộ test db nếu không có pgserver/psycopg."""
import pytest

pgserver = pytest.importorskip("pgserver")
psycopg = pytest.importorskip("psycopg")

@pytest.fixture()
def conn(pg_uri):
    with psycopg.connect(pg_uri) as c:
        yield c

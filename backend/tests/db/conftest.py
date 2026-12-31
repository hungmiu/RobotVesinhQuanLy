"""PostgreSQL tạm (pgserver) đã chạy migration; bỏ qua toàn bộ test db nếu không có pgserver/psycopg."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

pgserver = pytest.importorskip("pgserver")
psycopg = pytest.importorskip("psycopg")

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="session")
def pg_uri(tmp_path_factory):
    server = pgserver.get_server(tmp_path_factory.mktemp("pg"), cleanup_mode="stop")
    uri = server.get_uri()
    env = {**os.environ, "VCLEAN_DATABASE_URL": uri.replace("postgresql://", "postgresql+psycopg://"),
           "VCLEAN_SKIP_EXTENSIONS": "1"}  # pgserver không kèm btree_gist
    out = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env,
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stderr[-2000:]
    return uri


@pytest.fixture()
def conn(pg_uri):
    with psycopg.connect(pg_uri) as c:
        yield c

"""Schema ban đầu: 11 schema, 96 bảng (sinh từ tools/gen_schema.py)."""
import os
from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None

SQL = Path(__file__).resolve().parents[2] / "schema" / "0001_initial.sql"
SCHEMAS = ["clean", "contract", "fleet", "iam", "iot", "mobile", "ops", "org", "report", "stock", "sys"]


def upgrade() -> None:
    # Chỉ cho môi trường dev dùng Postgres không có contrib (btree_gist): không dùng ở staging/production.
    skip_ext = os.environ.get("VCLEAN_SKIP_EXTENSIONS") == "1"
    for stmt in SQL.read_text(encoding="utf-8").split(";\n"):
        if not stmt.strip():
            continue
        if skip_ext and "CREATE EXTENSION" in stmt:
            continue
        op.execute(stmt)


def downgrade() -> None:
    for s in SCHEMAS:
        op.execute(f"DROP SCHEMA IF EXISTS {s} CASCADE")

"""Schema ban đầu: 11 schema, 96 bảng (sinh từ tools/gen_schema.py)."""
from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None

SQL = Path(__file__).resolve().parents[2] / "schema" / "0001_initial.sql"
SCHEMAS = ["clean", "contract", "fleet", "iam", "iot", "mobile", "ops", "org", "report", "stock", "sys"]


def upgrade() -> None:
    for stmt in SQL.read_text(encoding="utf-8").split(";\n"):
        if stmt.strip():
            op.execute(stmt)


def downgrade() -> None:
    for s in SCHEMAS:
        op.execute(f"DROP SCHEMA IF EXISTS {s} CASCADE")

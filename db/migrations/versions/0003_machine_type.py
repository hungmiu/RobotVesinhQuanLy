"""Thêm fleet.models.machine_type (nguồn loại máy cho P02/P06)."""
from pathlib import Path

from alembic import op

revision = "0003"
down_revision = "0002"

SQL = Path(__file__).resolve().parents[2] / "schema" / "0003_machine_type.sql"


def upgrade() -> None:
    for stmt in SQL.read_text(encoding="utf-8").split(";\n"):
        if stmt.strip() and not stmt.lstrip().startswith("--"):
            op.execute(stmt)


def downgrade() -> None:
    op.execute('ALTER TABLE fleet.models DROP COLUMN IF EXISTS "machine_type"')

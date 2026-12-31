"""Thêm fleet.models.machine_type (nguồn loại máy cho P02/P06)."""
from pathlib import Path

from alembic import op

revision = "0003"
down_revision = "0002"

SQL = Path(__file__).resolve().parents[2] / "schema" / "0003_machine_type.sql"


def statements() -> list[str]:
    """Tách file SQL thành từng câu lệnh; bỏ dòng chú thích nhưng KHÔNG bỏ câu lệnh đi kèm chú thích."""
    text = SQL.read_text(encoding="utf-8")
    lines = [ln for ln in text.splitlines() if not ln.lstrip().startswith("--")]
    return [s.strip() for s in "\n".join(lines).split(";") if s.strip()]


def upgrade() -> None:
    for stmt in statements():
        op.execute(stmt)


def downgrade() -> None:
    op.execute('ALTER TABLE fleet.models DROP COLUMN IF EXISTS "machine_type"')

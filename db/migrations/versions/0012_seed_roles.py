"""Gieo 10 vai trò cố định để API quản lý grant dùng được trên cơ sở dữ liệu mới."""
from pathlib import Path

from alembic import op

revision = "0012"
down_revision = "0011"

SQL = Path(__file__).resolve().parents[2] / "schema" / "0012_seed_roles.sql"


def upgrade() -> None:
    lines = [ln for ln in SQL.read_text(encoding="utf-8").splitlines() if not ln.lstrip().startswith("--")]
    op.execute(chr(10).join(lines).strip().rstrip(";"))


def downgrade() -> None:
    # Cố ý không làm gì: vai trò là dữ liệu tham chiếu, migration không phân biệt được vai trò do nó tạo với vai trò đã có
    # từ trước; xóa có thể làm mất phân quyền. Gỡ thủ công nếu thật sự cần.
    pass

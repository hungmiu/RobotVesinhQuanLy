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
    # Chỉ xóa vai trò chưa có grant/quyền tham chiếu; vai trò đang dùng giữ nguyên (không mất dữ liệu phân quyền).
    op.execute(
        "DELETE FROM iam.roles r WHERE r.code IN ('VH','VS','QL','GS','KH','HD','KT','TK','QT','HT') "
        "AND NOT EXISTS (SELECT 1 FROM iam.grants g WHERE g.role_id = r.id) "
        "AND NOT EXISTS (SELECT 1 FROM iam.role_permissions rp WHERE rp.role_id = r.id)"
    )

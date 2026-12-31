"""Thêm iam.sessions.token_hash để tra phiên từ token."""
from pathlib import Path

from alembic import op

revision = "0004"
down_revision = "0003"

SQL = Path(__file__).resolve().parents[2] / "schema" / "0004_session_token.sql"


def statements() -> list[str]:
    """Tách file SQL thành từng câu lệnh; bỏ dòng chú thích nhưng KHÔNG bỏ câu lệnh đi kèm chú thích."""
    text = SQL.read_text(encoding="utf-8")
    lines = [ln for ln in text.splitlines() if not ln.lstrip().startswith("--")]
    return [s.strip() for s in "\n".join(lines).split(";") if s.strip()]


def upgrade() -> None:
    for stmt in statements():
        op.execute(stmt)


def downgrade() -> None:
    op.execute("ALTER TABLE iam.sessions DROP CONSTRAINT IF EXISTS uq_sessions_token_hash")
    op.execute('ALTER TABLE iam.sessions DROP COLUMN IF EXISTS "token_hash"')

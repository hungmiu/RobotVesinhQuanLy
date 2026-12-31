"""CHECK theo dòng: người lập khác người duyệt, ngày/hạn/lượng/diện tích hợp lệ."""
from pathlib import Path

from alembic import op

revision = "0002"
down_revision = "0001"

SQL = Path(__file__).resolve().parents[2] / "schema" / "0002_checks.sql"
DROPS = [("iam.approvals", "ck_approvals_maker_ne_reviewer"), ("contract.contracts", "ck_contracts_dates"),
         ("contract.occurrences", "ck_occurrences_due"), ("contract.settlement_lines", "ck_settlement_accepted"),
         ("org.zone_versions", "ck_zone_versions_area"), ("iot.sources", "ck_sources_period")]


def statements() -> list[str]:
    """Tách file SQL thành từng câu lệnh; bỏ dòng chú thích nhưng KHÔNG bỏ câu lệnh đi kèm chú thích."""
    text = SQL.read_text(encoding="utf-8")
    lines = [ln for ln in text.splitlines() if not ln.lstrip().startswith("--")]
    return [s.strip() for s in "\n".join(lines).split(";") if s.strip()]


def upgrade() -> None:
    for stmt in statements():
        op.execute(stmt)


def downgrade() -> None:
    for table, name in DROPS:
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}")

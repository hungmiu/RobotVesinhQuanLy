"""CHECK theo dòng: người lập khác người duyệt, ngày/hạn/lượng/diện tích hợp lệ."""
from pathlib import Path

from alembic import op

revision = "0002"
down_revision = "0001"

SQL = Path(__file__).resolve().parents[2] / "schema" / "0002_checks.sql"
DROPS = [("iam.approvals", "ck_approvals_maker_ne_reviewer"), ("contract.contracts", "ck_contracts_dates"),
         ("contract.occurrences", "ck_occurrences_due"), ("contract.settlement_lines", "ck_settlement_accepted"),
         ("org.zone_versions", "ck_zone_versions_area"), ("iot.sources", "ck_sources_period")]


def upgrade() -> None:
    for stmt in SQL.read_text(encoding="utf-8").split(";\n"):
        if stmt.strip() and not stmt.lstrip().startswith("--"):
            op.execute(stmt)


def downgrade() -> None:
    for table, name in DROPS:
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}")

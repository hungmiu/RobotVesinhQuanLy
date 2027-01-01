"""Persist inventory fields that were absent from the initial stock schema."""

from pathlib import Path

from alembic import op

revision = "0006"
down_revision = "0005"

SQL = Path(__file__).resolve().parents[2] / "schema" / "0006_inventory_repository.sql"


def upgrade() -> None:
    for statement in SQL.read_text(encoding="utf-8").split(";\n"):
        if statement.strip():
            op.execute(statement)


def downgrade() -> None:
    # The migration is additive; downgrade removes its constraints, columns and table.
    for statement in (
        "DROP TABLE IF EXISTS stock.minimums",
        "ALTER TABLE stock.balances DROP CONSTRAINT IF EXISTS ck_balances_nonnegative",
        "ALTER TABLE stock.consumptions DROP CONSTRAINT IF EXISTS ck_consumptions_status",
        "ALTER TABLE stock.consumptions DROP CONSTRAINT IF EXISTS ck_consumptions_quantities",
        "ALTER TABLE stock.consumptions DROP COLUMN IF EXISTS status",
        "ALTER TABLE stock.consumptions DROP COLUMN IF EXISTS returned_qty",
        "ALTER TABLE stock.counts DROP CONSTRAINT IF EXISTS ck_counts_nonnegative",
        "ALTER TABLE stock.counts DROP CONSTRAINT IF EXISTS ck_counts_state",
        "ALTER TABLE stock.counts DROP CONSTRAINT IF EXISTS fk_counts_approved_by_id",
        "ALTER TABLE stock.counts DROP COLUMN IF EXISTS decision_reason",
        "ALTER TABLE stock.counts DROP COLUMN IF EXISTS after_qty",
        "ALTER TABLE stock.counts DROP COLUMN IF EXISTS before_qty",
        "ALTER TABLE stock.counts DROP COLUMN IF EXISTS approved_by_id",
        "ALTER TABLE stock.counts DROP COLUMN IF EXISTS balance_ver",
        "ALTER TABLE stock.counts DROP COLUMN IF EXISTS state",
        "ALTER TABLE stock.transfers DROP CONSTRAINT IF EXISTS ck_transfers_receiver_confirmation",
        "ALTER TABLE stock.transfers DROP CONSTRAINT IF EXISTS ck_transfers_sender_confirmation",
        "ALTER TABLE stock.transfers DROP CONSTRAINT IF EXISTS ck_transfers_quantities",
        "ALTER TABLE stock.transfers DROP CONSTRAINT IF EXISTS fk_transfers_receiver_confirmed_by_id",
        "ALTER TABLE stock.transfers DROP CONSTRAINT IF EXISTS fk_transfers_sender_confirmed_by_id",
        "ALTER TABLE stock.transfers DROP CONSTRAINT IF EXISTS fk_transfers_sender_id",
        "ALTER TABLE stock.transfers DROP COLUMN IF EXISTS receiver_confirmed_by_id",
        "ALTER TABLE stock.transfers DROP COLUMN IF EXISTS sender_confirmed_by_id",
        "ALTER TABLE stock.transfers DROP COLUMN IF EXISTS sender_id",
        "ALTER TABLE stock.documents DROP COLUMN IF EXISTS machine_type",
    ):
        op.execute(statement)

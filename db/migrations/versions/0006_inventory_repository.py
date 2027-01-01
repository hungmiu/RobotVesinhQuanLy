"""Persist inventory fields that were absent from the initial stock schema."""

from pathlib import Path
import re

from alembic import op

revision = "0006"
down_revision = "0005"

SQL = Path(__file__).resolve().parents[2] / "schema" / "0006_inventory_repository.sql"


def statements() -> list[str]:
    """Split SQL only at top-level semicolons, including quoted DO blocks safely."""
    text = SQL.read_text(encoding="utf-8")
    result: list[str] = []
    current: list[str] = []
    quote: str | None = None
    dollar_tag: str | None = None
    block_comment_depth = 0
    line_comment = False
    index = 0

    while index < len(text):
        char = text[index]
        next_char = text[index + 1] if index + 1 < len(text) else ""

        if line_comment:
            if char == "\n":
                line_comment = False
                current.append(char)
            index += 1
            continue
        if block_comment_depth:
            if char == "/" and next_char == "*":
                block_comment_depth += 1
                index += 2
            elif char == "*" and next_char == "/":
                block_comment_depth -= 1
                index += 2
            else:
                index += 1
            continue
        if dollar_tag is not None:
            if text.startswith(dollar_tag, index):
                current.append(dollar_tag)
                index += len(dollar_tag)
                dollar_tag = None
            else:
                current.append(char)
                index += 1
            continue
        if quote is not None:
            current.append(char)
            if char == quote:
                if next_char == quote:
                    current.append(next_char)
                    index += 2
                    continue
                quote = None
            elif char == "\\" and next_char:
                current.append(next_char)
                index += 2
                continue
            index += 1
            continue

        if char == "-" and next_char == "-":
            line_comment = True
            index += 2
            continue
        if char == "/" and next_char == "*":
            block_comment_depth = 1
            index += 2
            continue
        if char in {"'", '"'}:
            quote = char
            current.append(char)
            index += 1
            continue
        if char == "$":
            match = re.match(r"\$[A-Za-z_][A-Za-z_0-9]*\$|\$\$", text[index:])
            if match:
                dollar_tag = match.group(0)
                current.append(dollar_tag)
                index += len(dollar_tag)
                continue
        if char == ";":
            statement = "".join(current).strip()
            if statement:
                result.append(statement)
            current.clear()
            index += 1
            continue

        current.append(char)
        index += 1

    statement = "".join(current).strip()
    if statement:
        result.append(statement)
    return result


def upgrade() -> None:
    for statement in statements():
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
        "ALTER TABLE stock.transfers DROP CONSTRAINT IF EXISTS fk_transfers_destination_site",
        "ALTER TABLE stock.transfers DROP CONSTRAINT IF EXISTS fk_transfers_source_site",
        "ALTER TABLE stock.transfers DROP CONSTRAINT IF EXISTS fk_transfers_site_id",
        "ALTER TABLE stock.transfers DROP CONSTRAINT IF EXISTS uq_transfers_site_id_id",
        "ALTER TABLE stock.transfers DROP COLUMN IF EXISTS receiver_confirmed_by_id",
        "ALTER TABLE stock.transfers DROP COLUMN IF EXISTS sender_confirmed_by_id",
        "ALTER TABLE stock.transfers DROP COLUMN IF EXISTS sender_id",
        "ALTER TABLE stock.transfers DROP COLUMN IF EXISTS site_id",
        "ALTER TABLE stock.lines DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE stock.documents DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE stock.documents DROP COLUMN IF EXISTS machine_type",
    ):
        op.execute(statement)

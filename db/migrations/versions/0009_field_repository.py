"""Persist the mobile field repository contract."""

from pathlib import Path
import re

from alembic import op

revision = "0009"
down_revision = "0008"

SQL = Path(__file__).resolve().parents[2] / "schema" / "0009_field_repository.sql"


def statements() -> list[str]:
    """Split SQL at top-level semicolons without breaking dollar-quoted blocks."""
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
    for statement in (
        "DROP TABLE IF EXISTS mobile.assignment_activity",
        "DROP TABLE IF EXISTS mobile.downloaded_assignments",
        "ALTER TABLE mobile.sync_ops DROP CONSTRAINT IF EXISTS ck_field_sync_result_object",
        "ALTER TABLE mobile.sync_ops DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE mobile.sync_ops DROP COLUMN IF EXISTS result",
        "ALTER TABLE mobile.evidence DROP CONSTRAINT IF EXISTS ck_field_evidence_metadata",
        "ALTER TABLE mobile.evidence DROP CONSTRAINT IF EXISTS fk_field_evidence_zone",
        "ALTER TABLE mobile.evidence DROP CONSTRAINT IF EXISTS uq_field_evidence_idempotency",
        "ALTER TABLE mobile.evidence DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE mobile.evidence DROP COLUMN IF EXISTS idempotency_key",
        "ALTER TABLE mobile.evidence DROP COLUMN IF EXISTS mime",
        "ALTER TABLE mobile.evidence DROP COLUMN IF EXISTS size_bytes",
        "ALTER TABLE mobile.evidence DROP COLUMN IF EXISTS digest",
        "ALTER TABLE mobile.evidence DROP COLUMN IF EXISTS zone_id",
        "ALTER TABLE mobile.checkins DROP CONSTRAINT IF EXISTS ck_field_checkins_scope",
        "ALTER TABLE mobile.checkins DROP CONSTRAINT IF EXISTS fk_field_checkins_actor",
        "ALTER TABLE mobile.checkins DROP CONSTRAINT IF EXISTS uq_field_checkins_assignment_checkpoint",
        "ALTER TABLE mobile.checkins DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE mobile.checkins DROP COLUMN IF EXISTS received_at",
        "ALTER TABLE mobile.checkins DROP COLUMN IF EXISTS device_id",
        "ALTER TABLE mobile.checkins DROP COLUMN IF EXISTS actor_user_id",
        "ALTER TABLE mobile.checkpoints DROP CONSTRAINT IF EXISTS ck_field_checkpoint_window",
        "ALTER TABLE mobile.checkpoints DROP COLUMN IF EXISTS insert_seq",
    ):
        op.execute(statement)

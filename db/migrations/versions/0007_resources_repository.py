"""Persist the resources domain fields and insertion order."""

from pathlib import Path
import re

from alembic import op

revision = "0007"
down_revision = "0006"

SQL = Path(__file__).resolve().parents[2] / "schema" / "0007_resources_repository.sql"


def statements() -> list[str]:
    """Split SQL at top-level semicolons without breaking quoted or dollar blocks."""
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
    op.execute("""DO $$
    BEGIN
      IF EXISTS (
        SELECT 1 FROM iot.staff_now n
        LEFT JOIN iot.sources s ON s.site_id=n.site_id AND s.id=n.source_id
        WHERE s.id IS NULL
      ) THEN
        RAISE EXCEPTION '0007 resources downgrade: staff_now.source_id cannot be restored to an iot.sources reference';
      END IF;
    END $$""")
    for statement in (
        "DROP INDEX IF EXISTS ix_resources_reworks_site_assignment",
        "DROP INDEX IF EXISTS ix_resources_bindings_site_employee",
        "DROP INDEX IF EXISTS ix_resources_runs_site_assignment",
        "DROP TABLE IF EXISTS fleet.resource_order",
        "DROP TABLE IF EXISTS fleet.obligation_run_counts",
        "DROP TABLE IF EXISTS fleet.reworks",
        "DROP INDEX IF EXISTS uq_resources_one_open_placement_per_robot",
        "ALTER TABLE iot.staff_now DROP CONSTRAINT IF EXISTS fk_resources_staff_now_device_id",
        "ALTER TABLE iot.staff_now ADD CONSTRAINT fk_staff_now_source_id FOREIGN KEY (site_id,source_id) REFERENCES iot.sources(site_id,id) ON DELETE RESTRICT",
        "ALTER TABLE iot.staff_now DROP CONSTRAINT IF EXISTS ck_resources_staff_now_times",
        "ALTER TABLE iot.staff_now DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE iot.staff_now DROP COLUMN IF EXISTS calibrated",
        "ALTER TABLE iot.bindings DROP CONSTRAINT IF EXISTS ck_resources_binding_window",
        "ALTER TABLE iot.bindings DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE iot.devices DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE fleet.command_events DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE fleet.commands DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE fleet.maintenance DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE fleet.runs DROP CONSTRAINT IF EXISTS ck_resources_run_quantities",
        "ALTER TABLE fleet.runs DROP CONSTRAINT IF EXISTS ck_resources_run_window",
        "ALTER TABLE fleet.runs DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE fleet.runs DROP COLUMN IF EXISTS obligation_recorded",
        "ALTER TABLE fleet.runs DROP COLUMN IF EXISTS needs_reconciliation",
        "ALTER TABLE fleet.rosters DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE fleet.shifts DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE fleet.placements DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE fleet.placements DROP CONSTRAINT IF EXISTS ck_resources_placement_window",
        "ALTER TABLE fleet.robots DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE fleet.models DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE fleet.employees DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE clean.assignments DROP CONSTRAINT IF EXISTS ck_resources_assignment_window",
        "ALTER TABLE clean.assignments DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE clean.assignments DROP COLUMN IF EXISTS obligation_id",
        "ALTER TABLE clean.assignments DROP COLUMN IF EXISTS required_capability",
        "ALTER TABLE clean.assignments DROP COLUMN IF EXISTS required_skill",
    ):
        op.execute(statement)

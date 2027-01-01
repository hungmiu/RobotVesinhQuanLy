"""Persist cleaning domain fields and site scoped order people."""

from pathlib import Path
import re

from alembic import op

revision = "0011"
down_revision = "0010"

SQL = Path(__file__).resolve().parents[2] / "schema" / "0011_cleaning_repository.sql"


def statements() -> list[str]:
    """Split SQL on top-level semicolons without splitting quoted or dollar blocks."""
    text = SQL.read_text(encoding="utf-8")
    result: list[str] = []
    current: list[str] = []
    quote: str | None = None
    dollar_tag: str | None = None
    block_depth = 0
    line_comment = False
    index = 0
    while index < len(text):
        char = text[index]
        following = text[index + 1] if index + 1 < len(text) else ""
        if line_comment:
            if char == "\n":
                line_comment = False
                current.append(char)
            index += 1
            continue
        if block_depth:
            if char == "/" and following == "*":
                block_depth += 1
                index += 2
            elif char == "*" and following == "/":
                block_depth -= 1
                index += 2
            else:
                index += 1
            continue
        if dollar_tag:
            if text.startswith(dollar_tag, index):
                current.append(dollar_tag)
                index += len(dollar_tag)
                dollar_tag = None
            else:
                current.append(char)
                index += 1
            continue
        if quote:
            current.append(char)
            if char == quote:
                if following == quote:
                    current.append(following)
                    index += 2
                    continue
                quote = None
            elif char == "\\" and following:
                current.append(following)
                index += 2
                continue
            index += 1
            continue
        if char == "-" and following == "-":
            line_comment = True
            index += 2
            continue
        if char == "/" and following == "*":
            block_depth = 1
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
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM clean.items WHERE service_id IS NULL) THEN "
        "RAISE EXCEPTION '0011 cleaning downgrade: items without service_id need a service mapping before downgrade'; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM clean.order_people) THEN "
        "RAISE EXCEPTION '0011 cleaning downgrade: order people need assignment/shift mapping before downgrade'; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM clean.plans p WHERE NOT EXISTS "
        "(SELECT 1 FROM clean.slots s WHERE s.site_id=p.site_id AND s.plan_id=p.id)) THEN "
        "RAISE EXCEPTION '0011 cleaning downgrade: plans need slot rows before downgrade'; END IF; "
        "IF EXISTS (SELECT 1 FROM clean.orders WHERE slot_id IS NULL AND start_at<>due_at "
        "OR required_evidence<>0 OR pending_receiver_id IS NOT NULL) THEN "
        "RAISE EXCEPTION '0011 cleaning downgrade: order start/evidence/handover values need a legacy mapping'; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM clean.items WHERE rework_open OR evidence_count<>0) THEN "
        "RAISE EXCEPTION '0011 cleaning downgrade: item rework/evidence values need a legacy mapping'; "
        "END IF; END $$",
        "DROP TABLE IF EXISTS clean.order_people",
        "DROP INDEX IF EXISTS clean.uq_clean_orders_site_seq",
        "DROP INDEX IF EXISTS clean.uq_clean_orders_unplanned_slot",
        "DROP INDEX IF EXISTS clean.uq_clean_orders_plan_slot",
        "DROP INDEX IF EXISTS clean.uq_clean_orders_site_occurrence",
        "DROP INDEX IF EXISTS clean.ix_clean_orders_inspection",
        "DROP INDEX IF EXISTS clean.ix_clean_orders_inspected_by",
        "DROP INDEX IF EXISTS clean.ix_clean_orders_pending_receiver",
        "DROP INDEX IF EXISTS clean.ix_clean_orders_site_plan",
        "ALTER TABLE clean.orders DROP CONSTRAINT IF EXISTS fk_clean_orders_inspection",
        "ALTER TABLE clean.orders DROP CONSTRAINT IF EXISTS fk_clean_orders_inspected_by",
        "ALTER TABLE clean.orders DROP CONSTRAINT IF EXISTS fk_clean_orders_pending_receiver",
        "ALTER TABLE clean.orders DROP CONSTRAINT IF EXISTS fk_clean_orders_plan",
        "ALTER TABLE clean.orders DROP CONSTRAINT IF EXISTS ck_clean_orders_domain_values",
        "ALTER TABLE clean.orders DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE clean.orders DROP COLUMN IF EXISTS inspected_by",
        "ALTER TABLE clean.orders DROP COLUMN IF EXISTS inspection_id",
        "ALTER TABLE clean.orders DROP COLUMN IF EXISTS required_evidence",
        "ALTER TABLE clean.orders DROP COLUMN IF EXISTS pending_receiver_id",
        "ALTER TABLE clean.orders DROP COLUMN IF EXISTS plan_id",
        "ALTER TABLE clean.orders DROP COLUMN IF EXISTS start_at",
        "DROP INDEX IF EXISTS clean.uq_clean_items_site_seq",
        "ALTER TABLE clean.items DROP CONSTRAINT IF EXISTS ck_clean_items_domain_values",
        "ALTER TABLE clean.items DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE clean.items DROP COLUMN IF EXISTS evidence_count",
        "ALTER TABLE clean.items DROP COLUMN IF EXISTS rework_open",
        "ALTER TABLE clean.items ALTER COLUMN service_id SET NOT NULL",
        "ALTER TABLE clean.items ALTER COLUMN qty DROP DEFAULT",
        "ALTER TABLE clean.items ALTER COLUMN unit DROP DEFAULT",
        "DROP INDEX IF EXISTS clean.uq_clean_plans_site_seq",
        "DROP INDEX IF EXISTS clean.ix_clean_plans_approver",
        "DROP INDEX IF EXISTS clean.ix_clean_plans_site_zone",
        "ALTER TABLE clean.plans DROP CONSTRAINT IF EXISTS fk_clean_plans_approver",
        "ALTER TABLE clean.plans DROP CONSTRAINT IF EXISTS fk_clean_plans_zone",
        "ALTER TABLE clean.plans DROP CONSTRAINT IF EXISTS ck_clean_plans_values",
        "ALTER TABLE clean.plans DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE clean.plans DROP COLUMN IF EXISTS approver_id",
        "ALTER TABLE clean.plans DROP COLUMN IF EXISTS last_day",
        "ALTER TABLE clean.plans DROP COLUMN IF EXISTS first_day",
        "ALTER TABLE clean.plans DROP COLUMN IF EXISTS zone_id",
        "ALTER TABLE org.zone_versions DROP CONSTRAINT IF EXISTS uq_clean_zone_versions_site_seq",
        "ALTER TABLE org.zone_versions DROP COLUMN IF EXISTS insert_seq",
    ):
        op.execute(statement)

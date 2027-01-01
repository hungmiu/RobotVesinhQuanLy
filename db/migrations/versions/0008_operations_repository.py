"""Persist the operations repository domain on ops, iot, and report schemas."""

from pathlib import Path
import re

from alembic import op

revision = "0008"
down_revision = "0007"

SQL = Path(__file__).resolve().parents[2] / "schema" / "0008_operations_repository.sql"


def statements() -> list[str]:
    """Split SQL at top-level semicolons without breaking quoted DO blocks."""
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
        "DROP INDEX IF EXISTS report.uq_report_facts_operations_snapshot",
        "ALTER TABLE report.exports DROP CONSTRAINT IF EXISTS ck_report_exports_snapshot_state",
        "ALTER TABLE report.exports DROP CONSTRAINT IF EXISTS ck_report_exports_site_scope",
        "ALTER TABLE report.exports DROP CONSTRAINT IF EXISTS fk_report_exports_job_site",
        "ALTER TABLE report.exports DROP CONSTRAINT IF EXISTS fk_report_exports_site_id",
        "ALTER TABLE report.exports DROP CONSTRAINT IF EXISTS uq_report_exports_site_id_id",
        "ALTER TABLE report.exports DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE report.exports DROP COLUMN IF EXISTS content",
        "ALTER TABLE report.exports DROP COLUMN IF EXISTS site_id",
        "ALTER TABLE report.facts DROP CONSTRAINT IF EXISTS fk_report_facts_job_site",
        "ALTER TABLE report.job_sites DROP CONSTRAINT IF EXISTS fk_report_job_sites_job_site",
        "ALTER TABLE report.jobs DROP CONSTRAINT IF EXISTS ck_report_jobs_snapshot_state",
        "ALTER TABLE report.jobs DROP CONSTRAINT IF EXISTS ck_report_jobs_site_scope",
        "ALTER TABLE report.jobs DROP CONSTRAINT IF EXISTS fk_report_jobs_site_id",
        "ALTER TABLE report.jobs DROP CONSTRAINT IF EXISTS uq_report_jobs_site_id_id",
        "ALTER TABLE report.jobs DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE report.jobs DROP COLUMN IF EXISTS site_id",
        "ALTER TABLE ops.incidents DROP CONSTRAINT IF EXISTS ck_ops_incident_confirmation",
        "ALTER TABLE ops.incidents DROP CONSTRAINT IF EXISTS ck_ops_incident_state",
        "ALTER TABLE ops.incidents DROP CONSTRAINT IF EXISTS fk_ops_incidents_confirmed_by",
        "DROP INDEX IF EXISTS ops.uq_ops_open_incident_alert",
        "ALTER TABLE ops.incidents DROP COLUMN IF EXISTS confirmed_at",
        "ALTER TABLE ops.incidents DROP COLUMN IF EXISTS confirmed_by_id",
        "ALTER TABLE ops.incidents DROP COLUMN IF EXISTS requires_confirmation",
        "DROP INDEX IF EXISTS ops.uq_ops_receipts_alert_recipient",
        "ALTER TABLE ops.receipts DROP CONSTRAINT IF EXISTS fk_ops_receipts_alert",
        "ALTER TABLE ops.receipts DROP COLUMN IF EXISTS alert_id",
        "DROP INDEX IF EXISTS ops.uq_ops_notification_alert",
        "DROP INDEX IF EXISTS ops.uq_ops_open_alert_fingerprint",
        "ALTER TABLE ops.alerts DROP CONSTRAINT IF EXISTS ck_ops_alert_state",
        "DROP TABLE IF EXISTS ops.rule_recipients",
        "ALTER TABLE iot.fresh_checks DROP CONSTRAINT IF EXISTS ck_ops_fresh_checks_suppression",
        "ALTER TABLE iot.fresh_checks DROP CONSTRAINT IF EXISTS ck_ops_fresh_checks_result",
        "ALTER TABLE iot.fresh_checks DROP CONSTRAINT IF EXISTS uq_fresh_checks_site_source_expected",
        "ALTER TABLE iot.fresh_checks DROP COLUMN IF EXISTS suppression_reason",
        "ALTER TABLE iot.fresh_checks DROP COLUMN IF EXISTS alert_suppressed",
        "ALTER TABLE iot.sources DROP CONSTRAINT IF EXISTS ck_ops_sources_freshness_times",
        "ALTER TABLE iot.sources DROP CONSTRAINT IF EXISTS ck_ops_sources_period",
        "ALTER TABLE iot.sources DROP CONSTRAINT IF EXISTS fk_sources_alert_rule_id",
        "ALTER TABLE iot.sources DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE iot.sources DROP COLUMN IF EXISTS last_finalized_at",
        "ALTER TABLE iot.sources DROP COLUMN IF EXISTS last_received_at",
        "ALTER TABLE iot.sources DROP COLUMN IF EXISTS last_measured_at",
        "ALTER TABLE iot.sources DROP COLUMN IF EXISTS alert_rule_id",
        "ALTER TABLE iot.sources DROP COLUMN IF EXISTS name",
        "ALTER TABLE iot.fresh_checks DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE ops.rules DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE ops.alerts DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE ops.signals DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE ops.incidents DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE ops.actions DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE ops.notifications DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE ops.receipts DROP COLUMN IF EXISTS insert_seq",
    ):
        op.execute(statement)

"""Persist contract domain fields and site-scoped links."""

from pathlib import Path
import re

from alembic import op

revision = "0010"
down_revision = "0009"

SQL = Path(__file__).resolve().parents[2] / "schema" / "0010_contracts_repository.sql"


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
        "DROP TABLE IF EXISTS contract.term_sites",
        "DROP INDEX IF EXISTS contract.ix_contract_confirmations_mandate",
        "DROP INDEX IF EXISTS contract.ix_contract_confirmations_signer",
        "DROP INDEX IF EXISTS contract.ix_contract_lines_site_seq",
        "DROP INDEX IF EXISTS contract.ix_contract_settlements_site_seq",
        "DROP INDEX IF EXISTS contract.ix_contract_settlements_submitter",
        "DROP INDEX IF EXISTS contract.ix_contract_settlements_reopener",
        "DROP INDEX IF EXISTS contract.ix_contract_settlements_editor",
        "DROP INDEX IF EXISTS contract.ix_contract_settlements_maker",
        "DROP INDEX IF EXISTS contract.ix_contract_occurrences_site_seq",
        "DROP INDEX IF EXISTS contract.ix_contract_obligations_site_seq",
        "DROP INDEX IF EXISTS contract.ix_contract_obligations_approver",
        "DROP INDEX IF EXISTS contract.ix_contract_obligations_maker",
        "DROP INDEX IF EXISTS contract.ix_contract_terms_contract_seq",
        "DROP INDEX IF EXISTS contract.ix_contract_terms_maker",
        "DROP INDEX IF EXISTS contract.ix_contract_terms_approver",
        "DROP INDEX IF EXISTS contract.ix_contract_contracts_org_customer",
        "DROP INDEX IF EXISTS contract.ix_contract_sites_org_contract",
        "DROP INDEX IF EXISTS contract.ix_contract_sites_contract_site_seq",
        "ALTER TABLE contract.confirmations DROP CONSTRAINT IF EXISTS ck_contract_confirmations_values",
        "ALTER TABLE contract.confirmations DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE contract.confirmations DROP COLUMN IF EXISTS reason",
        "ALTER TABLE contract.confirmations DROP COLUMN IF EXISTS revision",
        "ALTER TABLE contract.settlement_lines DROP CONSTRAINT IF EXISTS ck_contract_settlement_lines_values",
        "ALTER TABLE contract.settlement_lines DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE contract.settlements DROP CONSTRAINT IF EXISTS ck_contract_settlements_values",
        "ALTER TABLE contract.settlements DROP CONSTRAINT IF EXISTS fk_contract_settlements_editor",
        "ALTER TABLE contract.settlements DROP CONSTRAINT IF EXISTS fk_contract_settlements_reopener",
        "ALTER TABLE contract.settlements DROP CONSTRAINT IF EXISTS fk_contract_settlements_submitter",
        "ALTER TABLE contract.settlements DROP CONSTRAINT IF EXISTS fk_contract_settlements_maker",
        "ALTER TABLE contract.settlements DROP CONSTRAINT IF EXISTS fk_contract_settlements_contract_site",
        "ALTER TABLE contract.settlements DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE contract.settlements DROP COLUMN IF EXISTS last_edited_by_id",
        "ALTER TABLE contract.settlements DROP COLUMN IF EXISTS reopen_reason",
        "ALTER TABLE contract.settlements DROP COLUMN IF EXISTS reopened_by_id",
        "ALTER TABLE contract.settlements DROP COLUMN IF EXISTS submitted_by_id",
        "ALTER TABLE contract.settlements DROP COLUMN IF EXISTS maker_id",
        "ALTER TABLE contract.occurrences DROP CONSTRAINT IF EXISTS ck_contract_occurrences_values",
        "ALTER TABLE contract.occurrences DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE contract.obligations DROP CONSTRAINT IF EXISTS ck_contract_obligations_values",
        "ALTER TABLE contract.obligations DROP CONSTRAINT IF EXISTS fk_contract_obligations_term_site",
        "ALTER TABLE contract.obligations DROP CONSTRAINT IF EXISTS fk_contract_obligations_approver",
        "ALTER TABLE contract.obligations DROP CONSTRAINT IF EXISTS fk_contract_obligations_maker",
        "ALTER TABLE contract.obligations DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE contract.obligations DROP COLUMN IF EXISTS state",
        "ALTER TABLE contract.obligations DROP COLUMN IF EXISTS approved_by_id",
        "ALTER TABLE contract.obligations DROP COLUMN IF EXISTS maker_id",
        "ALTER TABLE contract.terms DROP CONSTRAINT IF EXISTS ck_contract_terms_values",
        "ALTER TABLE contract.terms DROP CONSTRAINT IF EXISTS fk_contract_terms_approver",
        "ALTER TABLE contract.terms DROP CONSTRAINT IF EXISTS fk_contract_terms_maker",
        "ALTER TABLE contract.terms DROP CONSTRAINT IF EXISTS uq_contract_terms_contract_id_id",
        "ALTER TABLE contract.terms DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE contract.terms DROP COLUMN IF EXISTS approved_by_id",
        "ALTER TABLE contract.terms DROP COLUMN IF EXISTS maker_id",
        "ALTER TABLE contract.contract_sites DROP CONSTRAINT IF EXISTS fk_contract_sites_site_org",
        "ALTER TABLE contract.contract_sites DROP CONSTRAINT IF EXISTS fk_contract_sites_customer_contract",
        "ALTER TABLE contract.contract_sites DROP CONSTRAINT IF EXISTS fk_contract_sites_org_id",
        "ALTER TABLE contract.contract_sites DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE contract.contract_sites DROP COLUMN IF EXISTS org_id",
        "ALTER TABLE contract.contracts DROP CONSTRAINT IF EXISTS ck_contract_contracts_state",
        "ALTER TABLE contract.contracts DROP CONSTRAINT IF EXISTS fk_contract_contracts_org_id",
        "ALTER TABLE contract.contracts DROP CONSTRAINT IF EXISTS fk_contract_contracts_org_customer",
        "ALTER TABLE contract.contracts DROP CONSTRAINT IF EXISTS uq_contract_contracts_org_id_id",
        "ALTER TABLE contract.contracts DROP CONSTRAINT IF EXISTS uq_contract_contracts_customer_id_id",
        "ALTER TABLE contract.contracts DROP CONSTRAINT IF EXISTS fk_contract_contracts_customer_scope",
        "ALTER TABLE contract.contracts DROP COLUMN IF EXISTS org_id",
        "ALTER TABLE contract.contracts DROP COLUMN IF EXISTS insert_seq",
        "ALTER TABLE contract.customers DROP CONSTRAINT IF EXISTS ck_contract_customers_values",
        "ALTER TABLE contract.customers DROP CONSTRAINT IF EXISTS uq_contract_customers_org_id_id",
        "ALTER TABLE contract.customers DROP COLUMN IF EXISTS insert_seq",
    ):
        op.execute(statement)

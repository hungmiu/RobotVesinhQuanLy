import importlib.util
from pathlib import Path


def test_inventory_migration_splitter_keeps_dollar_quoted_blocks_intact():
    migration_path = Path(__file__).resolve().parents[3] / "db" / "migrations" / "versions" / "0006_inventory_repository.py"
    spec = importlib.util.spec_from_file_location("inventory_0006", migration_path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    blocks = [statement for statement in migration.statements() if statement.lstrip().startswith("DO $$")]
    assert len(blocks) == 2
    assert all("RAISE EXCEPTION" in block and block.rstrip().endswith("END $$") for block in blocks)

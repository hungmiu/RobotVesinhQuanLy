import importlib.util
from pathlib import Path


def test_cleaning_migration_splitter_keeps_precheck_blocks_intact():
    migration_path = (Path(__file__).resolve().parents[3] / "db" / "migrations" / "versions"
                      / "0011_cleaning_repository.py")
    spec = importlib.util.spec_from_file_location("cleaning_0011", migration_path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    blocks = [statement for statement in migration.statements() if statement.lstrip().startswith("DO $$")]
    assert len(blocks) == 1
    assert "RAISE EXCEPTION" in blocks[0]
    assert blocks[0].rstrip().endswith("END $$")
    assert all("CREATE TABLE clean.order_people" not in statement for statement in blocks)

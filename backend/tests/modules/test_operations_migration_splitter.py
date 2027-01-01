import importlib.util
from pathlib import Path


def test_operations_migration_splitter_keeps_precheck_do_block_intact():
    root = Path(__file__).resolve().parents[3]
    path = root / "db" / "migrations" / "versions" / "0008_operations_repository.py"
    spec = importlib.util.spec_from_file_location("migration_0008_operations", path)
    migration = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(migration)

    sql = migration.statements()

    assert sql[0].startswith("DO $$")
    assert "reconcile them before upgrading" in sql[0]
    assert sql[1].startswith("ALTER TABLE iot.sources ADD COLUMN name text")
    assert all(statement.strip() for statement in sql)

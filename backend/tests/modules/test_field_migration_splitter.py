import importlib.util
from pathlib import Path


def test_field_migration_splitter_keeps_precheck_do_block_intact():
    root = Path(__file__).resolve().parents[3]
    path = root / "db" / "migrations" / "versions" / "0009_field_repository.py"
    spec = importlib.util.spec_from_file_location("migration_0009_field", path)
    migration = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(migration)

    sql = migration.statements()

    assert sql[0].startswith("DO $$")
    assert "without verified actor/device attribution" in sql[0]
    assert "invalid file/zone metadata" in sql[0]
    assert any("INSERT INTO mobile.assignment_activity" in statement for statement in sql)
    assert all(statement.strip() for statement in sql)

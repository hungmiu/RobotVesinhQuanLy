from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path


def migration_module():
    migration_path = Path(__file__).resolve().parents[3] / "db" / "migrations" / "versions" / "0010_contracts_repository.py"
    spec = spec_from_file_location("contracts_repository_migration", migration_path)
    module = module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_contract_migration_splitter_keeps_dollar_blocks_and_strings_whole():
    statements = migration_module().statements()
    assert len(statements) > 30
    assert statements[0].startswith("DO $$")
    assert statements[0].endswith("END $$")
    assert all(statement.strip().endswith("$$") for statement in statements if statement.startswith("DO $$"))
    assert any("legacy settlements have no reliable maker_id" in statement for statement in statements)

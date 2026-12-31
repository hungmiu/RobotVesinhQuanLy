import re
from pathlib import Path

import pglast

SQL = (Path(__file__).resolve().parents[2] / "db" / "schema" / "0001_initial.sql").read_text(encoding="utf-8")


def test_sql_parses():
    assert len(pglast.parse_sql(SQL)) > 500


def test_has_11_schemas_and_96_tables():
    schemas = set(re.findall(r"CREATE SCHEMA IF NOT EXISTS (\w+);", SQL))
    tables = re.findall(r"^CREATE TABLE (\w+)\.(\w+) \(", SQL, re.M)
    assert len(schemas) == 11
    assert len(tables) == 96
    assert {s for s, _ in tables} <= schemas


def test_every_table_has_common_columns():
    for block in re.split(r"^CREATE TABLE ", SQL, flags=re.M)[1:]:
        if " PARTITION OF " in block.splitlines()[0]:
            continue
        head = block.split(";")[0]
        for col in ('"id" uuid', '"created_at" timestamptz', '"ver" bigint'):
            assert col in head, block[:40]


def test_checks_sql_parses_and_targets_existing_tables():
    checks = (Path(__file__).resolve().parents[2] / "db" / "schema" / "0002_checks.sql").read_text(encoding="utf-8")
    assert len(pglast.parse_sql(checks)) == 6
    for table in re.findall(r"ALTER TABLE (\w+\.\w+) ADD", checks):
        assert f"CREATE TABLE {table} (" in SQL, table
    assert "ck_approvals_maker_ne_reviewer" in checks  # tự duyệt bị chặn ở DB


def test_machine_type_column_targets_existing_table():
    sql = (Path(__file__).resolve().parents[2] / "db" / "schema" / "0003_machine_type.sql").read_text(encoding="utf-8")
    assert len(pglast.parse_sql(sql)) == 1
    assert "CREATE TABLE fleet.models (" in SQL
    assert '"machine_type"' not in SQL  # chưa có trong 0001: được thêm bởi 0003

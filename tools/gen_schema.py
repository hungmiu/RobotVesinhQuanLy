"""Sinh DDL PostgreSQL từ từ điển dữ liệu trong spec thiết kế.

Dùng: python -I tools/gen_schema.py <spec.txt> db/schema/0001_initial.sql
Spec không nằm trong git; file .sql sinh ra thì có. Ký hiệu: xem mục "Cách đọc từ điển 96 bảng".
Các ràng buộc liên bảng/loại trừ giao thời gian (EXCLUDE) chưa sinh ở đây: xem docs/DB_TODO.md.
"""
import re
import sys

TYPES = {"u": "uuid", "i": "integer", "l": "bigint", "b": "boolean", "n": "numeric(18,4)",
         "j": "jsonb", "t": "timestamptz", "d": "date", "r": "tstzrange", "dr": "daterange"}
SCHEMA_HDR = re.compile(r"^02    /    POSTGRESQL    /    (\w+)    /")
TABLE_NAME = re.compile(r"^[a-z][a-z_]*$")


def parse(path):
    lines = open(path, encoding="utf-8").read().split("\n")
    tables, schema, i = [], None, 0
    while i < len(lines):
        m = SCHEMA_HDR.match(lines[i])
        if m:
            schema = m.group(1).lower()
        elif lines[i].strip(" |") == "Khóa và quy tắc" and schema:
            i += 1
            while i + 2 < len(lines) and all(l.startswith(" | ") for l in lines[i:i + 3]) \
                    and TABLE_NAME.match(lines[i][3:].strip()):
                tables.append((schema, lines[i][3:].strip(), lines[i + 1][3:].strip(), lines[i + 2][3:].strip()))
                i += 3
            continue
        i += 1
    return tables


def build(tables):
    names = {}
    for sch, name, _, _ in tables:
        if name in names:
            raise SystemExit(f"Tên bảng trùng giữa schema: {name}")
        names[name] = sch
    has_s = {n: bool(re.match(r"^S(\s|$)", c)) for _, n, c, _ in tables}
    q = lambda s: f'"{s}"'
    out = ["-- Sinh tự động bởi tools/gen_schema.py từ từ điển 96 bảng. KHÔNG sửa tay.",
           "CREATE EXTENSION IF NOT EXISTS btree_gist;"]
    for sch in sorted(set(names.values())):
        out.append(f"CREATE SCHEMA IF NOT EXISTS {sch};")
    fks, idx = [], []
    for sch, name, cols, rules in tables:
        full = f"{sch}.{name}"
        defs = ['"id" uuid NOT NULL DEFAULT gen_random_uuid()',
                '"created_at" timestamptz NOT NULL DEFAULT now()',
                '"ver" bigint NOT NULL DEFAULT 1']
        colnames = {}
        for tok in re.split(r"\s{2,}", cols):
            if tok == "S":
                defs.append('"site_id" uuid NOT NULL')
                fks.append((full, "site_id", "org.sites", "site_id", False))
                colnames["site"] = "site_id"
                continue
            null = tok.endswith("?")
            tok = tok.rstrip("?")
            ref = re.match(r"^(\w+)@(\w+)$", tok)
            typ = re.match(r"^(\w+):(\w+)$", tok)
            if ref:
                col, tgt = ref.group(1) + "_id", ref.group(2)
                if tgt not in names:
                    raise SystemExit(f"{full}.{col}: bảng đích không có: {tgt}")
                defs.append(f'{q(col)} uuid{"" if null else " NOT NULL"}')
                comp = has_s[name] and has_s[tgt]
                fks.append((full, col, f"{names[tgt]}.{tgt}", col, comp))
                colnames[ref.group(1)] = col
                idx.append((full, ["site_id", col] if comp else [col]))
            else:
                col, t = (typ.group(1), TYPES[typ.group(2)]) if typ else (tok, "text")
                defs.append(f'{q(col)} {t}{"" if null else " NOT NULL"}')
                colnames[col] = col
        cons = [f'PRIMARY KEY ("id")']
        if has_s[name] and name != "telemetry":
            cons.append('UNIQUE ("site_id","id")')
        for u in re.findall(r"U\(([^)]*)\)", rules):
            cs = [colnames.get(c.strip(), c.strip()) for c in u.split(",")]
            cons.append("UNIQUE (" + ",".join(q(c) for c in cs) + ")")
        if name == "telemetry":  # phân vùng theo tháng, PK(id, measured_at)
            cons = ['PRIMARY KEY ("id","measured_at")']
            tail = ' PARTITION BY RANGE ("measured_at")'
        else:
            tail = ""
        out.append(f"CREATE TABLE {full} (\n  " + ",\n  ".join(defs + cons) + f"\n){tail};")
        if name == "telemetry":
            out.append(f"CREATE TABLE {full}_default PARTITION OF {full} DEFAULT;")
    for full, col, tgt, _, comp in fks:
        n = f"fk_{full.split('.')[1]}_{col}"[:60]
        if comp:
            out.append(f'ALTER TABLE {full} ADD CONSTRAINT {n} FOREIGN KEY ("site_id",{q(col)}) '
                       f'REFERENCES {tgt}("site_id","id") ON DELETE RESTRICT;')
        else:
            tcol = "id"
            out.append(f'ALTER TABLE {full} ADD CONSTRAINT {n} FOREIGN KEY ({q(col)}) '
                       f'REFERENCES {tgt}({q(tcol)}) ON DELETE RESTRICT;')
    seen = set()
    for full, cs in idx:
        key = (full, tuple(cs))
        if key in seen:
            continue
        seen.add(key)
        out.append(f'CREATE INDEX ON {full} ({",".join(q(c) for c in cs)});')
    return "\n".join(out) + "\n", len(tables)


if __name__ == "__main__":
    sql, n = build(parse(sys.argv[1]))
    open(sys.argv[2], "w", encoding="utf-8", newline="\n").write(sql)
    print(f"{n} tables")

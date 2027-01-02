# T6 sources — fix round 1

Branch: `codex/T6-sources`  
Commits: `53d43d2`, `8a48549`  
Push: none

## Changes

- Robot reads and fault totals now require an active placement at the requested site. Moved robots are rejected by the old site's availability lookup; retired robots do not count as faulty, including when maintenance remains open.
- The inventory adapter computes `today` in the site's configured timezone and passes it to `InventoryService.list_low_stock_alerts`; bootstrap wires the existing site timezone lookup.
- Tests cover moved robots, same-site open maintenance, retired robots, local-date boundaries, excluded cancelled/pending-verification orders, shift filters, dashboard 503s for floor/shift, and non-zero PostgreSQL-backed dashboard counts.
- `DB_MAPPING.md` documents the dashboard definitions and that expired position reads delete their stored row.
- `docs/TASKS.md` was left unchanged. No `FOLLOWUPS.md` entry was needed because the inventory owner API accepts `today`.

## Verification

- `python -m pytest tests/modules/test_operations_sources.py -q -k "not bootstrap"` — 10 passed.
- `python -m pytest tests/modules/test_operations_sources.py -q -k bootstrap -p no:cacheprovider --basetemp=.pytest-t6-fix1-pg2` — 2 passed. The seeded PostgreSQL dashboard returned tickets `{due: 1, unassigned: 1, overdue: 1, closed: 0}`, `low_stock: 1`, and `faulty_robots: 1`.
- `python -m pytest -q -p no:cacheprovider --basetemp=.pytest-t6-full` — 1026 passed, 7 skipped in 12m 18s.

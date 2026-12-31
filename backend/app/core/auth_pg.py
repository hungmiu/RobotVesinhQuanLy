"""Bản PostgreSQL của AuthRepository (iam.sessions, iam.grants, grant_scopes, grant_permissions).

Phiên không gắn cơ sở trong từ điển; cơ sở hợp lệ của phiên = các cơ sở người dùng đang có grant hiệu lực
(state='active', valid chứa thời điểm hiện tại). Thu hồi/hết hạn grant vì vậy có hiệu lực ngay trên phiên đang mở.
"""
from collections import defaultdict
from datetime import datetime, timezone
from collections.abc import Callable
from contextlib import AbstractContextManager
from uuid import UUID

from psycopg import Connection

from app.core.auth import SessionRecord
from app.modules.admin.domain import Grant, Role, Session

MIN_TIME = datetime.min.replace(tzinfo=timezone.utc)  # valid không có cận dưới
SCOPE_COLUMNS = {"floor": "floor_id", "zone": "zone_id", "robot": "robot_id", "warehouse": "warehouse_id",
                 "contract": "contract_id"}


class PgAuthRepository:
    def __init__(self, connect: Callable[[], AbstractContextManager[Connection]]):
        self._connect = connect

    def get_session(self, token_hash: str) -> SessionRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "select s.user_id, s.expires_at, s.revoked_at from iam.sessions s "
                "join iam.users u on u.id = s.user_id "
                "where s.token_hash = %s and u.state = 'active'", (token_hash,)
            ).fetchone()
            if row is None:
                return None
            user_id, expires_at, revoked_at = row
            sites = conn.execute(
                "select distinct site_id from iam.grants where user_id = %s and state = 'active' and valid @> now()",
                (user_id,),
            ).fetchall()
        return SessionRecord(Session(user_id, expires_at, revoked_at, {r[0] for r in sites}))

    def org_for_site(self, site_id: UUID) -> UUID | None:
        with self._connect() as conn:
            row = conn.execute(
                "select g.org_id from org.sites s join org.site_groups g on g.id = s.group_id where s.id = %s",
                (site_id,),
            ).fetchone()
        return row[0] if row else None

    def grants_for(self, user_id: UUID) -> list[Grant]:
        with self._connect() as conn:
            rows = conn.execute(
                "select g.id, g.site_id, r.code, lower(g.valid), upper(g.valid), g.state, g.policy_ver "
                "from iam.grants g join iam.roles r on r.id = g.role_id where g.user_id = %s", (user_id,)
            ).fetchall()
            ids = [r[0] for r in rows]
            scopes: dict[UUID, set] = defaultdict(set)
            allow: dict[UUID, set] = defaultdict(set)
            deny: dict[UUID, set] = defaultdict(set)
            if ids:
                for gid, kind, *targets in conn.execute(
                    "select grant_id, scope_kind, floor_id, zone_id, robot_id, warehouse_id, contract_id "
                    "from iam.grant_scopes where grant_id = any(%s)", (ids,)
                ):
                    if kind == "site":
                        scopes[gid].add(("site", None))
                    elif kind in SCOPE_COLUMNS:
                        target = targets[list(SCOPE_COLUMNS).index(kind)]
                        if target is not None:
                            scopes[gid].add((kind, target))
                for gid, code, effect in conn.execute(
                    "select gp.grant_id, p.code, gp.effect from iam.grant_permissions gp "
                    "join iam.permissions p on p.id = gp.permission_id where gp.grant_id = any(%s)", (ids,)
                ):
                    (allow if effect == "allow" else deny)[gid].add(code)
        grants = []
        for gid, site_id, role_code, valid_from, valid_to, state, policy_ver in rows:
            try:
                role = Role(role_code)
            except ValueError:
                continue  # vai trò lạ: không cấp quyền gì
            grants.append(Grant(user_id, site_id, role, valid_from or MIN_TIME, valid_to, state, policy_ver,
                                frozenset(scopes[gid]), frozenset(allow[gid]), frozenset(deny[gid])))
        return grants

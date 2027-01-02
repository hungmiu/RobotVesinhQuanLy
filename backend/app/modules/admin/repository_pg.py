"""Bản PostgreSQL của AdminRepository (iam.grants, grant_scopes, grant_permissions, approvals).

`connect` phải là PgConnectionFactory (có transaction()). Mọi ghi chạy trong một giao dịch và giữ khóa tư vấn theo
(cơ sở, người hưởng) nên kiểm tra loại trừ quyền + đổi trạng thái không chạy đua giữa hai yêu cầu đồng thời.
Quyền CONDITIONAL cấp rõ lưu ở grant_permissions(effect='allow'); quyền bị từ chối ở effect='deny'.
"""
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from uuid import UUID

from psycopg import Connection

from app.core.pg import (DatabaseConflictError, DatabaseConstraintError, DatabaseReferenceError,
                         DatabaseUnavailableError)

from .domain import (AdminConflictError, AdminInvalidError, AdminNotFoundError, AdminUnavailableError, GrantRecord,
                     Role)
from .repository import Mutate, Validate

MIN_TIME = datetime.min.replace(tzinfo=timezone.utc)
SCOPE_COLUMNS = {"floor": "floor_id", "zone": "zone_id", "robot": "robot_id", "warehouse": "warehouse_id",
                 "contract": "contract_id"}
_SELECT = ("select g.id, g.site_id, g.user_id, r.code, lower(g.valid), upper(g.valid), g.state, g.policy_ver, "
           "a.maker_id, a.decision, a.reviewer_id, a.reason, a.revision "
           "from iam.grants g join iam.roles r on r.id = g.role_id join iam.approvals a on a.id = g.approval_id ")


class PgAdminRepository:
    def __init__(self, connect):
        self._connect = connect

    @contextmanager
    def _tx(self):
        try:
            with self._connect.transaction() as conn:
                yield conn
        except DatabaseUnavailableError as exc:
            raise AdminUnavailableError(retryable=exc.retryable) from None
        except DatabaseConflictError:
            raise AdminConflictError("dữ liệu phân quyền xung đột với bản ghi khác") from None
        except (DatabaseReferenceError, DatabaseConstraintError):
            raise AdminInvalidError("tham chiếu hoặc dữ liệu phân quyền không hợp lệ") from None

    @staticmethod
    def _lock(conn: Connection, site_id: UUID, user_id: UUID) -> None:
        key = int.from_bytes(sha256(f"admin-grant:{site_id}:{user_id}".encode()).digest()[:8], "big", signed=True)
        conn.execute("select pg_advisory_xact_lock(%s)", (key,))

    @staticmethod
    def _audit(conn: Connection, site_id: UUID, actor_id: UUID, action: str, grant_id: UUID, result: str,
               reason: str | None, now: datetime) -> None:
        conn.execute("insert into sys.audit_log(site_id, actor_id, action, target_id, \"at\", result, reason, trace_id) "
                     "values (%s,%s,%s,%s,%s,%s,%s,gen_random_uuid())",
                     (site_id, actor_id, action, grant_id, now, result, reason))

    def user_state(self, user_id: UUID) -> str | None:
        try:
            with self._connect() as conn:
                row = conn.execute("select state from iam.users where id = %s", (user_id,)).fetchone()
        except DatabaseUnavailableError as exc:
            raise AdminUnavailableError(retryable=exc.retryable) from None
        return row[0] if row else None

    @staticmethod
    def _held(conn: Connection, site_id: UUID, user_id: UUID, now: datetime, exclude: UUID | None) -> frozenset[str]:
        rows = conn.execute(
            "select distinct p.code from iam.grants g join iam.grant_permissions gp on gp.grant_id = g.id "
            "join iam.permissions p on p.id = gp.permission_id "
            "where g.site_id = %s and g.user_id = %s and g.state in ('pending','approved','active') and gp.effect = 'allow' "
            "and (upper(g.valid) is null or upper(g.valid) > %s) and (%s::uuid is null or g.id <> %s::uuid)",
            (site_id, user_id, now, exclude, exclude)).fetchall()
        return frozenset(r[0] for r in rows)

    @staticmethod
    def _load(conn: Connection, where: str, params: tuple) -> list[GrantRecord]:
        rows = conn.execute(_SELECT + where + " order by g.created_at, g.id", params).fetchall()
        ids = [r[0] for r in rows]
        scopes: dict[UUID, set] = defaultdict(set)
        allow: dict[UUID, set] = defaultdict(set)
        deny: dict[UUID, set] = defaultdict(set)
        if ids:
            for gid, kind, *targets in conn.execute(
                    "select grant_id, scope_kind, floor_id, zone_id, robot_id, warehouse_id, contract_id "
                    "from iam.grant_scopes where grant_id = any(%s)", (ids,)):
                if kind == "site":
                    scopes[gid].add(("site", None))
                elif kind in SCOPE_COLUMNS:
                    target = targets[list(SCOPE_COLUMNS).index(kind)]
                    if target is not None:
                        scopes[gid].add((kind, target))
            for gid, code, effect in conn.execute(
                    "select gp.grant_id, p.code, gp.effect from iam.grant_permissions gp "
                    "join iam.permissions p on p.id = gp.permission_id where gp.grant_id = any(%s)", (ids,)):
                (allow if effect == "allow" else deny)[gid].add(code)
        out = []
        for gid, site, user, role, lo, hi, state, ver, maker, decision, reviewer, reason, revision in rows:
            try:
                role_enum = Role(role)
            except ValueError:
                continue
            out.append(GrantRecord(gid, site, user, role_enum, lo or MIN_TIME, hi, state, ver, frozenset(scopes[gid]),
                                   frozenset(allow[gid]), frozenset(deny[gid]), maker, decision, reviewer, reason,
                                   revision))
        return out

    def create_request(self, record: GrantRecord, now: datetime, validate: Validate) -> GrantRecord:
        with self._tx() as conn:
            self._lock(conn, record.site_id, record.user_id)
            validate(self._held(conn, record.site_id, record.user_id, now, None))
            role = conn.execute("select id from iam.roles where code = %s", (record.role.value,)).fetchone()
            if role is None:
                raise AdminInvalidError("vai trò chưa được khai báo trong hệ thống")
            approval_id = conn.execute(
                "insert into iam.approvals(site_id, kind, target_type, target_id, revision, maker_id, decision) "
                "values (%s,'grant','grant',%s,%s,%s,'pending') returning id",
                (record.site_id, record.id, record.approval_revision, record.maker_id)).fetchone()[0]
            conn.execute(
                "insert into iam.grants(id, site_id, user_id, role_id, valid, approval_id, state, policy_ver) "
                "values (%s,%s,%s,%s,tstzrange(%s::timestamptz,%s::timestamptz),%s,%s,%s)",
                (record.id, record.site_id, record.user_id, role[0], record.valid_from, record.valid_to, approval_id,
                 record.state, record.policy_ver))
            for kind, target in sorted(record.scopes, key=lambda s: (s[0], str(s[1]))):
                if kind == "site":
                    conn.execute("insert into iam.grant_scopes(site_id, grant_id, scope_kind) values (%s,%s,'site')",
                                 (record.site_id, record.id))
                else:
                    column = SCOPE_COLUMNS[kind]  # khóa từ bảng cố định, không lấy từ đầu vào
                    conn.execute(f"insert into iam.grant_scopes(site_id, grant_id, scope_kind, {column}) "
                                 "values (%s,%s,%s,%s)", (record.site_id, record.id, kind, target))
            for effect, codes in (("allow", record.explicit), ("deny", record.denied)):
                for code in sorted(codes):
                    conn.execute("insert into iam.permissions(code, description) values (%s,%s) "
                                 "on conflict (code) do nothing", (code, code))
                    conn.execute(
                        "insert into iam.grant_permissions(site_id, grant_id, permission_id, effect) "
                        "select %s, %s, id, %s from iam.permissions where code = %s",
                        (record.site_id, record.id, effect, code))
            self._audit(conn, record.site_id, record.maker_id, "grant.request", record.id, record.state, None, now)
        return record

    def mutate(self, site_id: UUID, grant_id: UUID, now: datetime, fn: Mutate, actor_id: UUID,
               action: str) -> GrantRecord:
        with self._tx() as conn:
            head = conn.execute("select user_id from iam.grants where id = %s and site_id = %s",
                                (grant_id, site_id)).fetchone()
            if head is None:
                raise AdminNotFoundError("không tìm thấy grant")
            self._lock(conn, site_id, head[0])
            conn.execute("select 1 from iam.grants where id = %s and site_id = %s for update", (grant_id, site_id))
            current = self._load(conn, "where g.id = %s and g.site_id = %s", (grant_id, site_id))
            if not current:
                raise AdminNotFoundError("không tìm thấy grant")
            updated = fn(current[0], self._held(conn, site_id, current[0].user_id, now, grant_id))
            conn.execute("update iam.grants set state = %s, policy_ver = %s, ver = ver + 1 "
                         "where id = %s and site_id = %s", (updated.state, updated.policy_ver, grant_id, site_id))
            conn.execute(
                "update iam.approvals set decision = %s, reviewer_id = %s, reason = %s, decided_at = %s, ver = ver + 1 "
                "where site_id = %s and kind = 'grant' and target_type = 'grant' and target_id = %s and revision = %s",
                (updated.decision, updated.reviewer_id, updated.reason,
                 None if updated.decision == "pending" else now, site_id, grant_id, updated.approval_revision))
            self._audit(conn, site_id, actor_id, action, grant_id, updated.state, updated.reason, now)
            return updated

    def get(self, site_id: UUID, grant_id: UUID) -> GrantRecord | None:
        try:
            with self._connect() as conn:
                found = self._load(conn, "where g.id = %s and g.site_id = %s", (grant_id, site_id))
        except DatabaseUnavailableError as exc:
            raise AdminUnavailableError(retryable=exc.retryable) from None
        return found[0] if found else None

    def list(self, site_id: UUID, user_id: UUID | None = None, state: str | None = None) -> list[GrantRecord]:
        try:
            with self._connect() as conn:
                return self._load(conn, "where g.site_id = %s and (%s::uuid is null or g.user_id = %s::uuid) "
                                        "and (%s::text is null or g.state = %s::text)",
                                  (site_id, user_id, user_id, state, state))
        except DatabaseUnavailableError as exc:
            raise AdminUnavailableError(retryable=exc.retryable) from None

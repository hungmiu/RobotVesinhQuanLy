"""PostgreSQL repository for the resources module."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from typing import Iterator
from uuid import UUID

import psycopg
from psycopg import Connection
from psycopg.errors import (
    CheckViolation,
    DataError,
    DeadlockDetected,
    ExclusionViolation,
    ForeignKeyViolation,
    IntegrityError,
    InvalidTextRepresentation,
    LockNotAvailable,
    NotNullViolation,
    OperationalError,
    RaiseException,
    SerializationFailure,
    UniqueViolation,
)
from psycopg.types.json import Jsonb
from psycopg.types.range import Range

from app.core.pg import (
    DatabaseConflictError,
    DatabaseConstraintError,
    DatabaseReferenceError,
    DatabaseUnavailableError,
)
from .domain import (
    Assignment,
    Binding,
    BindingState,
    Employee,
    Maintenance,
    Placement,
    Position,
    Rework,
    ReworkState,
    ResourcesRuleError,
    Robot,
    RobotCommand,
    RobotModel,
    Roster,
    Run,
    Shift,
    WearableDevice,
)
from .service import ResourcesConflictError, ResourcesUnavailableError


_MAX_NUMERIC_18_4 = Decimal("99999999999999.9999")


def _check_numeric_18_4(value: Decimal | int | None, label: str) -> Decimal | None:
    if value is None:
        return None
    try:
        number = Decimal(value)
        valid = number.is_finite() and abs(number) <= _MAX_NUMERIC_18_4
        valid = valid and number == number.quantize(Decimal("0.0001"))
    except Exception:
        valid = False
        number = Decimal(0)
    if not valid:
        raise ResourcesRuleError(f"{label} không biểu diễn được chính xác trong numeric(18,4)")
    return number


def _window(start_at: datetime, end_at: datetime) -> Range:
    return Range(start_at, end_at, "[)")


class PgResourcesRepository:
    """Maps UC 02 domain values to fleet, iot and clean tables.

    Every repository call opens a transaction/savepoint. When a caller uses
    ``transaction()``, all calls reuse that connection and a failed call rolls
    back to its savepoint so the caller can return a domain conflict safely.
    """

    def __init__(self, connect):
        self._connect = connect
        self._active: ContextVar[Connection | None] = ContextVar(f"resources_pg_{id(self)}", default=None)
        self._transaction_depth: ContextVar[int] = ContextVar(f"resources_pg_depth_{id(self)}", default=0)

    @contextmanager
    def _connection(self) -> Iterator[Connection]:
        active = self._active.get()
        if active is not None:
            try:
                with active.transaction():
                    yield active
            except (DatabaseConflictError, DatabaseReferenceError, DatabaseConstraintError,
                    DatabaseUnavailableError, UniqueViolation, ForeignKeyViolation, CheckViolation,
                    NotNullViolation, InvalidTextRepresentation, DataError, DeadlockDetected,
                    SerializationFailure, OperationalError, ExclusionViolation, IntegrityError,
                    LockNotAvailable, RaiseException) as error:
                self._raise_business_error(error)
            return
        try:
            with self._connect() as conn:
                with conn.transaction():
                    yield conn
        except (DatabaseConflictError, DatabaseReferenceError, DatabaseConstraintError,
                DatabaseUnavailableError, UniqueViolation, ForeignKeyViolation, CheckViolation,
                NotNullViolation, InvalidTextRepresentation, DataError, DeadlockDetected,
                SerializationFailure, OperationalError, ExclusionViolation, IntegrityError,
                LockNotAvailable, RaiseException) as error:
            self._raise_business_error(error)

    @contextmanager
    def transaction(self):
        token = self._transaction_depth.set(self._transaction_depth.get() + 1)
        try:
            with self._transaction_scope():
                yield
        finally:
            self._transaction_depth.reset(token)

    @contextmanager
    def _transaction_scope(self):
        factory_transaction = getattr(self._connect, "transaction", None)
        if callable(factory_transaction):
            try:
                with factory_transaction():
                    yield
            except (DatabaseConflictError, DatabaseReferenceError, DatabaseConstraintError,
                    DatabaseUnavailableError, UniqueViolation, ForeignKeyViolation, CheckViolation,
                    NotNullViolation, InvalidTextRepresentation, DataError, DeadlockDetected,
                    SerializationFailure, OperationalError, ExclusionViolation, IntegrityError,
                    LockNotAvailable, RaiseException) as error:
                self._raise_business_error(error)
            return
        active = self._active.get()
        if active is not None:
            with active.transaction():
                yield
            return
        try:
            with self._connect() as conn:
                token = self._active.set(conn)
                try:
                    with conn.transaction():
                        yield
                finally:
                    self._active.reset(token)
        except (DatabaseConflictError, DatabaseReferenceError, DatabaseConstraintError,
                DatabaseUnavailableError, UniqueViolation, ForeignKeyViolation, CheckViolation,
                NotNullViolation, InvalidTextRepresentation, DataError, DeadlockDetected,
                SerializationFailure, OperationalError, ExclusionViolation, IntegrityError,
                LockNotAvailable, RaiseException) as error:
            self._raise_business_error(error)

    @staticmethod
    def _raise_business_error(error: Exception) -> None:
        if isinstance(error, ResourcesUnavailableError):
            raise error
        if isinstance(error, LockNotAvailable):
            raise ResourcesUnavailableError(retryable=True) from None
        if isinstance(error, (DatabaseUnavailableError, DeadlockDetected, SerializationFailure, OperationalError)):
            retryable = isinstance(error, (DeadlockDetected, SerializationFailure)) or (
                isinstance(error, DatabaseUnavailableError) and error.retryable
            )
            raise ResourcesUnavailableError(retryable=retryable) from None
        if isinstance(error, (DatabaseConflictError, UniqueViolation, ExclusionViolation)):
            raise ResourcesConflictError("dữ liệu nguồn lực đã tồn tại hoặc xung đột với bản ghi khác") from None
        if isinstance(error, (DatabaseReferenceError, ForeignKeyViolation)):
            raise ResourcesRuleError("tham chiếu nguồn lực không tồn tại hoặc không thuộc phạm vi hợp lệ") from None
        if isinstance(error, (DatabaseConstraintError, CheckViolation, NotNullViolation,
                              InvalidTextRepresentation, DataError, IntegrityError, RaiseException)):
            raise ResourcesRuleError("dữ liệu nguồn lực không đáp ứng ràng buộc nghiệp vụ") from None
        raise error

    @staticmethod
    def _lock(conn: Connection, key: str) -> None:
        lock_id = int.from_bytes(sha256(key.encode("utf-8")).digest()[:8], "big", signed=True)
        conn.execute("select pg_advisory_xact_lock(%s)", (lock_id,))

    @staticmethod
    def _ordered(conn: Connection, table: str, sql: str, params: tuple = ()):
        return conn.execute(
            f"select q.* from ({sql}) as q left join fleet.resource_order as o "
            "on o.table_name = %s and o.row_id = q.id "
            "order by o.insert_seq nulls last, q.created_at, q.id",
            (*params, table),
        )

    @staticmethod
    def _order(conn: Connection, table: str, row_id: UUID) -> None:
        conn.execute(
            "insert into fleet.resource_order(table_name,row_id) values (%s,%s) on conflict do nothing",
            (table, row_id),
        )

    # Employees and robot catalog.
    def put_employee(self, value: Employee) -> None:
        with self._connection() as conn:
            row = conn.execute(
                "insert into fleet.employees(id,org_id,user_id,code,name,skills,state) "
                "values (%s,%s,%s,%s,%s,%s,%s) on conflict (id) do update set "
                "name=excluded.name, skills=excluded.skills, state=excluded.state "
                "where fleet.employees.org_id=excluded.org_id and fleet.employees.user_id is not distinct from excluded.user_id "
                "and fleet.employees.code=excluded.code returning id",
                (value.id, value.org_id, value.user_id, value.code, value.name, Jsonb(sorted(value.skills)), value.state),
            ).fetchone()
            if row is None:
                raise ResourcesRuleError("hồ sơ nhân viên không thuộc tổ chức hiện tại hoặc đổi khóa bất biến")
            self._order(conn, "employees", value.id)

    def get_employee(self, employee_id: UUID, org_id: UUID) -> Employee | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id,org_id,code,name,skills,state,user_id from fleet.employees where id=%s and org_id=%s",
                (employee_id, org_id),
            ).fetchone()
        return Employee(row[0], row[1], row[2], row[3], frozenset(row[4] or ()), row[5], row[6]) if row else None

    def get_site_org_id(self, site_id: UUID) -> UUID | None:
        with self._connection() as conn:
            row = conn.execute(
                "select g.org_id from org.sites s join org.site_groups g on g.id=s.group_id where s.id=%s",
                (site_id,),
            ).fetchone()
        return row[0] if row else None

    def list_employees(self, org_id: UUID) -> list[Employee]:
        with self._connection() as conn:
            rows = self._ordered(conn, "employees", "select q.id,q.org_id,q.code,q.name,q.skills,q.state,q.user_id,q.created_at "
                                     "from fleet.employees q where q.org_id=%s", (org_id,))
            return [Employee(r[0], r[1], r[2], r[3], frozenset(r[4] or ()), r[5], r[6]) for r in rows]

    def get_employee_by_code(self, org_id: UUID, code: str) -> Employee | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id,org_id,code,name,skills,state,user_id from fleet.employees where org_id=%s and code=%s",
                (org_id, code),
            ).fetchone()
        return Employee(row[0], row[1], row[2], row[3], frozenset(row[4] or ()), row[5], row[6]) if row else None

    def put_model(self, value: RobotModel) -> None:
        with self._connection() as conn:
            row = conn.execute(
                "insert into fleet.models(id,vendor_id,code,machine_type,capabilities) values (%s,%s,%s,%s,%s) "
                "on conflict (id) do update set machine_type=excluded.machine_type,capabilities=excluded.capabilities "
                "where fleet.models.vendor_id=excluded.vendor_id and fleet.models.code=excluded.code returning id",
                (value.id, value.vendor_id, value.code, value.machine_type, Jsonb(sorted(value.capabilities))),
            ).fetchone()
            if row is None:
                raise ResourcesRuleError("model robot không thể đổi hãng hoặc mã")
            self._order(conn, "models", value.id)

    def get_model(self, model_id: UUID) -> RobotModel | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id,vendor_id,code,machine_type,capabilities from fleet.models where id=%s", (model_id,),
            ).fetchone()
        return RobotModel(row[0], row[1], row[2], row[3] or "", frozenset(row[4] or ())) if row else None

    def list_models(self) -> list[RobotModel]:
        with self._connection() as conn:
            rows = self._ordered(
                conn, "models", "select q.id,q.vendor_id,q.code,q.machine_type,q.capabilities,q.created_at from fleet.models q",
            )
            return [RobotModel(r[0], r[1], r[2], r[3] or "", frozenset(r[4] or ())) for r in rows]

    def put_robot(self, value: Robot) -> None:
        with self._connection() as conn:
            row = conn.execute(
                "insert into fleet.robots(id,model_id,serial,asset_code,state) values (%s,%s,%s,%s,%s) "
                "on conflict (id) do update set state=excluded.state where fleet.robots.model_id=excluded.model_id "
                "and fleet.robots.serial=excluded.serial and fleet.robots.asset_code=excluded.asset_code returning id",
                (value.id, value.model_id, value.serial, value.asset_code, value.state),
            ).fetchone()
            if row is None:
                raise ResourcesRuleError("robot không thể đổi model, số sê-ri hoặc mã tài sản")
            self._order(conn, "robots", value.id)

    def get_robot(self, robot_id: UUID, site_id: UUID) -> Robot | None:
        with self._connection() as conn:
            row = conn.execute(
                "select r.id,r.model_id,r.serial,r.asset_code,r.state from fleet.robots r "
                "where r.id=%s and exists (select 1 from fleet.placements p where p.robot_id=r.id and p.site_id=%s)",
                (robot_id, site_id),
            ).fetchone()
        return Robot(*row) if row else None

    def list_robots(self, site_id: UUID) -> list[Robot]:
        with self._connection() as conn:
            sql = (
                "select q.id,q.model_id,q.serial,q.asset_code,q.state,q.created_at from fleet.robots q "
                "where exists (select 1 from fleet.placements p where p.robot_id=q.id and p.site_id=%s)"
            )
            rows = self._ordered(conn, "robots", sql, (site_id,))
            return [Robot(*row[:5]) for row in rows]

    def get_robot_by_serial(self, serial: str, site_id: UUID) -> Robot | None:
        with self._connection() as conn:
            row = conn.execute(
                "select r.id,r.model_id,r.serial,r.asset_code,r.state from fleet.robots r where r.serial=%s "
                "and exists (select 1 from fleet.placements p where p.robot_id=r.id and p.site_id=%s) "
                "order by r.created_at,r.id limit 1",
                (serial, site_id),
            ).fetchone()
        return Robot(*row) if row else None

    def get_robot_by_asset_code(self, asset_code: str, site_id: UUID) -> Robot | None:
        with self._connection() as conn:
            row = conn.execute(
                "select r.id,r.model_id,r.serial,r.asset_code,r.state from fleet.robots r where r.asset_code=%s "
                "and exists (select 1 from fleet.placements p where p.robot_id=r.id and p.site_id=%s)",
                (asset_code, site_id),
            ).fetchone()
        return Robot(*row) if row else None

    # Placement and shift / roster.
    @staticmethod
    def _placement(row) -> Placement:
        valid = row[5]
        return Placement(row[0], row[1], row[2], row[3], row[4], valid.lower, valid.upper)

    def put_placement(self, value: Placement) -> None:
        with self._connection() as conn:
            self._lock(conn, f"placement-robot:{value.robot_id}")
            valid = _window(value.placed_at, value.removed_at) if value.removed_at else Range(value.placed_at, None, "[)")
            old = conn.execute(
                "select valid, valid @> %s from fleet.placements where site_id=%s and id=%s",
                (valid, value.site_id, value.id),
            ).fetchone()
            conflict = conn.execute(
                "select id from fleet.placements where robot_id=%s and id<>%s and valid && %s limit 1",
                (value.robot_id, value.id, valid),
            ).fetchone()
            if conflict and not (old is not None and old[1]):
                raise ResourcesConflictError("thời kỳ bố trí robot bị chồng với một cơ sở khác")
            row = conn.execute(
                "insert into fleet.placements(id,site_id,robot_id,local_code,vendor_ref,valid) "
                "values (%s,%s,%s,%s,%s,%s) on conflict (id) do update set local_code=excluded.local_code, "
                "vendor_ref=excluded.vendor_ref,valid=excluded.valid where fleet.placements.site_id=excluded.site_id "
                "and fleet.placements.robot_id=excluded.robot_id returning id",
                (value.id, value.site_id, value.robot_id, value.local_code, value.vendor_ref, valid),
            ).fetchone()
            if row is None:
                raise ResourcesRuleError("không thể chuyển bố trí sang cơ sở hoặc robot khác")
            self._order(conn, "placements", value.id)

    def get_placement(self, placement_id: UUID, site_id: UUID) -> Placement | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id,site_id,robot_id,local_code,vendor_ref,valid from fleet.placements where id=%s and site_id=%s",
                (placement_id, site_id),
            ).fetchone()
        return self._placement(row) if row else None

    def list_placements(self, site_id: UUID) -> list[Placement]:
        with self._connection() as conn:
            rows = self._ordered(conn, "placements", "select q.id,q.site_id,q.robot_id,q.local_code,q.vendor_ref,q.valid,q.created_at "
                                     "from fleet.placements q where q.site_id=%s", (site_id,))
            return [self._placement(row) for row in rows]

    def list_all_placements(self, site_id: UUID) -> list[Placement]:
        return self.list_placements(site_id)

    @staticmethod
    def _shift(row) -> Shift:
        window = row[2]
        return Shift(row[0], row[1], window.lower, window.upper)

    def put_shift(self, value: Shift) -> None:
        with self._connection() as conn:
            team = conn.execute(
                "select id from org.teams where site_id=%s order by created_at,id limit 1", (value.site_id,),
            ).fetchone()
            if team is None:
                raise ResourcesRuleError("cần có tổ thuộc cơ sở trước khi lưu ca")
            row = conn.execute(
                'insert into fleet.shifts(id,site_id,code,"window",team_id) values (%s,%s,%s,%s,%s) '
                'on conflict (id) do update set "window"=excluded."window" where fleet.shifts.site_id=excluded.site_id '
                "returning id",
                (value.id, value.site_id, str(value.id), _window(value.start_at, value.end_at), team[0]),
            ).fetchone()
            if row is None:
                raise ResourcesRuleError("ca không thuộc cơ sở hiện tại")
            self._order(conn, "shifts", value.id)

    def get_shift(self, shift_id: UUID, site_id: UUID) -> Shift | None:
        with self._connection() as conn:
            row = conn.execute(
                'select id,site_id,"window" from fleet.shifts where id=%s and site_id=%s', (shift_id, site_id),
            ).fetchone()
        if row is None:
            return None
        window = row[2]
        return Shift(row[0], row[1], window.lower, window.upper)

    def list_shifts(self, site_id: UUID) -> list[Shift]:
        with self._connection() as conn:
            rows = self._ordered(
                conn, "shifts", 'select q.id,q.site_id,q."window",q.created_at from fleet.shifts q where q.site_id=%s',
                (site_id,),
            )
            return [Shift(row[0], row[1], row[2].lower, row[2].upper) for row in rows]

    def put_roster(self, value: Roster) -> None:
        with self._connection() as conn:
            belongs = conn.execute(
                "select 1 from org.sites s join org.site_groups g on g.id=s.group_id "
                "join fleet.employees e on e.org_id=g.org_id "
                "join fleet.shifts sh on sh.site_id=s.id and sh.id=%s "
                "where s.id=%s and e.id=%s",
                (value.shift_id, value.site_id, value.employee_id),
            ).fetchone()
            if belongs is None:
                raise ResourcesRuleError("nhân viên không thuộc tổ chức của cơ sở")
            row = conn.execute(
                'insert into fleet.rosters(id,site_id,employee_id,shift_id,mode,"window",state) '
                'values (%s,%s,%s,%s,\'scheduled\',%s,%s) on conflict (id) do update set "window"=excluded."window",state=excluded.state '
                "where fleet.rosters.site_id=excluded.site_id and fleet.rosters.employee_id=excluded.employee_id "
                "and fleet.rosters.shift_id=excluded.shift_id returning id",
                (value.id, value.site_id, value.employee_id, value.shift_id, _window(value.start_at, value.end_at), value.state),
            ).fetchone()
            if row is None:
                raise ResourcesRuleError("lịch trực không thể đổi cơ sở, nhân viên hoặc ca")
            self._order(conn, "rosters", value.id)

    def list_rosters(self, site_id: UUID) -> list[Roster]:
        with self._connection() as conn:
            rows = self._ordered(conn, "rosters", 'select q.id,q.site_id,q.employee_id,q.shift_id,q."window",q.state,q.created_at '
                                     "from fleet.rosters q where q.site_id=%s", (site_id,))
            return [Roster(r[0], r[1], r[2], r[3], r[4].lower, r[4].upper, r[5]) for r in rows]

    def list_all_rosters(self, site_id: UUID) -> list[Roster]:
        return self.list_rosters(site_id)

    # Assignments are in clean.assignments, the canonical site-scoped table.
    @staticmethod
    def _assignment(row) -> Assignment:
        w = row[7]
        return Assignment(row[0], row[1], row[2], row[3], row[4], row[5], w.lower, w.upper,
                          row[8], row[9], row[10], row[11], row[6])

    def put_assignment(self, value: Assignment) -> None:
        with self._connection() as conn:
            belongs = conn.execute(
                "select 1 from org.sites s join org.site_groups g on g.id=s.group_id "
                "join fleet.employees e on e.org_id=g.org_id and e.id=%s "
                "join clean.items i on i.site_id=s.id and i.id=%s "
                "join fleet.shifts sh on sh.site_id=s.id and sh.id=%s "
                "where s.id=%s and (%s::uuid is null or exists ("
                "select 1 from fleet.placements p where p.site_id=s.id and p.robot_id=%s and p.valid && %s))",
                (value.employee_id, value.item_id, value.shift_id, value.site_id, value.robot_id, value.robot_id,
                 _window(value.start_at, value.end_at)),
            ).fetchone()
            if belongs is None:
                raise ResourcesRuleError("nhân viên không thuộc tổ chức của cơ sở")
            keys = sorted({f"assignment:{value.site_id}:employee:{value.employee_id}",
                           f"assignment:{value.site_id}:robot:{value.robot_id}" if value.robot_id else f"assignment:{value.site_id}:robot:none"})
            for key in keys:
                self._lock(conn, key)
            if value.state in {"assigned", "active"}:
                overlap = conn.execute(
                    "select id from clean.assignments where site_id=%s and id<>%s and state in ('assigned','active') "
                    'and "window" && %s and (owner_id=%s or (%s::uuid is not null and robot_id=%s)) limit 1',
                    (value.site_id, value.id, _window(value.start_at, value.end_at), value.employee_id,
                     value.robot_id, value.robot_id),
                ).fetchone()
                if overlap:
                    raise ResourcesConflictError("lịch phân công bị trùng")
            row = conn.execute(
                'insert into clean.assignments(id,site_id,item_id,owner_id,robot_id,shift_id,"window",state,assigned_by_id,'
                "required_skill,required_capability,obligation_id) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                'on conflict (id) do update set "window"=excluded."window",state=excluded.state,required_skill=excluded.required_skill,'
                "required_capability=excluded.required_capability,obligation_id=excluded.obligation_id "
                "where clean.assignments.site_id=excluded.site_id and clean.assignments.item_id=excluded.item_id "
                "and clean.assignments.owner_id=excluded.owner_id and clean.assignments.robot_id is not distinct from excluded.robot_id "
                "and clean.assignments.shift_id=excluded.shift_id and clean.assignments.assigned_by_id=excluded.assigned_by_id returning id",
                (value.id, value.site_id, value.item_id, value.employee_id, value.robot_id, value.shift_id,
                 _window(value.start_at, value.end_at), value.state, value.assigned_by, value.required_skill,
                 value.required_capability, value.obligation_id),
            ).fetchone()
            if row is None:
                raise ResourcesRuleError("phân công không thể đổi cơ sở hoặc liên kết khóa ngoại")
            self._order(conn, "assignments", value.id)

    def get_assignment(self, site_id: UUID, assignment_id: UUID) -> Assignment | None:
        with self._connection() as conn:
            row = conn.execute(
                'select id,site_id,item_id,owner_id,robot_id,shift_id,state,"window",required_skill,required_capability,assigned_by_id,obligation_id '
                "from clean.assignments where site_id=%s and id=%s", (site_id, assignment_id),
            ).fetchone()
        return self._assignment(row) if row else None

    def list_assignments(self, site_id: UUID) -> list[Assignment]:
        with self._connection() as conn:
            rows = self._ordered(conn, "assignments", 'select q.id,q.site_id,q.item_id,q.owner_id,q.robot_id,q.shift_id,q.state,q."window",'
                                     "q.required_skill,q.required_capability,q.assigned_by_id,q.obligation_id,q.created_at "
                                     "from clean.assignments q where q.site_id=%s", (site_id,))
            return [self._assignment(row) for row in rows]

    def list_all_assignments(self, site_id: UUID) -> list[Assignment]:
        return self.list_assignments(site_id)

    # Runs and exactly-once obligation counting.
    @staticmethod
    def _run(row) -> Run:
        return Run(row[0], row[1], row[2], row[3], row[4], row[5], row[6], row[7], row[8], row[9], row[10],
                   row[11], row[12], row[13])

    def find_run(self, placement_id: UUID, source_id: UUID, external_run: str, site_id: UUID) -> Run | None:
        sql = "select id,site_id,placement_id,source_id,external_run,start_at,end_at,status,area_m2,minutes,warning,assignment_id,needs_reconciliation,obligation_recorded,created_at from fleet.runs where placement_id=%s and source_id=%s and external_run=%s"
        sql += " and site_id=%s"
        params: tuple = (placement_id, source_id, external_run, site_id)
        sql += " order by created_at,id limit 1"
        with self._connection() as conn:
            row = conn.execute(sql, params).fetchone()
        return self._run(row) if row else None

    def put_run(self, value: Run) -> None:
        area = _check_numeric_18_4(value.area_m2, "di\u1ec7n t\u00edch")
        minutes = _check_numeric_18_4(value.minutes, "th\u1eddi l\u01b0\u1ee3ng")
        if area is not None and area < 0 or minutes is not None and minutes < 0:
            raise ResourcesRuleError("di\u1ec7n t\u00edch v\u00e0 th\u1eddi l\u01b0\u1ee3ng kh\u00f4ng \u0111\u01b0\u1ee3c \u00e2m")
        with self._connection() as conn:
            self._lock(conn, f"run-key:{value.placement_id}:{value.source_id}:{value.external_run}")
            obligation_id = None
            if value.assignment_id is not None:
                assignment = conn.execute(
                    "select obligation_id from clean.assignments where site_id=%s and id=%s",
                    (value.site_id, value.assignment_id),
                ).fetchone()
                obligation_id = assignment[0] if assignment else None
            prior = conn.execute(
                "select r.id,a.obligation_id from fleet.runs r "
                "left join clean.assignments a on a.site_id=r.site_id and a.id=r.assignment_id "
                "where r.placement_id=%s and r.source_id=%s and r.external_run=%s and r.site_id=%s",
                (value.placement_id, value.source_id, value.external_run, value.site_id),
            ).fetchone()
            prior_obligation_id = prior[1] if prior else None
            for locked_obligation_id in sorted(
                {item for item in (prior_obligation_id, obligation_id) if item is not None}, key=str,
            ):
                self._lock(conn, f"obligation:{value.site_id}:{locked_obligation_id}")
            row = conn.execute(
                "insert into fleet.runs(id,site_id,placement_id,assignment_id,source_id,external_run,start_at,end_at,status,area_m2,minutes,warning,needs_reconciliation,obligation_recorded) "
                "values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                "on conflict (site_id,id) do update set assignment_id=excluded.assignment_id,start_at=excluded.start_at,end_at=excluded.end_at,"
                "status=excluded.status,area_m2=excluded.area_m2,minutes=excluded.minutes,warning=excluded.warning,"
                "needs_reconciliation=excluded.needs_reconciliation,obligation_recorded=false "
                "where fleet.runs.placement_id=excluded.placement_id and fleet.runs.source_id=excluded.source_id "
                "and fleet.runs.external_run=excluded.external_run returning id",
                (value.id, value.site_id, value.placement_id, value.assignment_id, value.source_id, value.external_run,
                 value.start_at, value.end_at, value.status, area, minutes, value.warning,
                 value.needs_reconciliation, False),
            ).fetchone()
            if row is None:
                raise ResourcesRuleError("run violates site or idempotency constraints")
            stored_id = row[0]
            is_complete = value.status.lower() in {"complete", "completed", "success", "succeeded"}
            should_count = bool(value.obligation_recorded and obligation_id is not None and value.end_at is not None and is_complete)
            if prior_obligation_id is not None and prior_obligation_id != obligation_id:
                conn.execute(
                    "delete from fleet.obligation_run_counts where site_id=%s and obligation_id=%s and run_id=%s",
                    (value.site_id, prior_obligation_id, stored_id),
                )
            if should_count:
                conn.execute(
                    "insert into fleet.obligation_run_counts(site_id,obligation_id,run_id) values (%s,%s,%s) "
                    "on conflict (site_id,obligation_id) do nothing",
                    (value.site_id, obligation_id, stored_id),
                )
            else:
                conn.execute(
                    "delete from fleet.obligation_run_counts where site_id=%s and run_id=%s",
                    (value.site_id, stored_id),
                )
            winner = None
            if obligation_id is not None:
                winner = conn.execute(
                    "select run_id from fleet.obligation_run_counts where site_id=%s and obligation_id=%s",
                    (value.site_id, obligation_id),
                ).fetchone()
            recorded = bool(should_count and winner and winner[0] == stored_id)
            conn.execute(
                "update fleet.runs set obligation_recorded=%s where site_id=%s and id=%s",
                (recorded, value.site_id, stored_id),
            )
            self._order(conn, "runs", stored_id)

    def list_runs(self, site_id: UUID) -> list[Run]:
        with self._connection() as conn:
            rows = self._ordered(conn, "runs", "select q.id,q.site_id,q.placement_id,q.source_id,q.external_run,q.start_at,q.end_at,q.status,"
                                     "q.area_m2,q.minutes,q.warning,q.assignment_id,q.needs_reconciliation,q.obligation_recorded,q.created_at "
                                     "from fleet.runs q where q.site_id=%s", (site_id,))
            return [self._run(row) for row in rows]

    def get_counted_obligation(self, site_id: UUID, obligation_id: UUID) -> UUID | None:
        with self._connection() as conn:
            row = conn.execute(
                "select run_id from fleet.obligation_run_counts where site_id=%s and obligation_id=%s",
                (site_id, obligation_id),
            ).fetchone()
        return row[0] if row else None

    def mark_obligation_counted(self, site_id: UUID, obligation_id: UUID, run_id: UUID) -> None:
        with self._connection() as conn:
            self._lock(conn, f"obligation:{site_id}:{obligation_id}")
            conn.execute(
                "insert into fleet.obligation_run_counts(site_id,obligation_id,run_id) values (%s,%s,%s) "
                "on conflict (site_id,obligation_id) do nothing", (site_id, obligation_id, run_id),
            )

    def unmark_obligation_counted(self, site_id: UUID, obligation_id: UUID, run_id: UUID) -> None:
        with self._connection() as conn:
            self._lock(conn, f"obligation:{site_id}:{obligation_id}")
            conn.execute(
                "delete from fleet.obligation_run_counts where site_id=%s and obligation_id=%s and run_id=%s",
                (site_id, obligation_id, run_id),
            )

    # Rework and maintenance.
    @staticmethod
    def _rework(row) -> Rework:
        return Rework(row[0], row[1], row[2], row[3], row[4], row[5], ReworkState(row[6]), row[7], row[8], row[9])

    def put_rework(self, value: Rework) -> None:
        with self._connection() as conn:
            row = conn.execute(
                "insert into fleet.reworks(id,site_id,assignment_id,location,reason,created_by_id,state,handler_id,completed_by_id,reviewer_id) "
                "values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict (site_id,id) do update set location=excluded.location,reason=excluded.reason,"
                "state=excluded.state,handler_id=excluded.handler_id,completed_by_id=excluded.completed_by_id,reviewer_id=excluded.reviewer_id "
                "where fleet.reworks.assignment_id=excluded.assignment_id and fleet.reworks.created_by_id=excluded.created_by_id returning id",
                (value.id, value.site_id, value.assignment_id, value.location, value.reason, value.created_by,
                 value.state.value, value.handler_id, value.completed_by, value.reviewer_id),
            ).fetchone()
            if row is None:
                raise ResourcesRuleError("phần bổ sung không thuộc cơ sở hoặc đổi liên kết bất biến")
            self._order(conn, "reworks", value.id)

    def get_rework(self, site_id: UUID, rework_id: UUID) -> Rework | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id,site_id,assignment_id,location,reason,created_by_id,state,handler_id,completed_by_id,reviewer_id "
                "from fleet.reworks where site_id=%s and id=%s", (site_id, rework_id),
            ).fetchone()
        return self._rework(row) if row else None

    def list_reworks(self, site_id: UUID) -> list[Rework]:
        with self._connection() as conn:
            rows = self._ordered(conn, "reworks", "select q.id,q.site_id,q.assignment_id,q.location,q.reason,q.created_by_id,q.state,"
                                     "q.handler_id,q.completed_by_id,q.reviewer_id,q.created_at from fleet.reworks q where q.site_id=%s", (site_id,))
            return [self._rework(row) for row in rows]

    @staticmethod
    def _maintenance(row) -> Maintenance:
        return Maintenance(row[0], row[1], row[2], row[3], row[4], row[5], row[6], row[7], row[8])

    def put_maintenance(self, value: Maintenance) -> None:
        with self._connection() as conn:
            belongs = conn.execute(
                "select 1 from org.sites s join org.site_groups g on g.id=s.group_id "
                "join fleet.employees e on e.org_id=g.org_id and e.id=%s "
                "join fleet.placements p on p.site_id=s.id and p.id=%s "
                "where s.id=%s",
                (value.technician_id, value.placement_id, value.site_id),
            ).fetchone()
            if belongs is None:
                raise ResourcesRuleError("kỹ thuật viên không thuộc tổ chức của cơ sở")
            self._lock(conn, f"maintenance:{value.site_id}:{value.placement_id}")
            if value.state != "closed":
                other = conn.execute(
                    "select id from fleet.maintenance where site_id=%s and placement_id=%s and id<>%s and state<>'closed' limit 1",
                    (value.site_id, value.placement_id, value.id),
                ).fetchone()
                if other:
                    raise ResourcesConflictError("robot đã có hồ sơ bảo trì đang mở")
            row = conn.execute(
                "insert into fleet.maintenance(id,site_id,placement_id,technician_id,reason,state,test_result,returned_at,accepted_by_id) "
                "values (%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict (site_id,id) do update set state=excluded.state,"
                "test_result=excluded.test_result,returned_at=excluded.returned_at,accepted_by_id=excluded.accepted_by_id "
                "where fleet.maintenance.placement_id=excluded.placement_id and fleet.maintenance.technician_id=excluded.technician_id "
                "and fleet.maintenance.reason=excluded.reason returning id",
                (value.id, value.site_id, value.placement_id, value.technician_id, value.reason, value.state,
                 value.test_result, value.returned_at, value.accepted_by),
            ).fetchone()
            if row is None:
                raise ResourcesRuleError("hồ sơ bảo trì không thể đổi cơ sở hoặc robot")
            self._order(conn, "maintenance", value.id)

    def get_maintenance(self, site_id: UUID, maintenance_id: UUID) -> Maintenance | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id,site_id,placement_id,technician_id,reason,state,test_result,returned_at,accepted_by_id "
                "from fleet.maintenance where site_id=%s and id=%s", (site_id, maintenance_id),
            ).fetchone()
        return self._maintenance(row) if row else None

    def list_maintenance(self, site_id: UUID) -> list[Maintenance]:
        with self._connection() as conn:
            rows = self._ordered(conn, "maintenance", "select q.id,q.site_id,q.placement_id,q.technician_id,q.reason,q.state,"
                                     "q.test_result,q.returned_at,q.accepted_by_id,q.created_at from fleet.maintenance q where q.site_id=%s", (site_id,))
            return [self._maintenance(row) for row in rows]

    # Wearables, bindings, coarse staff location.
    def put_device(self, value: WearableDevice) -> None:
        with self._connection() as conn:
            row = conn.execute(
                "insert into iot.devices(id,org_id,serial,kind,state) values (%s,%s,%s,%s,%s) "
                "on conflict (id) do update set state=excluded.state where iot.devices.org_id=excluded.org_id "
                "and iot.devices.serial=excluded.serial and iot.devices.kind=excluded.kind returning id",
                (value.id, value.org_id, value.serial, value.kind, value.state),
            ).fetchone()
            if row is None:
                raise ResourcesRuleError("thiết bị đeo không thuộc tổ chức hiện tại hoặc đổi khóa bất biến")
            self._order(conn, "devices", value.id)

    def get_device(self, device_id: UUID, org_id: UUID) -> WearableDevice | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id,org_id,serial,state,kind from iot.devices where id=%s and org_id=%s",
                (device_id, org_id),
            ).fetchone()
        return WearableDevice(*row) if row else None

    def list_devices(self, org_id: UUID) -> list[WearableDevice]:
        with self._connection() as conn:
            rows = self._ordered(
                conn, "devices", "select q.id,q.org_id,q.serial,q.state,q.kind,q.created_at from iot.devices q where q.org_id=%s",
                (org_id,),
            )
            return [WearableDevice(*row[:5]) for row in rows]

    @staticmethod
    def _binding(row) -> Binding:
        w = row[5]
        return Binding(row[0], row[1], row[2], row[3], row[4], w.lower, w.upper, row[6], BindingState(row[8]), row[7])

    def put_binding(self, value: Binding) -> None:
        with self._connection() as conn:
            belongs = conn.execute(
                "select 1 from org.sites s join org.site_groups g on g.id=s.group_id "
                "join fleet.employees e on e.org_id=g.org_id join iot.devices d on d.org_id=g.org_id "
                "join fleet.shifts sh on sh.site_id=s.id where s.id=%s and e.id=%s and d.id=%s and sh.id=%s",
                (value.site_id, value.employee_id, value.device_id, value.shift_id),
            ).fetchone()
            if belongs is None:
                raise ResourcesRuleError("nhân viên, thiết bị hoặc ca không thuộc phạm vi cơ sở")
            lock_keys = sorted((f"binding:{value.site_id}:device:{value.device_id}",
                                f"binding:{value.site_id}:employee:{value.employee_id}"))
            for key in lock_keys:
                self._lock(conn, key)
            if value.state is BindingState.ACTIVE:
                overlap = conn.execute(
                    "select id from iot.bindings where site_id=%s and id<>%s and state='active' "
                    'and "window" && %s and (device_id=%s or employee_id=%s) limit 1',
                    (value.site_id, value.id, _window(value.start_at, value.end_at), value.device_id, value.employee_id),
                ).fetchone()
                if overlap:
                    raise ResourcesConflictError("người hoặc thiết bị đã được gán trong khung giờ này")
            row = conn.execute(
                'insert into iot.bindings(id,site_id,device_id,employee_id,shift_id,"window",issued_by_id,returned_at,state) '
                'values (%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict (site_id,id) do update set "window"=excluded."window",'
                "returned_at=excluded.returned_at,state=excluded.state where iot.bindings.device_id=excluded.device_id "
                "and iot.bindings.employee_id=excluded.employee_id and iot.bindings.shift_id=excluded.shift_id "
                "and iot.bindings.issued_by_id=excluded.issued_by_id and (iot.bindings.state='active' or excluded.state='active') returning id",
                (value.id, value.site_id, value.device_id, value.employee_id, value.shift_id,
                 _window(value.start_at, value.end_at), value.issued_by, value.returned_at, value.state.value),
            ).fetchone()
            if row is None:
                raise ResourcesConflictError("phiên thiết bị đã được thu hồi hoặc không thể đổi liên kết")
            self._order(conn, "bindings", value.id)

    def get_binding(self, site_id: UUID, binding_id: UUID) -> Binding | None:
        with self._connection() as conn:
            row = conn.execute(
                'select id,site_id,device_id,employee_id,shift_id,"window",issued_by_id,returned_at,state '
                "from iot.bindings where site_id=%s and id=%s", (site_id, binding_id),
            ).fetchone()
        return self._binding(row) if row else None

    def list_bindings(self, site_id: UUID) -> list[Binding]:
        with self._connection() as conn:
            rows = self._ordered(conn, "bindings", 'select q.id,q.site_id,q.device_id,q.employee_id,q.shift_id,q."window",'
                                     "q.issued_by_id,q.returned_at,q.state,q.created_at from iot.bindings q where q.site_id=%s", (site_id,))
            return [self._binding(row) for row in rows]

    def put_position(self, value: Position) -> None:
        with self._connection() as conn:
            belongs = conn.execute(
                "select 1 from iot.bindings b join iot.devices d on d.id=b.device_id "
                "join org.sites s on s.id=b.site_id join org.site_groups g on g.id=s.group_id "
                "join fleet.employees e on e.org_id=g.org_id "
                "where b.site_id=%s and b.id=%s and b.employee_id=%s and b.device_id=%s and e.id=%s",
                (value.site_id, value.binding_id, value.employee_id, value.source_id, value.employee_id),
            ).fetchone()
            if belongs is None:
                raise ResourcesRuleError("vị trí không khớp phiên thiết bị, nhân viên hoặc cơ sở")
            self._lock(conn, f"position:{value.site_id}:{value.employee_id}")
            prior = conn.execute(
                "select id,site_id from iot.staff_now where employee_id=%s for update", (value.employee_id,),
            ).fetchone()
            row = conn.execute(
                "insert into iot.staff_now(id,site_id,binding_id,employee_id,source_id,floor_id,zone_id,map_id,"
                "calibrated,precision,measured_at,received_at,expires_at,x,y,accuracy) "
                "values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,null,null,null) "
                "on conflict (employee_id) do update set id=excluded.id,binding_id=excluded.binding_id,source_id=excluded.source_id,"
                "floor_id=excluded.floor_id,zone_id=excluded.zone_id,map_id=excluded.map_id,calibrated=excluded.calibrated,"
                "precision=excluded.precision,measured_at=excluded.measured_at,received_at=excluded.received_at,expires_at=excluded.expires_at "
                "where iot.staff_now.site_id=excluded.site_id and iot.staff_now.measured_at < excluded.measured_at returning id",
                (value.id, value.site_id, value.binding_id, value.employee_id, value.source_id, value.floor_id,
                 value.zone_id, value.map_id, value.calibrated, value.precision, value.measured_at, value.received_at, value.expires_at),
            ).fetchone()
            if row is None:
                existing = conn.execute("select site_id from iot.staff_now where employee_id=%s", (value.employee_id,)).fetchone()
                if existing and existing[0] != value.site_id:
                    raise ResourcesRuleError("vị trí hiện tại của nhân viên thuộc cơ sở khác")
                raise ResourcesConflictError("vị trí cũ hơn hoặc trùng thời điểm đo đã được lưu")
            stored_id = row[0]
            if prior is not None and prior[1] == value.site_id and prior[0] != stored_id:
                conn.execute(
                    "delete from fleet.resource_order where table_name='staff_now' and row_id=%s", (stored_id,),
                )
                moved = conn.execute(
                    "update fleet.resource_order set row_id=%s where table_name='staff_now' and row_id=%s",
                    (stored_id, prior[0]),
                )
                if moved.rowcount == 0:
                    self._order(conn, "staff_now", stored_id)
            else:
                self._order(conn, "staff_now", stored_id)

    @staticmethod
    def _position(row) -> Position:
        return Position(row[0], row[1], row[2], row[3], row[4], row[5], row[6], row[7], row[8], row[9], row[10], row[11], row[12])

    def get_position(self, employee_id: UUID, site_id: UUID) -> Position | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id,site_id,binding_id,employee_id,source_id,floor_id,zone_id,map_id,calibrated,precision,measured_at,received_at,expires_at "
                "from iot.staff_now where employee_id=%s and site_id=%s",
                (employee_id, site_id),
            ).fetchone()
        return self._position(row) if row else None

    def list_positions(self, site_id: UUID) -> list[Position]:
        with self._connection() as conn:
            sql = (
                "select q.id,q.site_id,q.binding_id,q.employee_id,q.source_id,q.floor_id,q.zone_id,q.map_id,q.calibrated,"
                "q.precision,q.measured_at,q.received_at,q.expires_at,q.created_at from iot.staff_now q where q.site_id=%s"
            )
            rows = self._ordered(conn, "staff_now", sql, (site_id,))
            return [self._position(row) for row in rows]

    def delete_position(self, employee_id: UUID, site_id: UUID) -> None:
        with self._connection() as conn:
            row = conn.execute(
                "delete from iot.staff_now where employee_id=%s and site_id=%s returning id", (employee_id, site_id),
            ).fetchone()
            if row is not None:
                conn.execute(
                    "delete from fleet.resource_order where table_name='staff_now' and row_id=%s", (row[0],),
                )

    # Robot commands. A short lease serializes requests for one physical robot.
    def put_command(self, value: RobotCommand) -> None:
        with self._connection() as conn:
            self._lock(conn, f"command-request:{value.site_id}:{value.request_id}")
            assignment = conn.execute(
                'select robot_id,"window" from clean.assignments where site_id=%s and id=%s',
                (value.site_id, value.assignment_id),
            ).fetchone()
            if assignment is None or assignment[0] is None:
                raise ResourcesRuleError("phân công robot không thuộc cơ sở hiện tại")
            robot_id, window = assignment
            placement = conn.execute(
                "select 1 from fleet.placements where site_id=%s and id=%s and robot_id=%s and valid && %s",
                (value.site_id, value.placement_id, robot_id, window),
            ).fetchone()
            if placement is None:
                raise ResourcesRuleError("placement does not belong to the assignment robot and time window")
            self._lock(conn, f"command-robot:{value.site_id}:{robot_id}")
            old = conn.execute(
                "select id,assignment_id,placement_id,actor_id,request_id,action,state,lease_id "
                "from fleet.commands where site_id=%s and request_id=%s", (value.site_id, value.request_id),
            ).fetchone()
            lease_id = old[7] if old else None
            if old is None:
                active = conn.execute(
                    'select id from fleet.leases where site_id=%s and robot_id=%s and state=\'active\' and "window" @> clock_timestamp() limit 1',
                    (value.site_id, robot_id),
                ).fetchone()
                if active:
                    raise ResourcesConflictError("robot đang xử lý một lệnh khác")
                grant = conn.execute(
                    "select id from iam.grants where site_id=%s and user_id=%s and state='active' and valid @> now() "
                    "order by created_at desc,id limit 1", (value.site_id, value.actor_id),
                ).fetchone()
                if grant is None:
                    raise ResourcesRuleError("không tìm thấy quyền đang hiệu lực cho lệnh robot")
                epoch = conn.execute("select coalesce(max(epoch),0)+1 from fleet.leases where robot_id=%s", (robot_id,)).fetchone()[0]
                lease = conn.execute(
                    'insert into fleet.leases(site_id,robot_id,grant_id,holder_id,"window",epoch,state) '
                    'select %s,%s,%s,%s,tstzrange(t.ts,t.ts+interval \'5 seconds\',\'[)\'),%s,\'active\' '
                    'from (select clock_timestamp() as ts) t returning id',  # một mốc thời gian: cửa sổ đúng 5 giây
                    (value.site_id, robot_id, grant[0], value.actor_id, epoch),
                ).fetchone()
                lease_id = lease[0]
            body_hash = sha256(f"{value.assignment_id}:{value.actor_id}:{value.action}".encode()).hexdigest()
            row = conn.execute(
                "insert into fleet.commands(id,site_id,assignment_id,placement_id,lease_id,actor_id,request_id,action,body_hash,state,sent_at) "
                "values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict (site_id,request_id) do update set state=excluded.state,"
                "sent_at=coalesce(fleet.commands.sent_at,excluded.sent_at) where fleet.commands.assignment_id=excluded.assignment_id "
                "and fleet.commands.placement_id=excluded.placement_id and fleet.commands.actor_id=excluded.actor_id "
                "and fleet.commands.action=excluded.action returning id,state",
                (value.id, value.site_id, value.assignment_id, value.placement_id, lease_id, value.actor_id, value.request_id,
                 value.action, body_hash, value.state, datetime.now(timezone.utc) if value.state not in {"queued", "unknown"} else None),
            ).fetchone()
            if row is None:
                raise ResourcesConflictError("mã yêu cầu đã dùng cho lệnh khác")
            stored_id = row[0]
            self._order(conn, "commands", stored_id)
            if old is None or old[6] != value.state:
                conn.execute(
                    "insert into fleet.command_events(site_id,command_id,status,at,source_ref,detail) "
                    "values (%s,%s,%s,%s,null,%s)",
                    (value.site_id, stored_id, value.state, datetime.now(timezone.utc), "resources repository state change"),
                )

    def get_command(self, site_id: UUID, request_id: UUID) -> RobotCommand | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id,site_id,assignment_id,placement_id,actor_id,request_id,action,state "
                "from fleet.commands where site_id=%s and request_id=%s", (site_id, request_id),
            ).fetchone()
        return RobotCommand(*row) if row else None

    def get_command_for_update(self, site_id: UUID, request_id: UUID) -> RobotCommand | None:
        if self._transaction_depth.get() == 0:
            raise RuntimeError("get_command_for_update requires an active repository transaction")
        with self._connection() as conn:
            self._lock(conn, f"command-request:{site_id}:{request_id}")
            row = conn.execute(
                "select id,site_id,assignment_id,placement_id,actor_id,request_id,action,state "
                "from fleet.commands where site_id=%s and request_id=%s for update", (site_id, request_id),
            ).fetchone()
        return RobotCommand(*row) if row else None

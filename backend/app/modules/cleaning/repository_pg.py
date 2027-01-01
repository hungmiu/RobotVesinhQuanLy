"""PostgreSQL repository for site-scoped cleaning data."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Iterator
from uuid import UUID
from zoneinfo import ZoneInfo

from psycopg import Connection
from psycopg.errors import (
    CheckViolation, DataError, DeadlockDetected, ExclusionViolation, ForeignKeyViolation,
    InsufficientPrivilege, IntegrityError, InterfaceError, InternalError, InvalidTextRepresentation,
    LockNotAvailable, NotNullViolation, OperationalError, ProgrammingError, QueryCanceled,
    SerializationFailure, UniqueViolation,
)
from psycopg.types.json import Jsonb

from app.core.pg import (
    DatabaseConflictError, DatabaseConstraintError, DatabaseReferenceError, DatabaseUnavailableError,
)
from .domain import Cadence, CleaningRuleError, Item, Order, OrderState, Plan, PlanState, ZoneVersion
from .service import CleaningUnavailableError


def _cadence_json(cadence: Cadence) -> dict[str, object]:
    return {
        "freq": cadence.freq,
        "times": [value.isoformat() for value in cadence.times],
        "duration_microseconds": (
            (cadence.duration.days * 86_400 + cadence.duration.seconds) * 1_000_000 + cadence.duration.microseconds
        ),
        "weekdays": list(cadence.weekdays),
    }


def _cadence_from_json(value: dict[str, object]) -> Cadence:
    return Cadence(
        str(value["freq"]), tuple(time.fromisoformat(str(item)) for item in value["times"]),
        timedelta(microseconds=int(value["duration_microseconds"])) if "duration_microseconds" in value
        else timedelta(seconds=int(value["duration_seconds"])),
        tuple(int(item) for item in value.get("weekdays", ())),
    )


class PgCleaningRepository:
    """Maps the cleaning domain to ``clean`` and ``org.zone_versions``.

    Every mutation runs in a savepoint. Use ``transaction`` to make a service
    operation atomic; repository reads stay unlocked unless a caller requests a
    ``*_for_update`` variant immediately before changing the corresponding row.
    """

    def __init__(self, connect):
        self._connect = connect
        self._active: ContextVar[Connection | None] = ContextVar(f"cleaning_pg_{id(self)}", default=None)

    @staticmethod
    def _raise_business_error(error: Exception) -> None:
        if isinstance(error, CleaningUnavailableError):
            raise error
        if isinstance(error, (DatabaseUnavailableError, DeadlockDetected, SerializationFailure,
                              LockNotAvailable, QueryCanceled, OperationalError, InterfaceError,
                              InternalError, ProgrammingError, InsufficientPrivilege)):
            retryable = isinstance(error, (DeadlockDetected, SerializationFailure, LockNotAvailable, QueryCanceled))
            if isinstance(error, DatabaseUnavailableError):
                retryable = error.retryable
            raise CleaningUnavailableError(retryable=retryable) from None
        if isinstance(error, (DatabaseConflictError, UniqueViolation, ExclusionViolation)):
            raise CleaningRuleError("dữ liệu vệ sinh đã tồn tại hoặc xung đột với bản ghi khác") from None
        if isinstance(error, (DatabaseReferenceError, ForeignKeyViolation)):
            raise CleaningRuleError("tham chiếu phiếu, vùng, cơ sở hoặc người dùng không hợp lệ") from None
        if isinstance(error, (DatabaseConstraintError, CheckViolation, NotNullViolation,
                              InvalidTextRepresentation, DataError, IntegrityError)):
            raise CleaningRuleError("dữ liệu vệ sinh không đáp ứng ràng buộc nghiệp vụ") from None
        raise error

    @contextmanager
    def _connection(self, *, write: bool = False) -> Iterator[Connection]:
        active = self._active.get()
        try:
            if active is not None:
                if write:
                    with active.transaction():
                        yield active
                else:
                    yield active
                return
            with self._connect() as conn:
                if write:
                    with conn.transaction():
                        yield conn
                else:
                    yield conn
        except (DatabaseConflictError, DatabaseConstraintError, DatabaseReferenceError, DatabaseUnavailableError,
                UniqueViolation, ExclusionViolation, ForeignKeyViolation, CheckViolation, NotNullViolation,
                InvalidTextRepresentation, DataError, IntegrityError, DeadlockDetected, SerializationFailure,
                LockNotAvailable, QueryCanceled, OperationalError, InterfaceError, InternalError,
                ProgrammingError, InsufficientPrivilege) as error:
            self._raise_business_error(error)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        factory_transaction = getattr(self._connect, "transaction", None)
        if callable(factory_transaction):
            try:
                with factory_transaction():
                    yield
            except (DatabaseConflictError, DatabaseConstraintError, DatabaseReferenceError, DatabaseUnavailableError,
                    UniqueViolation, ExclusionViolation, ForeignKeyViolation, CheckViolation, NotNullViolation,
                    InvalidTextRepresentation, DataError, IntegrityError, DeadlockDetected, SerializationFailure,
                    LockNotAvailable, QueryCanceled, OperationalError, InterfaceError, InternalError,
                    ProgrammingError, InsufficientPrivilege) as error:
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
        except (DatabaseConflictError, DatabaseConstraintError, DatabaseReferenceError, DatabaseUnavailableError,
                UniqueViolation, ExclusionViolation, ForeignKeyViolation, CheckViolation, NotNullViolation,
                InvalidTextRepresentation, DataError, IntegrityError, DeadlockDetected, SerializationFailure,
                LockNotAvailable, QueryCanceled, OperationalError, InterfaceError, InternalError,
                ProgrammingError, InsufficientPrivilege) as error:
            self._raise_business_error(error)

    @staticmethod
    def _range_parts(value) -> tuple[datetime, datetime | None]:
        return value.lower, value.upper

    @staticmethod
    def _zone_version(row) -> ZoneVersion:
        valid_from, valid_to, hours, polygon = row[6], row[7], row[8], row[9]
        if isinstance(hours, dict):
            hours = hours.get("windows", ())
        return ZoneVersion(
            row[0], row[1], row[2], row[3], row[4], row[5], valid_from, valid_to,
            tuple((time.fromisoformat(str(start)), time.fromisoformat(str(end))) for start, end in (hours or ())),
            tuple((Decimal(str(x)), Decimal(str(y))) for x, y in polygon) if polygon is not None else None,
        )

    def list_zone_versions(self, site_id: UUID, zone_id: UUID) -> list[ZoneVersion]:
        with self._connection() as conn:
            rows = conn.execute(
                "select id,site_id,zone_id,name,area_m2,surface,lower(valid),upper(valid),hours,polygon "
                "from org.zone_versions where site_id=%s and zone_id=%s order by insert_seq",
                (site_id, zone_id),
            )
            return [self._zone_version(row) for row in rows]

    def list_zone_versions_for_update(self, site_id: UUID, zone_id: UUID) -> list[ZoneVersion]:
        with self._connection() as conn:
            zone = conn.execute("select id from org.zones where site_id=%s and id=%s for update",
                                (site_id, zone_id)).fetchone()
            if zone is None:
                return []
            rows = conn.execute(
                "select id,site_id,zone_id,name,area_m2,surface,lower(valid),upper(valid),hours,polygon "
                "from org.zone_versions where site_id=%s and zone_id=%s order by insert_seq",
                (site_id, zone_id),
            )
            return [self._zone_version(row) for row in rows]

    def put_zone_versions(self, site_id: UUID, zone_id: UUID, versions: list[ZoneVersion]) -> None:
        if any(value.site_id != site_id or value.zone_id != zone_id for value in versions):
            raise CleaningRuleError("phiên bản vùng không thuộc cơ sở hoặc vùng hiện tại")
        with self._connection(write=True) as conn:
            for value in versions:
                polygon = None if value.polygon is None else [[str(x), str(y)] for x, y in value.polygon]
                row = conn.execute(
                    "insert into org.zone_versions(id,site_id,zone_id,name,area_m2,surface,hours,polygon,valid) "
                    "values (%s,%s,%s,%s,%s,%s,%s,%s,tstzrange(%s,%s,'[)')) "
                    "on conflict(id) do update set name=excluded.name,area_m2=excluded.area_m2,"
                    "surface=excluded.surface,hours=excluded.hours,polygon=excluded.polygon,valid=excluded.valid "
                    "where org.zone_versions.site_id=excluded.site_id AND org.zone_versions.zone_id=excluded.zone_id "
                    "returning id",
                    (value.id, site_id, zone_id, value.name, value.area_m2, value.surface,
                     Jsonb([[start.isoformat(), end.isoformat()] for start, end in value.hours]),
                     Jsonb(polygon) if polygon is not None else None, value.valid_from, value.valid_to),
                ).fetchone()
                if row is None:
                    raise CleaningRuleError("không thể chuyển phiên bản vùng giữa các cơ sở hoặc vùng")

    def find_zone_version(self, site_id: UUID, version_id: UUID) -> ZoneVersion | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id,site_id,zone_id,name,area_m2,surface,lower(valid),upper(valid),hours,polygon "
                "from org.zone_versions where site_id=%s and id=%s", (site_id, version_id),
            ).fetchone()
        return self._zone_version(row) if row else None

    def find_zone_version_any_site(self, version_id: UUID) -> ZoneVersion | None:
        """Exact UUID lookup retained for the P05 provider contract, which currently has no site argument."""
        with self._connection() as conn:
            row = conn.execute(
                "select id,site_id,zone_id,name,area_m2,surface,lower(valid),upper(valid),hours,polygon "
                "from org.zone_versions where id=%s", (version_id,),
            ).fetchone()
        return self._zone_version(row) if row else None

    @staticmethod
    def _plan(row) -> Plan:
        exclusions = frozenset(date.fromisoformat(value) if isinstance(value, str) else value for value in (row[7] or ()))
        return Plan(row[0], row[1], row[2], row[3], _cadence_from_json(row[4]), row[5], row[6],
                    exclusions, PlanState(row[8]), row[9])

    def get_plan(self, site_id: UUID, plan_id: UUID) -> Plan | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id,site_id,zone_id,owner_id,cadence,first_day,last_day,exclusions,state,approver_id "
                "from clean.plans where site_id=%s and id=%s", (site_id, plan_id),
            ).fetchone()
        return self._plan(row) if row else None

    def get_plan_for_update(self, site_id: UUID, plan_id: UUID) -> Plan | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id,site_id,zone_id,owner_id,cadence,first_day,last_day,exclusions,state,approver_id "
                "from clean.plans where site_id=%s and id=%s for update", (site_id, plan_id),
            ).fetchone()
        return self._plan(row) if row else None

    def put_plan(self, site_id: UUID, plan: Plan) -> None:
        if plan.site_id != site_id:
            raise CleaningRuleError("kế hoạch không thuộc cơ sở hiện tại")
        with self._connection(write=True) as conn:
            timezone_name = conn.execute("select timezone from org.sites where id=%s", (site_id,)).fetchone()
            if timezone_name is None:
                raise CleaningRuleError("không tìm thấy cơ sở")
            zone = ZoneInfo(timezone_name[0])
            lower = datetime.combine(plan.first_day, time.min, tzinfo=zone)
            upper = datetime.combine(plan.last_day + timedelta(days=1), time.min, tzinfo=zone)
            row = conn.execute(
                "insert into clean.plans(id,site_id,code,revision,valid,cadence,exclusions,state,owner_id,approval_id,"
                "zone_id,first_day,last_day,approver_id) values (%s,%s,%s,1,tstzrange(%s,%s,'[)'),%s,%s,%s,%s,NULL,"
                "%s,%s,%s,%s) on conflict(id) do update set valid=excluded.valid,cadence=excluded.cadence,"
                "exclusions=excluded.exclusions,state=excluded.state,approver_id=excluded.approver_id,"
                "first_day=excluded.first_day,last_day=excluded.last_day,ver=clean.plans.ver+1 "
                "where clean.plans.site_id=excluded.site_id AND clean.plans.zone_id=excluded.zone_id "
                "AND clean.plans.owner_id=excluded.owner_id returning id",
                (plan.id, site_id, str(plan.id), lower, upper, Jsonb(_cadence_json(plan.cadence)),
                 Jsonb(sorted(value.isoformat() for value in plan.exclusions)), plan.state.value, plan.owner_id,
                 plan.zone_id, plan.first_day, plan.last_day, plan.approver_id),
            ).fetchone()
            if row is None:
                raise CleaningRuleError("không thể chuyển kế hoạch giữa các cơ sở, vùng hoặc người lập")

    @staticmethod
    def _order_select() -> str:
        return (
            "select o.id,o.site_id,zv.zone_id,o.source,o.state,o.start_at,o.due_at,o.maker_id,o.plan_id,"
            "o.required_evidence,o.pending_receiver_id,o.ver,o.occurrence_id,o.inspection_id,o.inspected_by "
            "from clean.orders o join org.zone_versions zv ON zv.site_id=o.site_id AND zv.id=o.zone_ver_id"
        )

    @staticmethod
    def _orders(conn: Connection, rows) -> list[Order]:
        row_list = list(rows)
        if not row_list:
            return []
        ids = [row[0] for row in row_list]
        people: dict[tuple[UUID, str], set[UUID]] = {}
        site_id = row_list[0][1]
        for order_id, user_id, role in conn.execute(
            "select order_id,user_id,role from clean.order_people where site_id=%s and order_id=any(%s) "
            "order by insert_seq", (site_id, ids),
        ):
            people.setdefault((order_id, role), set()).add(user_id)
        return [Order(
            row[0], row[1], row[2], "adhoc" if row[3] == "manual" else row[3],
            OrderState.NEW if row[4] == "open" else OrderState(row[4]), row[5], row[6], row[7], row[8],
            frozenset(people.get((row[0], "assignee"), set())),
            frozenset(people.get((row[0], "worker"), set())), row[9], row[10], row[11], row[12], row[13], row[14],
        ) for row in row_list]

    def get_order(self, site_id: UUID, order_id: UUID) -> Order | None:
        with self._connection() as conn:
            row = conn.execute(self._order_select() + " where o.site_id=%s and o.id=%s", (site_id, order_id)).fetchone()
            values = self._orders(conn, [row]) if row else []
        return values[0] if values else None

    def get_order_for_update(self, site_id: UUID, order_id: UUID) -> Order | None:
        with self._connection() as conn:
            row = conn.execute(self._order_select() + " where o.site_id=%s and o.id=%s for update of o",
                               (site_id, order_id)).fetchone()
            values = self._orders(conn, [row]) if row else []
        return values[0] if values else None

    def list_orders(self, site_id: UUID) -> list[Order]:
        with self._connection() as conn:
            rows = conn.execute(self._order_select() + " where o.site_id=%s order by o.insert_seq", (site_id,))
            return self._orders(conn, rows)

    def find_order_by_slot(self, site_id: UUID, plan_id: UUID, start_at: datetime) -> Order | None:
        with self._connection() as conn:
            row = conn.execute(self._order_select() +
                               " where o.site_id=%s and o.plan_id=%s and o.start_at=%s",
                               (site_id, plan_id, start_at)).fetchone()
            values = self._orders(conn, [row]) if row else []
        return values[0] if values else None

    def _zone_ver_id(self, conn: Connection, site_id: UUID, zone_id: UUID, start_at: datetime) -> UUID:
        row = conn.execute(
            "select id from org.zone_versions where site_id=%s and zone_id=%s and valid @> %s "
            "order by insert_seq limit 1", (site_id, zone_id, start_at),
        ).fetchone()
        if row is None:
            raise CleaningRuleError("vùng không có phiên bản hiệu lực tại thời điểm bắt đầu phiếu")
        return row[0]

    def _insert_order(self, conn: Connection, site_id: UUID, order: Order, conflict_sql: str) -> bool:
        if site_id != order.site_id:
            raise CleaningRuleError("phiếu không thuộc cơ sở hiện tại")
        zone_version_id = self._zone_ver_id(conn, site_id, order.zone_id, order.start_at)
        sql = (
            "insert into clean.orders(id,site_id,code,slot_id,occurrence_id,zone_ver_id,source,priority,due_at,state,"
            "maker_id,start_at,plan_id,pending_receiver_id,required_evidence,inspection_id,inspected_by,ver) "
            "values (%s,%s,%s,NULL,%s,%s,%s,1,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) " + conflict_sql + " returning id"
        )
        row = conn.execute(sql, (
            order.id, site_id, str(order.id), order.occurrence_id, zone_version_id, order.source,
            order.due_at, order.state.value, order.created_by, order.start_at, order.plan_id,
            order.pending_receiver, order.required_evidence, order.inspection_id, order.inspected_by, order.ver,
        )).fetchone()
        if row is None:
            return False
        self._replace_people(conn, site_id, order)
        return True

    @staticmethod
    def _replace_people(conn: Connection, site_id: UUID, order: Order) -> None:
        conn.execute("delete from clean.order_people where site_id=%s and order_id=%s", (site_id, order.id))
        values = [(site_id, order.id, user_id, "assignee") for user_id in sorted(order.assignees, key=str)]
        values.extend((site_id, order.id, user_id, "worker") for user_id in sorted(order.workers, key=str))
        if values:
            conn.cursor().executemany(
                "insert into clean.order_people(site_id,order_id,user_id,role) values (%s,%s,%s,%s)", values,
            )

    def insert_order_for_slot(self, site_id: UUID, order: Order) -> bool:
        if order.plan_id is None:
            raise CleaningRuleError("phiếu theo lịch cần có kế hoạch")
        with self._connection(write=True) as conn:
            return self._insert_order(
                conn, site_id, order,
                "on conflict(site_id,plan_id,start_at) where plan_id is not null do nothing",
            )

    def insert_order_for_occurrence(self, site_id: UUID, order: Order) -> bool:
        if order.occurrence_id is None:
            raise CleaningRuleError("phiếu nghĩa vụ cần có lần đến hạn")
        with self._connection(write=True) as conn:
            return self._insert_order(
                conn, site_id, order,
                "on conflict(site_id,occurrence_id) where occurrence_id is not null do nothing",
            )

    def insert_order_unplanned(self, site_id: UUID, order: Order) -> bool:
        if order.plan_id is not None or order.occurrence_id is not None:
            raise CleaningRuleError("phiếu ngoài lịch không được gắn kế hoạch hoặc nghĩa vụ")
        with self._connection(write=True) as conn:
            return self._insert_order(conn, site_id, order, "on conflict do nothing")

    def put_order(self, site_id: UUID, order: Order) -> None:
        if site_id != order.site_id:
            raise CleaningRuleError("phiếu không thuộc cơ sở hiện tại")
        with self._connection(write=True) as conn:
            existing = conn.execute(
                "select site_id,plan_id,occurrence_id,zone_ver_id,inspection_id,source,maker_id,start_at "
                "from clean.orders where id=%s for update",
                (order.id,),
            ).fetchone()
            if existing is not None:
                if existing[0] != site_id:
                    raise CleaningRuleError("không thể chuyển phiếu giữa các cơ sở")
                if existing[1] != order.plan_id or existing[2] != order.occurrence_id:
                    raise CleaningRuleError("không thể thay khóa kế hoạch hoặc nghĩa vụ của phiếu")
                stored_source = "adhoc" if existing[5] == "manual" else existing[5]
                if stored_source != order.source or existing[6] != order.created_by or existing[7] != order.start_at:
                    raise CleaningRuleError("không thể đổi nguồn, người tạo hoặc giờ bắt đầu của phiếu")
                zone_version_id = existing[3]
            else:
                zone_version_id = self._zone_ver_id(conn, site_id, order.zone_id, order.start_at)
            if order.inspection_id is not None and order.inspection_id != (existing[4] if existing else None):
                attempt = conn.execute(
                    "select coalesce(max(attempt),0)+1 from clean.inspections where site_id=%s and order_id=%s",
                    (site_id, order.id),
                ).fetchone()[0]
                verdict = "accepted" if order.state == OrderState.CLOSED else "rework"
                conn.execute(
                    "insert into clean.inspections(id,site_id,order_id,attempt,inspector_id,verdict,checklist,at) "
                    "values (%s,%s,%s,%s,%s,%s,%s,%s)",
                    (order.inspection_id, site_id, order.id, attempt, order.inspected_by, verdict,
                     Jsonb({}), datetime.now(timezone.utc)),
                )
            row = conn.execute(
                "insert into clean.orders(id,site_id,code,slot_id,occurrence_id,zone_ver_id,source,priority,due_at,"
                "state,maker_id,start_at,plan_id,pending_receiver_id,required_evidence,inspection_id,inspected_by,ver) "
                "values (%s,%s,%s,NULL,%s,%s,%s,1,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                "on conflict(id) do update set due_at=excluded.due_at,state=excluded.state,"
                "pending_receiver_id=excluded.pending_receiver_id,required_evidence=excluded.required_evidence,"
                "inspection_id=excluded.inspection_id,inspected_by=excluded.inspected_by,ver=excluded.ver "
                "where clean.orders.site_id=excluded.site_id AND clean.orders.plan_id IS NOT DISTINCT FROM excluded.plan_id "
                "AND clean.orders.occurrence_id IS NOT DISTINCT FROM excluded.occurrence_id "
                "AND clean.orders.zone_ver_id=excluded.zone_ver_id AND clean.orders.source=excluded.source "
                "AND clean.orders.maker_id=excluded.maker_id AND clean.orders.start_at=excluded.start_at returning id",
                (order.id, site_id, str(order.id), order.occurrence_id, zone_version_id, order.source,
                 order.due_at, order.state.value, order.created_by, order.start_at, order.plan_id,
                 order.pending_receiver, order.required_evidence, order.inspection_id, order.inspected_by, order.ver),
            ).fetchone()
            if row is None:
                raise CleaningRuleError("không thể chuyển phiếu giữa các cơ sở hoặc thay khóa liên kết")
            self._replace_people(conn, site_id, order)

    def delete_order(self, site_id: UUID, order_id: UUID) -> bool:
        with self._connection(write=True) as conn:
            row = conn.execute(
                "delete from clean.orders o where o.site_id=%s and o.id=%s and o.occurrence_id is not null "
                "and o.state='new' and o.pending_receiver_id is null "
                "and not exists(select 1 from clean.items i where i.site_id=o.site_id and i.order_id=o.id) "
                "and not exists(select 1 from clean.order_people p where p.site_id=o.site_id and p.order_id=o.id) "
                "returning o.id", (site_id, order_id),
            ).fetchone()
        return row is not None

    def list_orders_for_occurrences(self, site_id: UUID, occurrence_ids: list[UUID]) -> list[Order]:
        if not occurrence_ids:
            return []
        with self._connection() as conn:
            rows = conn.execute(
                self._order_select() + " where o.site_id=%s and o.occurrence_id=any(%s) order by o.insert_seq",
                (site_id, occurrence_ids),
            )
            return self._orders(conn, rows)

    def list_items(self, site_id: UUID, order_id: UUID) -> list[Item]:
        with self._connection() as conn:
            rows = conn.execute(
                "select i.id,i.order_id,i.mandatory,i.progress,i.ver,i.rework_open,i.evidence_count "
                "from clean.items i join clean.orders o ON o.site_id=i.site_id AND o.id=i.order_id "
                "where i.site_id=%s and i.order_id=%s order by i.insert_seq", (site_id, order_id),
            )
            return [Item(*row) for row in rows]

    def get_item_for_update(self, site_id: UUID, order_id: UUID, item_id: UUID) -> Item | None:
        with self._connection() as conn:
            row = conn.execute(
                "select i.id,i.order_id,i.mandatory,i.progress,i.ver,i.rework_open,i.evidence_count "
                "from clean.items i join clean.orders o ON o.site_id=i.site_id AND o.id=i.order_id "
                "where i.site_id=%s and i.order_id=%s and i.id=%s for update of i", (site_id, order_id, item_id),
            ).fetchone()
        return Item(*row) if row else None

    def put_item(self, site_id: UUID, item: Item) -> None:
        with self._connection(write=True) as conn:
            row = conn.execute(
                "insert into clean.items(id,site_id,order_id,service_id,mandatory,qty,unit,state,progress,rework_open,"
                "evidence_count,ver) values (%s,%s,%s,NULL,%s,1,'task',%s,%s,%s,%s,%s) "
                "on conflict(id) do update set mandatory=excluded.mandatory,state=excluded.state,progress=excluded.progress,"
                "rework_open=excluded.rework_open,evidence_count=excluded.evidence_count,ver=excluded.ver "
                "where clean.items.site_id=excluded.site_id AND clean.items.order_id=excluded.order_id returning id",
                (item.id, site_id, item.order_id, item.mandatory,
                 "rework" if item.rework_open else "done" if item.progress == 1 else "open",
                 item.progress, item.rework_open, item.evidence_count, item.ver),
            ).fetchone()
            if row is None:
                raise CleaningRuleError("phần việc không thuộc phiếu hoặc cơ sở hiện tại")

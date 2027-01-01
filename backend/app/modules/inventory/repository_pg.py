"""PostgreSQL inventory repository for the ``stock`` schema."""

from __future__ import annotations

from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime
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
    ForeignKeyViolation,
    InvalidTextRepresentation,
    NotNullViolation,
    OperationalError,
    SerializationFailure,
    UniqueViolation,
)
from psycopg.types.json import Jsonb

from app.core.pg import (
    DatabaseConflictError,
    DatabaseConstraintError,
    DatabaseReferenceError,
    DatabaseUnavailableError,
)
from .domain import (
    Balance,
    Consumption,
    Conversion,
    Count,
    CountState,
    DocumentKind,
    DocumentLine,
    DocumentState,
    InventoryConflictError,
    InventoryRuleError,
    Lot,
    Material,
    Replenishment,
    StockDocument,
    Transfer,
    Warehouse,
)
from .service import InventoryUnavailableError


_DOCUMENT_COLUMNS = (
    "id, site_id, warehouse_id, code, kind, state, actor_id, recipient_id, team_id, robot_id, "
    "machine_type, posted_at, transfer_id"
)


def _check_numeric_18_4(value: Decimal, label: str) -> None:
    maximum = Decimal("99999999999999.9999")
    try:
        valid_scale = value == value.quantize(Decimal("0.0001"))
    except Exception:
        valid_scale = False
    if not value.is_finite() or abs(value) > maximum or not valid_scale:
        raise InventoryRuleError(f"{label} không biểu diễn được chính xác trong numeric(18,4)")


class PgInventoryRepository:
    """Maps the reviewed inventory domain to PostgreSQL rows.

    ``connect`` follows the same callable context-manager contract as
    :class:`app.core.auth_pg.PgAuthRepository`. Supplying ``PgConnectionFactory``
    enables a transaction to reuse one connection across every repository call.
    """

    def __init__(self, connect):
        self._connect = connect
        self._active: ContextVar[Connection | None] = ContextVar(f"inventory_pg_{id(self)}", default=None)

    @contextmanager
    def _connection(self) -> Iterator[Connection]:
        active = self._active.get()
        if active is not None:
            try:
                with active.transaction():
                    yield active
            except (DatabaseConflictError, DatabaseReferenceError, DatabaseConstraintError,
                    DatabaseUnavailableError) as error:
                self._raise_business_error(error)
            except (UniqueViolation, ForeignKeyViolation, CheckViolation, NotNullViolation,
                    InvalidTextRepresentation, DataError, DeadlockDetected, SerializationFailure,
                    OperationalError) as error:
                self._raise_business_error(error)
            return
        try:
            with self._connect() as conn:
                with conn.transaction():
                    yield conn
        except (DatabaseConflictError, DatabaseReferenceError, DatabaseConstraintError) as error:
            self._raise_business_error(error)
        except (UniqueViolation, ForeignKeyViolation, CheckViolation) as error:
            self._raise_business_error(error)

    @contextmanager
    def transaction(self):
        """Run all nested repository calls on one READ COMMITTED transaction."""
        factory_transaction = getattr(self._connect, "transaction", None)
        if callable(factory_transaction):
            try:
                with factory_transaction():
                    yield
            except (DatabaseConflictError, DatabaseReferenceError, DatabaseConstraintError,
                    DatabaseUnavailableError, UniqueViolation, ForeignKeyViolation, CheckViolation,
                    NotNullViolation, InvalidTextRepresentation, DataError, DeadlockDetected,
                    SerializationFailure, OperationalError) as error:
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
                SerializationFailure, OperationalError) as error:
            self._raise_business_error(error)

    @staticmethod
    def _raise_business_error(error: Exception) -> None:
        if isinstance(error, InventoryUnavailableError):
            raise error
        if isinstance(error, (DatabaseUnavailableError, DeadlockDetected, SerializationFailure, OperationalError)):
            raise InventoryUnavailableError(retryable=isinstance(error, (DeadlockDetected, SerializationFailure))
                                              or isinstance(error, DatabaseUnavailableError) and error.retryable) from None
        if isinstance(error, (DatabaseConflictError, UniqueViolation)):
            raise InventoryConflictError("dữ liệu vật tư đã tồn tại hoặc xung đột với bản ghi khác") from None
        if isinstance(error, (DatabaseReferenceError, ForeignKeyViolation)):
            raise InventoryRuleError("tham chiếu kho, vật tư hoặc người dùng không hợp lệ") from None
        if isinstance(error, (DatabaseConstraintError, CheckViolation, NotNullViolation,
                              InvalidTextRepresentation, DataError)):
            raise InventoryRuleError("dữ liệu vật tư không đáp ứng ràng buộc nghiệp vụ") from None
        raise error

    @staticmethod
    def _lock(conn: Connection, key: str) -> None:
        lock_id = int.from_bytes(sha256(key.encode("utf-8")).digest()[:8], "big", signed=True)
        conn.execute("select pg_advisory_xact_lock(%s)", (lock_id,))

    def list_balances(self, site_id: UUID, warehouse_id: UUID | None = None) -> list[Balance]:
        sql = "select site_id, warehouse_id, lot_id, on_hand, reserved, minimum, ver from stock.balances where site_id = %s"
        params: tuple = (site_id,)
        if warehouse_id is not None:
            sql += " and warehouse_id = %s"
            params += (warehouse_id,)
        sql += " order by warehouse_id, lot_id"
        with self._connection() as conn:
            return [Balance(site, warehouse, lot, on_hand, reserved, minimum, version)
                    for site, warehouse, lot, on_hand, reserved, minimum, version in conn.execute(sql, params)]

    def get_balance(self, site_id: UUID, warehouse_id: UUID, lot_id: UUID) -> Balance | None:
        with self._connection() as conn:
            row = conn.execute(
                "select site_id, warehouse_id, lot_id, on_hand, reserved, minimum, ver from stock.balances "
                "where site_id = %s and warehouse_id = %s and lot_id = %s",
                (site_id, warehouse_id, lot_id),
            ).fetchone()
        return Balance(*row[:3], row[3], row[4], row[5], row[6]) if row else None

    def get_balance_for_update(self, site_id: UUID, warehouse_id: UUID, lot_id: UUID) -> Balance | None:
        with self._connection() as conn:
            self._lock(conn, f"balance:{site_id}:{warehouse_id}:{lot_id}")
            row = conn.execute(
                "select site_id, warehouse_id, lot_id, on_hand, reserved, minimum, ver from stock.balances "
                "where site_id = %s and warehouse_id = %s and lot_id = %s for update",
                (site_id, warehouse_id, lot_id),
            ).fetchone()
        return Balance(*row[:3], row[3], row[4], row[5], row[6]) if row else None

    def put_balance(self, balance: Balance) -> None:
        for value, label in ((balance.on_hand, "tồn kho"), (balance.reserved, "lượng giữ chỗ"),
                             (balance.minimum, "mức tồn tối thiểu")):
            _check_numeric_18_4(value, label)
        with self._connection() as conn:
            self._lock(conn, f"balance:{balance.site_id}:{balance.warehouse_id}:{balance.lot_id}")
            row = conn.execute(
                "insert into stock.balances(site_id, warehouse_id, lot_id, on_hand, reserved, minimum, ver) "
                "values (%s,%s,%s,%s,%s,%s,%s) "
                "on conflict (warehouse_id, lot_id) do update set on_hand = excluded.on_hand, "
                "reserved = excluded.reserved, minimum = excluded.minimum, ver = excluded.ver "
                "where stock.balances.site_id = excluded.site_id returning id",
                (balance.site_id, balance.warehouse_id, balance.lot_id, balance.on_hand,
                 balance.reserved, balance.minimum, balance.version),
            ).fetchone()
        if row is None:
            raise InventoryRuleError("kho và lô không thuộc cùng cơ sở")

    def get_minimum(self, site_id: UUID, warehouse_id: UUID, material_id: UUID) -> Decimal | None:
        with self._connection() as conn:
            row = conn.execute(
                "select minimum from stock.minimums where site_id = %s and warehouse_id = %s and material_id = %s",
                (site_id, warehouse_id, material_id),
            ).fetchone()
        return row[0] if row else None

    def list_minimums(self, site_id: UUID, warehouse_id: UUID | None = None) -> list[tuple[UUID, UUID, Decimal]]:
        sql = "select warehouse_id, material_id, minimum from stock.minimums where site_id = %s"
        params: tuple = (site_id,)
        if warehouse_id is not None:
            sql += " and warehouse_id = %s"
            params += (warehouse_id,)
        sql += " order by warehouse_id, material_id"
        with self._connection() as conn:
            return list(conn.execute(sql, params))

    def put_minimum(self, site_id: UUID, warehouse_id: UUID, material_id: UUID, minimum: Decimal) -> None:
        _check_numeric_18_4(minimum, "mức tồn tối thiểu")
        with self._connection() as conn:
            valid_scope = conn.execute(
                "select 1 from stock.warehouses w join org.sites s on s.id = w.site_id "
                "join org.site_groups g on g.id = s.group_id join stock.materials m on m.org_id = g.org_id "
                "where w.site_id = %s and w.id = %s and m.id = %s",
                (site_id, warehouse_id, material_id),
            ).fetchone()
            if valid_scope is None:
                raise InventoryRuleError("kho và vật tư không thuộc cơ sở")
            conn.execute(
                "insert into stock.minimums(site_id, warehouse_id, material_id, minimum) values (%s,%s,%s,%s) "
                "on conflict (site_id, warehouse_id, material_id) do update "
                "set minimum = excluded.minimum, ver = stock.minimums.ver + 1",
                (site_id, warehouse_id, material_id, minimum),
            )

    def get_warehouse(self, site_id: UUID, warehouse_id: UUID) -> Warehouse | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id, site_id, code, name from stock.warehouses where site_id = %s and id = %s",
                (site_id, warehouse_id),
            ).fetchone()
        return Warehouse(*row) if row else None

    def list_warehouses(self, site_id: UUID) -> list[Warehouse]:
        with self._connection() as conn:
            rows = conn.execute("select id, site_id, code, name from stock.warehouses where site_id = %s order by code, id", (site_id,))
            return [Warehouse(*row) for row in rows]

    def put_warehouse(self, warehouse: Warehouse) -> None:
        with self._connection() as conn:
            row = conn.execute(
                "insert into stock.warehouses(id, site_id, code, name) values (%s,%s,%s,%s) "
                "on conflict (id) do update set code = excluded.code, name = excluded.name "
                "where stock.warehouses.site_id = excluded.site_id returning id",
                (warehouse.id, warehouse.site_id, warehouse.code, warehouse.name),
            ).fetchone()
        if row is None:
            raise InventoryRuleError("không thể chuyển kho giữa các cơ sở")

    def get_material(self, site_id: UUID, material_id: UUID) -> Material | None:
        with self._connection() as conn:
            row = conn.execute(
                "select m.id, m.org_id, m.code, m.name, m.base_unit, m.compatible from stock.materials m "
                "join org.sites s on s.id = %s join org.site_groups g on g.id = s.group_id and g.org_id = m.org_id "
                "where m.id = %s",
                (site_id, material_id),
            ).fetchone()
        return Material(*row[:5], frozenset(row[5] or ())) if row else None

    def get_material_by_code(self, org_id: UUID, code: str) -> Material | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id, org_id, code, name, base_unit, compatible from stock.materials where org_id = %s and code = %s",
                (org_id, code),
            ).fetchone()
        return Material(*row[:5], frozenset(row[5] or ())) if row else None

    def put_material(self, org_id: UUID, material: Material) -> None:
        if material.org_id != org_id:
            raise InventoryRuleError("không thể chuyển vật tư giữa các tổ chức")
        with self._connection() as conn:
            row = conn.execute(
                "insert into stock.materials(id, org_id, code, name, base_unit, compatible) "
                "values (%s,%s,%s,%s,%s,%s) on conflict (id) do update set "
                "code = excluded.code, name = excluded.name, base_unit = excluded.base_unit, "
                "compatible = excluded.compatible where stock.materials.org_id = excluded.org_id returning id",
                (material.id, org_id, material.code, material.name, material.base_unit,
                 Jsonb(sorted(material.compatible))),
            ).fetchone()
        if row is None:
            raise InventoryRuleError("không thể chuyển vật tư giữa các tổ chức")

    def get_lot(self, site_id: UUID, lot_id: UUID) -> Lot | None:
        with self._connection() as conn:
            row = conn.execute(
                "select l.id, l.material_id, l.code, l.expires_on from stock.lots l "
                "join stock.materials m on m.id = l.material_id "
                "join org.sites s on s.id = %s join org.site_groups g on g.id = s.group_id and g.org_id = m.org_id "
                "where l.id = %s",
                (site_id, lot_id),
            ).fetchone()
        return Lot(*row) if row else None

    def list_lots(self, site_id: UUID, material_id: UUID) -> list[Lot]:
        with self._connection() as conn:
            return [Lot(*row) for row in conn.execute(
                "select l.id, l.material_id, l.code, l.expires_on from stock.lots l "
                "join stock.materials m on m.id = l.material_id "
                "join org.sites s on s.id = %s join org.site_groups g on g.id = s.group_id and g.org_id = m.org_id "
                "where l.material_id = %s order by l.code, l.id",
                (site_id, material_id),
            )]

    def put_lot(self, site_id: UUID, lot: Lot) -> None:
        with self._connection() as conn:
            valid_material = conn.execute(
                "select 1 from stock.materials m join org.sites s on s.id = %s "
                "join org.site_groups g on g.id = s.group_id and g.org_id = m.org_id where m.id = %s",
                (site_id, lot.material_id),
            ).fetchone()
            if valid_material is None:
                raise InventoryRuleError("vật tư không thuộc tổ chức của cơ sở")
            row = conn.execute(
                "insert into stock.lots(id, material_id, code, expires_on) values (%s,%s,%s,%s) "
                "on conflict (id) do update set code = excluded.code, expires_on = excluded.expires_on "
                "where stock.lots.material_id = excluded.material_id returning id",
                (lot.id, lot.material_id, lot.code, lot.expires_on),
            ).fetchone()
        if row is None:
            raise InventoryRuleError("không thể chuyển lô sang vật tư khác")

    def list_conversions(self, site_id: UUID, material_id: UUID, pack: str) -> list[Conversion]:
        with self._connection() as conn:
            rows = conn.execute(
                "select c.id, c.material_id, c.pack, c.factor, lower(c.valid), upper(c.valid) "
                "from stock.conversions c join stock.materials m on m.id = c.material_id "
                "join org.sites s on s.id = %s join org.site_groups g on g.id = s.group_id and g.org_id = m.org_id "
                "where c.material_id = %s and c.pack = %s order by lower(c.valid), c.id",
                (site_id, material_id, pack),
            )
            return [Conversion(*row) for row in rows]

    def put_conversion(self, site_id: UUID, conversion: Conversion) -> None:
        _check_numeric_18_4(conversion.factor, "hệ số quy đổi")
        with self.transaction():
            with self._connection() as conn:
                valid_material = conn.execute(
                    "select 1 from stock.materials m join org.sites s on s.id = %s "
                    "join org.site_groups g on g.id = s.group_id and g.org_id = m.org_id where m.id = %s",
                    (site_id, conversion.material_id),
                ).fetchone()
                if valid_material is None:
                    raise InventoryRuleError("vật tư không thuộc tổ chức của cơ sở")
                self._lock(conn, f"conversion:{conversion.material_id}:{conversion.pack}")
                overlap = conn.execute(
                    "select id from stock.conversions where material_id = %s and pack = %s and id <> %s "
                    "and valid && tstzrange(%s,%s,'[)') limit 1",
                    (conversion.material_id, conversion.pack, conversion.id, conversion.valid_from, conversion.valid_to),
                ).fetchone()
                if overlap:
                    raise InventoryConflictError("kỳ áp dụng quy đổi bị trùng")
                row = conn.execute(
                    "insert into stock.conversions(id, material_id, pack, factor, valid) "
                    "values (%s,%s,%s,%s,tstzrange(%s,%s,'[)')) on conflict (id) do update set "
                    "pack = excluded.pack, factor = excluded.factor, valid = excluded.valid "
                    "where stock.conversions.material_id = excluded.material_id returning id",
                    (conversion.id, conversion.material_id, conversion.pack, conversion.factor,
                     conversion.valid_from, conversion.valid_to),
                ).fetchone()
                if row is None:
                    raise InventoryRuleError("không thể chuyển quy đổi sang vật tư khác")

    def get_document(self, site_id: UUID, document_id: UUID) -> StockDocument | None:
        return self._get_document(site_id, document_id, for_update=False)

    def get_document_for_update(self, site_id: UUID, document_id: UUID) -> StockDocument | None:
        return self._get_document(site_id, document_id, for_update=True)

    def _get_document(self, site_id: UUID, document_id: UUID, *, for_update: bool) -> StockDocument | None:
        with self._connection() as conn:
            lock = " for update" if for_update else ""
            row = conn.execute(
                f"select {_DOCUMENT_COLUMNS} from stock.documents where site_id = %s and id = %s{lock}",
                (site_id, document_id),
            ).fetchone()
            if row is None:
                return None
            lines = self._lines(conn, site_id, [document_id])
        return self._document(row, lines.get(document_id, ()))

    def list_documents(self, site_id: UUID) -> list[StockDocument]:
        with self._connection() as conn:
            rows = list(conn.execute(
                f"select {_DOCUMENT_COLUMNS} from stock.documents where site_id = %s order by insert_seq",
                (site_id,),
            ))
            lines = self._lines(conn, site_id, [row[0] for row in rows])
        return [self._document(row, lines.get(row[0], ())) for row in rows]

    def get_document_by_code(self, site_id: UUID, code: str) -> StockDocument | None:
        with self._connection() as conn:
            row = conn.execute(
                f"select {_DOCUMENT_COLUMNS} from stock.documents where site_id = %s and code = %s",
                (site_id, code),
            ).fetchone()
            if row is None:
                return None
            lines = self._lines(conn, site_id, [row[0]])
        return self._document(row, lines.get(row[0], ()))

    @staticmethod
    def _lines(conn: Connection, site_id: UUID, document_ids: list[UUID]) -> dict[UUID, tuple[DocumentLine, ...]]:
        grouped: dict[UUID, list[DocumentLine]] = defaultdict(list)
        if document_ids:
            rows = conn.execute(
                "select document_id, id, lot_id, qty, factor, base_qty, original_id from stock.lines "
                "where site_id = %s and document_id = any(%s) order by insert_seq",
                (site_id, document_ids),
            )
            for document_id, line_id, lot_id, quantity, factor, base_quantity, original_id in rows:
                grouped[document_id].append(DocumentLine(line_id, lot_id, quantity, factor, base_quantity, original_id))
        return {document_id: tuple(items) for document_id, items in grouped.items()}

    @staticmethod
    def _document(row, lines) -> StockDocument:
        (document_id, site_id, warehouse_id, code, kind, state, actor_id, recipient_id, team_id, robot_id,
         machine_type, posted_at, transfer_id) = row
        return StockDocument(document_id, site_id, warehouse_id, code, DocumentKind(kind), DocumentState(state),
                             actor_id, tuple(lines), recipient_id, team_id, robot_id, machine_type, posted_at, transfer_id)

    def put_document(self, document: StockDocument) -> None:
        with self._connection() as conn:
            valid_warehouse = conn.execute(
                "select 1 from stock.warehouses where site_id = %s and id = %s",
                (document.site_id, document.warehouse_id),
            ).fetchone()
            if valid_warehouse is None:
                raise InventoryRuleError("kho chứng từ không thuộc cơ sở")
            for line in document.lines:
                valid_lot = conn.execute(
                    "select 1 from stock.lots l join stock.materials m on m.id = l.material_id "
                    "join org.sites s on s.id = %s join org.site_groups g on g.id = s.group_id and g.org_id = m.org_id "
                    "where l.id = %s",
                    (document.site_id, line.lot_id),
                ).fetchone()
                if valid_lot is None:
                    raise InventoryRuleError("lô chứng từ không thuộc cơ sở")
            row = conn.execute(
                "insert into stock.documents(id, site_id, warehouse_id, code, kind, state, actor_id, recipient_id, "
                "team_id, robot_id, machine_type, posted_at, transfer_id) values "
                "(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict (id) do update set "
                "warehouse_id = excluded.warehouse_id, code = excluded.code, kind = excluded.kind, "
                "state = excluded.state, actor_id = excluded.actor_id, recipient_id = excluded.recipient_id, "
                "team_id = excluded.team_id, robot_id = excluded.robot_id, machine_type = excluded.machine_type, "
                "posted_at = excluded.posted_at, transfer_id = excluded.transfer_id "
                "where stock.documents.site_id = excluded.site_id returning id",
                (document.id, document.site_id, document.warehouse_id, document.code, document.kind.value,
                 document.state.value, document.actor_id, document.recipient_id, document.team_id, document.robot_id,
                 document.machine_type, document.posted_at, document.transfer_id),
            ).fetchone()
            if row is None:
                raise InventoryRuleError("không thể chuyển chứng từ giữa các cơ sở")
            for line in document.lines:
                row = conn.execute(
                    "insert into stock.lines(id, site_id, document_id, lot_id, qty, factor, base_qty, original_id) "
                    "values (%s,%s,%s,%s,%s,%s,%s,%s) on conflict (id) do update set "
                    "document_id = excluded.document_id, lot_id = excluded.lot_id, qty = excluded.qty, "
                    "factor = excluded.factor, base_qty = excluded.base_qty, original_id = excluded.original_id "
                    "where stock.lines.site_id = excluded.site_id returning id",
                    (line.id, document.site_id, document.id, line.lot_id, line.quantity, line.factor,
                     line.base_quantity, line.original_id),
                ).fetchone()
                if row is None:
                    raise InventoryRuleError("không thể chuyển dòng chứng từ giữa các cơ sở")

    def get_transfer(self, site_id: UUID, transfer_id: UUID) -> Transfer | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id, from_wh_id, to_wh_id, lot_id, shipped, received, state, sender_id, "
                "sender_confirmed_by_id, receiver_confirmed_by_id from stock.transfers where site_id = %s and id = %s",
                (site_id, transfer_id),
            ).fetchone()
        return Transfer(*row) if row else None

    def get_transfer_for_update(self, site_id: UUID, transfer_id: UUID) -> Transfer | None:
        with self._connection() as conn:
            self._lock(conn, f"transfer:{transfer_id}")
            row = conn.execute(
                "select id, from_wh_id, to_wh_id, lot_id, shipped, received, state, sender_id, "
                "sender_confirmed_by_id, receiver_confirmed_by_id from stock.transfers "
                "where site_id = %s and id = %s for update",
                (site_id, transfer_id),
            ).fetchone()
        return Transfer(*row) if row else None

    def put_transfer(self, site_id: UUID, transfer: Transfer) -> None:
        _check_numeric_18_4(transfer.shipped, "lượng điều chuyển")
        _check_numeric_18_4(transfer.received, "lượng đã nhận")
        with self._connection() as conn:
            self._lock(conn, f"transfer:{transfer.id}")
            same_site = conn.execute(
                "select 1 from stock.warehouses source join stock.warehouses destination "
                "on destination.site_id = source.site_id and destination.id = %s "
                "join stock.lots l on l.id = %s "
                "join stock.materials m on m.id = l.material_id "
                "join org.sites s on s.id = source.site_id "
                "join org.site_groups g on g.id = s.group_id and g.org_id = m.org_id "
                "where source.site_id = %s and source.id = %s and source.id <> destination.id",
                (transfer.to_warehouse_id, transfer.lot_id, site_id, transfer.from_warehouse_id),
            ).fetchone()
            if same_site is None:
                raise InventoryRuleError("hai kho và lô điều chuyển phải thuộc cùng cơ sở")
            row = conn.execute(
                "insert into stock.transfers(id, site_id, from_wh_id, to_wh_id, lot_id, shipped, received, state, "
                "sender_id, sender_confirmed_by_id, receiver_confirmed_by_id) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                "on conflict (id) do update set received = excluded.received, state = excluded.state, "
                "receiver_confirmed_by_id = excluded.receiver_confirmed_by_id "
                "where stock.transfers.site_id = excluded.site_id "
                "and stock.transfers.from_wh_id = excluded.from_wh_id "
                "and stock.transfers.to_wh_id = excluded.to_wh_id "
                "and stock.transfers.lot_id = excluded.lot_id "
                "and stock.transfers.sender_id is not distinct from excluded.sender_id "
                "and stock.transfers.sender_confirmed_by_id is not distinct from excluded.sender_confirmed_by_id "
                "returning id",
                (transfer.id, site_id, transfer.from_warehouse_id, transfer.to_warehouse_id, transfer.lot_id,
                 transfer.shipped, transfer.received, transfer.state, transfer.sender_id,
                 transfer.sender_confirmed_by_id, transfer.receiver_confirmed_by_id),
            ).fetchone()
        if row is None:
            raise InventoryRuleError("không thể chuyển điều chuyển giữa các cơ sở, kho hoặc lô")

    def list_consumptions(self, site_id: UUID, issue_id: UUID) -> list[Consumption]:
        with self._connection() as conn:
            rows = conn.execute(
                "select id, issue_id, qty, held_qty, returned_qty, source, verified_by_id, at, status "
                "from stock.consumptions where site_id = %s and issue_id = %s order by at, id",
                (site_id, issue_id),
            )
            return [Consumption(*row) for row in rows]

    def put_consumption(self, site_id: UUID, consumption: Consumption) -> None:
        for value, label in ((consumption.used, "lượng đã dùng"), (consumption.held, "lượng còn giữ"),
                             (consumption.returned, "lượng đã trả")):
            if value is not None:
                _check_numeric_18_4(value, label)
        with self._connection() as conn:
            issue_exists = conn.execute(
                "select 1 from stock.documents d join stock.lines l "
                "on l.site_id = d.site_id and l.document_id = d.id "
                "where d.site_id = %s and d.kind = 'issue' and l.id = %s",
                (site_id, consumption.issue_id),
            ).fetchone()
            if issue_exists is None:
                raise InventoryRuleError("dòng cấp phát không tồn tại trong cơ sở")
            row = conn.execute(
                "insert into stock.consumptions(id, site_id, issue_id, qty, held_qty, returned_qty, source, "
                "verified_by_id, at, status) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                "on conflict (id) do update set qty = excluded.qty, "
                "held_qty = excluded.held_qty, returned_qty = excluded.returned_qty, source = excluded.source, "
                "verified_by_id = excluded.verified_by_id, at = excluded.at, status = excluded.status "
                "where stock.consumptions.site_id = excluded.site_id "
                "and stock.consumptions.issue_id = excluded.issue_id returning id",
                (consumption.id, site_id, consumption.issue_id, consumption.used, consumption.held,
                 consumption.returned, consumption.source, consumption.recorded_by, consumption.at, consumption.status),
            ).fetchone()
        if row is None:
            raise InventoryRuleError("không thể chuyển báo cáo tiêu hao giữa các cơ sở")

    def get_count(self, site_id: UUID, count_id: UUID) -> Count | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id, warehouse_id, lot_id, expected, actual, counted_by_id, balance_ver, state, approved_by_id, "
                "before_qty, after_qty, adjustment_id, decision_reason from stock.counts "
                "where site_id = %s and id = %s", (site_id, count_id),
            ).fetchone()
        if row is None:
            return None
        return Count(row[0], row[1], row[2], row[3], row[4], row[5], row[6], CountState(row[7]),
                     row[8], row[9], row[10], row[11], row[12])

    def get_count_for_update(self, site_id: UUID, count_id: UUID) -> Count | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id, warehouse_id, lot_id, expected, actual, counted_by_id, balance_ver, state, approved_by_id, "
                "before_qty, after_qty, adjustment_id, decision_reason from stock.counts "
                "where site_id = %s and id = %s for update", (site_id, count_id),
            ).fetchone()
        if row is None:
            return None
        return Count(row[0], row[1], row[2], row[3], row[4], row[5], row[6], CountState(row[7]),
                     row[8], row[9], row[10], row[11], row[12])

    def list_counts(self, site_id: UUID) -> list[Count]:
        with self._connection() as conn:
            rows = conn.execute(
                "select id, warehouse_id, lot_id, expected, actual, counted_by_id, balance_ver, state, approved_by_id, "
                "before_qty, after_qty, adjustment_id, decision_reason from stock.counts "
                "where site_id = %s order by created_at, id", (site_id,),
            )
            return [Count(row[0], row[1], row[2], row[3], row[4], row[5], row[6], CountState(row[7]),
                          row[8], row[9], row[10], row[11], row[12]) for row in rows]

    def put_count(self, site_id: UUID, count: Count) -> None:
        for value, label in ((count.expected, "tồn sổ kiểm kê"), (count.actual, "số đếm kiểm kê"),
                             (count.before, "tồn trước điều chỉnh"), (count.after, "tồn sau điều chỉnh")):
            if value is not None:
                _check_numeric_18_4(value, label)
        with self._connection() as conn:
            valid_scope = conn.execute(
                "select 1 from stock.warehouses w join stock.lots l on l.id = %s "
                "join stock.materials m on m.id = l.material_id join org.sites s on s.id = w.site_id "
                "join org.site_groups g on g.id = s.group_id and g.org_id = m.org_id "
                "where w.site_id = %s and w.id = %s",
                (count.lot_id, site_id, count.warehouse_id),
            ).fetchone()
            if valid_scope is None:
                raise InventoryRuleError("kho hoặc lô kiểm kê không thuộc cơ sở")
            row = conn.execute(
                "insert into stock.counts(id, site_id, warehouse_id, lot_id, expected, actual, counted_by_id, balance_ver, "
                "state, approved_by_id, before_qty, after_qty, adjustment_id, decision_reason) "
                "values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict (id) do update set "
                "expected = excluded.expected, actual = excluded.actual, balance_ver = excluded.balance_ver, state = excluded.state, "
                "approved_by_id = excluded.approved_by_id, before_qty = excluded.before_qty, "
                "after_qty = excluded.after_qty, adjustment_id = excluded.adjustment_id, "
                "decision_reason = excluded.decision_reason where stock.counts.site_id = excluded.site_id returning id",
                (count.id, site_id, count.warehouse_id, count.lot_id, count.expected, count.actual,
                 count.counted_by, count.balance_version, count.state.value, count.approved_by, count.before,
                 count.after, count.adjustment_id, count.decision_reason),
            ).fetchone()
        if row is None:
            raise InventoryRuleError("không thể chuyển phiếu kiểm kê giữa các cơ sở")

    def list_replenishments(self, site_id: UUID) -> list[Replenishment]:
        with self._connection() as conn:
            rows = conn.execute(
                "select id, site_id, warehouse_id, material_id, qty, maker_id, state from stock.replenishments "
                "where site_id = %s order by created_at, id", (site_id,),
            )
            return [Replenishment(*row) for row in rows]

    def put_replenishment(self, replenishment: Replenishment) -> None:
        _check_numeric_18_4(replenishment.quantity, "lượng đề nghị bổ sung")
        with self._connection() as conn:
            valid_scope = conn.execute(
                "select 1 from stock.warehouses w join org.sites s on s.id = w.site_id "
                "join org.site_groups g on g.id = s.group_id join stock.materials m on m.org_id = g.org_id "
                "where w.site_id = %s and w.id = %s and m.id = %s",
                (replenishment.site_id, replenishment.warehouse_id, replenishment.material_id),
            ).fetchone()
            if valid_scope is None:
                raise InventoryRuleError("kho và vật tư đề nghị không thuộc cơ sở")
            row = conn.execute(
                "insert into stock.replenishments(id, site_id, warehouse_id, material_id, qty, maker_id, state) "
                "values (%s,%s,%s,%s,%s,%s,%s) on conflict (id) do update set qty = excluded.qty, "
                "state = excluded.state where stock.replenishments.site_id = excluded.site_id returning id",
                (replenishment.id, replenishment.site_id, replenishment.warehouse_id, replenishment.material_id,
                 replenishment.quantity, replenishment.maker_id, replenishment.state),
            ).fetchone()
        if row is None:
            raise InventoryRuleError("không thể chuyển đề nghị bổ sung giữa các cơ sở")


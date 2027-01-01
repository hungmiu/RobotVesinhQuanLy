"""Application orchestration for inventory use cases."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from functools import wraps
from typing import Callable
from uuid import UUID, uuid4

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
    apply_document,
    approve_count,
    conversion_windows_overlap,
    convert_quantity,
    receive_transfer,
    record_consumption,
    request_replenishment,
    ship_transfer,
)
from .repository import InventoryRepository


class InventoryNotFoundError(LookupError):
    pass


class InventoryUnavailableError(RuntimeError):
    def __init__(self, message: str = "dịch vụ vật tư tạm thời không khả dụng", *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


@dataclass(frozen=True)
class StockPosition:
    balance: Balance
    material_id: UUID
    warehouse_code: str
    warehouse_name: str
    material_code: str
    material_name: str
    base_unit: str
    lot_code: str
    expires_on: date | None
    low_stock: bool


@dataclass(frozen=True)
class StockMinimum:
    site_id: UUID
    warehouse_id: UUID
    warehouse_code: str
    warehouse_name: str
    material_id: UUID
    material_code: str
    material_name: str
    base_unit: str
    minimum: Decimal
    available: Decimal
    lot_count: int
    low_stock: bool


@dataclass(frozen=True)
class LowStockAlert:
    site_id: UUID
    warehouse_id: UUID
    warehouse_code: str
    warehouse_name: str
    material_id: UUID
    material_code: str
    material_name: str
    base_unit: str
    minimum: Decimal
    available: Decimal
    lot_count: int


def _atomic(method):
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        for attempt in range(2):
            try:
                with self.repository.transaction():
                    return method(self, *args, **kwargs)
            except InventoryUnavailableError as exc:
                if attempt or not exc.retryable:
                    raise
        raise AssertionError("unreachable")
    return wrapped


class InventoryService:
    def __init__(
        self,
        repository: InventoryRepository,
        *,
        robot_machine_type_lookup: Callable[[UUID, UUID], str] | None = None,
    ) -> None:
        self.repository = repository
        # Inject the resources owner's site-scoped lookup. A client cannot supply this value.
        self.robot_machine_type_lookup = robot_machine_type_lookup

    @_atomic
    def add_warehouse(self, warehouse: Warehouse) -> Warehouse:
        if not warehouse.code.strip() or not warehouse.name.strip():
            raise InventoryRuleError("mã và tên kho là bắt buộc")
        if any(w.code == warehouse.code for w in self.repository.list_warehouses(warehouse.site_id)):
            raise InventoryConflictError("mã kho đã tồn tại tại cơ sở")
        self.repository.put_warehouse(warehouse)
        return warehouse

    @_atomic
    def add_material(self, material: Material) -> Material:
        if not material.code.strip() or not material.name.strip() or not material.base_unit.strip():
            raise InventoryRuleError("mã, tên và đơn vị gốc là bắt buộc")
        if self.repository.get_material_by_code(material.org_id, material.code):
            raise InventoryConflictError("mã vật tư đã tồn tại")
        self.repository.put_material(material.org_id, material)
        return material

    def material_org_id(self, site_id: UUID, material_id: UUID) -> UUID:
        return self._material(site_id, material_id).org_id

    def lot_org_id(self, site_id: UUID, lot_id: UUID) -> UUID:
        return self._material(site_id, self._lot(site_id, lot_id).material_id).org_id

    @_atomic
    def add_lot(self, site_id: UUID, lot: Lot) -> Lot:
        material = self._material(site_id, lot.material_id)
        if not lot.code.strip():
            raise InventoryRuleError("mã lô là bắt buộc")
        if any(existing.code == lot.code for existing in self.repository.list_lots(site_id, material.id)):
            raise InventoryConflictError("mã lô đã tồn tại cho vật tư")
        self.repository.put_lot(site_id, lot)
        return lot

    @_atomic
    def add_conversion(self, site_id: UUID, conversion: Conversion) -> Conversion:
        self._material(site_id, conversion.material_id)
        if any(conversion_windows_overlap(existing, conversion)
               for existing in self.repository.list_conversions(site_id, conversion.material_id, conversion.pack)):
            raise InventoryConflictError("kỳ áp dụng quy đổi bị trùng")
        self.repository.put_conversion(site_id, conversion)
        return conversion

    def list_balances(
        self, site_id: UUID, warehouse_id: UUID | None = None, *, today: date | None = None
    ) -> list[StockPosition]:
        today = today or date.today()
        balances = self.repository.list_balances(site_id, warehouse_id)
        grouped: dict[tuple[UUID, UUID], tuple[Decimal, Decimal]] = {}
        for balance in balances:
            lot = self._lot(site_id, balance.lot_id)
            material_id = lot.material_id
            key = (balance.warehouse_id, material_id)
            current_available, current_minimum = grouped.get(key, (Decimal("0"), Decimal("0")))
            minimum = self.repository.get_minimum(site_id, balance.warehouse_id, material_id)
            current_minimum = max(current_minimum, minimum if minimum is not None else balance.minimum)
            available = balance.available if lot.expires_on is None or lot.expires_on >= today else Decimal("0")
            grouped[key] = (current_available + available, current_minimum)
        positions: list[StockPosition] = []
        for balance in balances:
            warehouse = self._warehouse(site_id, balance.warehouse_id)
            lot = self._lot(site_id, balance.lot_id)
            material = self._material(site_id, lot.material_id)
            group_available, minimum = grouped[(balance.warehouse_id, material.id)]
            positions.append(
                    StockPosition(replace(balance, minimum=minimum), material.id,
                              warehouse.code, warehouse.name, material.code, material.name,
                              material.base_unit, lot.code, lot.expires_on,
                              group_available < minimum)
            )
        return positions

    @_atomic
    def set_minimum(
        self, *, site_id: UUID, warehouse_id: UUID, material_id: UUID, minimum: Decimal,
        today: date | None = None,
    ) -> StockMinimum:
        today = today or date.today()
        if minimum < Decimal("0"):
            raise InventoryRuleError("mức tồn tối thiểu không được âm")
        warehouse, material = self._warehouse(site_id, warehouse_id), self._material(site_id, material_id)
        if warehouse.site_id != site_id:
            raise InventoryNotFoundError("không tìm thấy kho trong cơ sở")
        self.repository.put_minimum(site_id, warehouse_id, material_id, minimum)
        balances = self.repository.list_balances(site_id, warehouse_id)
        material_balances = [balance for balance in balances if self._lot(site_id, balance.lot_id).material_id == material_id]
        active_balances = [balance for balance in material_balances
                           if self._lot(site_id, balance.lot_id).expires_on is None
                           or self._lot(site_id, balance.lot_id).expires_on >= today]
        available = sum((balance.available for balance in active_balances), Decimal("0"))
        return StockMinimum(
            site_id, warehouse_id, warehouse.code, warehouse.name, material.id,
            material.code, material.name, material.base_unit,
            minimum, available, len(active_balances), available < minimum,
        )

    def list_low_stock_alerts(
        self, site_id: UUID, warehouse_id: UUID | None = None, *, today: date | None = None
    ) -> list[LowStockAlert]:
        today = today or date.today()
        all_positions = self.list_balances(site_id, warehouse_id, today=today)
        groups: dict[tuple[UUID, UUID], list[StockPosition]] = {}
        legacy_minimums: dict[tuple[UUID, UUID], Decimal] = {}
        for position in all_positions:
            key = (position.balance.warehouse_id, position.material_id)
            legacy_minimums[key] = max(legacy_minimums.get(key, Decimal("0")), position.balance.minimum)
            if position.expires_on is None or position.expires_on >= today:
                groups.setdefault(key, []).append(position)
        configured_minimums = {
            (owner_warehouse, material_id): minimum
            for owner_warehouse, material_id, minimum in self.repository.list_minimums(site_id, warehouse_id)
        }
        alerts: list[LowStockAlert] = []
        for group_warehouse_id, material_id in legacy_minimums.keys() | configured_minimums.keys():
            positions = groups.get((group_warehouse_id, material_id), [])
            minimum = configured_minimums.get(
                (group_warehouse_id, material_id), legacy_minimums.get((group_warehouse_id, material_id), Decimal("0"))
            )
            available = sum((position.balance.available for position in positions), Decimal("0"))
            if available >= minimum:
                continue
            material = self._material(site_id, material_id)
            warehouse = self._warehouse(site_id, group_warehouse_id)
            alerts.append(LowStockAlert(
                site_id, group_warehouse_id, warehouse.code, warehouse.name, material_id,
                material.code, material.name, material.base_unit, minimum, available, len(positions),
            ))
        return alerts

    @_atomic
    def create_document(
        self,
        *,
        site_id: UUID,
        warehouse_id: UUID,
        code: str,
        kind: DocumentKind,
        actor_id: UUID,
        lot_id: UUID,
        quantity: Decimal,
        unit: str,
        recipient_id: UUID | None = None,
        team_id: UUID | None = None,
        robot_id: UUID | None = None,
    ) -> StockDocument:
        warehouse = self._warehouse(site_id, warehouse_id)
        if warehouse.site_id != site_id:
            raise InventoryNotFoundError("không tìm thấy kho trong cơ sở")
        lot = self._lot(site_id, lot_id)
        material = self._material(site_id, lot.material_id)
        conversion = self._conversion_for(site_id, material, unit, datetime.now().astimezone())
        base_quantity = convert_quantity(quantity, conversion.factor)
        machine_type: str | None = None
        if robot_id is not None and self.robot_machine_type_lookup is not None:
            try:
                machine_type = self.robot_machine_type_lookup(site_id, robot_id)
            except LookupError as exc:
                raise InventoryNotFoundError("không tìm thấy robot trong cơ sở") from exc
        if not code.strip():
            raise InventoryRuleError("mã chứng từ là bắt buộc")
        if kind not in {DocumentKind.RECEIPT, DocumentKind.ISSUE}:
            raise InventoryRuleError("chỉ tạo nháp nhập hoặc cấp phát tại đây")
        existing = self.repository.get_document_by_code(site_id, code)
        if existing:
            expected = (existing.warehouse_id, existing.kind, existing.actor_id, len(existing.lines),
                        existing.recipient_id, existing.team_id, existing.robot_id, existing.machine_type)
            requested = (warehouse_id, kind, actor_id, 1, recipient_id, team_id, robot_id, machine_type)
            if expected != requested or existing.lines[0].lot_id != lot_id \
                    or existing.lines[0].quantity != quantity or existing.lines[0].base_quantity != base_quantity:
                raise InventoryConflictError("mã chứng từ đã dùng cho nội dung khác")
            return existing
        document = StockDocument(
            uuid4(), site_id, warehouse_id, code, kind, DocumentState.DRAFT, actor_id,
            (DocumentLine(uuid4(), lot_id, quantity, conversion.factor, base_quantity),),
            recipient_id, team_id, robot_id, machine_type,
        )
        self.repository.put_document(document)
        return document

    @_atomic
    def post_document(self, site_id: UUID, document_id: UUID, *, today: date | None = None) -> StockDocument:
        document = self._document(site_id, document_id, for_update=True)
        if document.state is DocumentState.POSTED:
            return document
        line = document.lines[0]
        lot = self._lot(site_id, line.lot_id)
        material = self._material(site_id, lot.material_id)
        balance = self._balance_for(site_id, document.warehouse_id, lot.id, for_update=True)
        next_balance, posted = apply_document(balance, document, material=material, lot=lot, today=today or date.today())
        self.repository.put_balance(next_balance)
        self.repository.put_document(posted)
        return posted

    def get_document(self, site_id: UUID, document_id: UUID) -> StockDocument:
        return self._document(site_id, document_id)

    @_atomic
    def create_transfer(
        self, site_id: UUID, from_warehouse_id: UUID, to_warehouse_id: UUID, lot_id: UUID,
        quantity: Decimal, *, actor_id: UUID, transfer_id: UUID | None = None,
    ) -> Transfer:
        transfer_id = transfer_id or uuid4()
        existing = self.repository.get_transfer_for_update(site_id, transfer_id)
        if existing is not None:
            source = self._warehouse(site_id, existing.from_warehouse_id)
            destination = self._warehouse(site_id, existing.to_warehouse_id)
            if source.site_id != site_id or destination.site_id != site_id:
                raise InventoryNotFoundError("không tìm thấy điều chuyển trong cơ sở")
            if (existing.from_warehouse_id, existing.to_warehouse_id, existing.lot_id, existing.shipped,
                    existing.sender_id) != (from_warehouse_id, to_warehouse_id, lot_id, quantity, actor_id):
                raise InventoryConflictError("mã điều chuyển đã dùng cho nội dung khác")
            return existing
        source_wh = self._warehouse(site_id, from_warehouse_id)
        destination_wh = self._warehouse(site_id, to_warehouse_id)
        if source_wh.site_id != site_id or destination_wh.site_id != site_id:
            raise InventoryNotFoundError("không tìm thấy kho trong cơ sở")
        if from_warehouse_id == to_warehouse_id:
            raise InventoryRuleError("kho gửi và kho nhận phải khác nhau")
        transfer = Transfer(
            transfer_id, from_warehouse_id, to_warehouse_id, lot_id, quantity,
            sender_id=actor_id, sender_confirmed_by_id=actor_id,
        )
        source = self._balance_for(site_id, from_warehouse_id, lot_id, for_update=True)
        next_source, shipped = ship_transfer(source, transfer)
        self.repository.put_balance(next_source)
        self.repository.put_transfer(site_id, shipped)
        return shipped

    @_atomic
    def receive_transfer(
        self, site_id: UUID, transfer_id: UUID, quantity: Decimal, *, code: str, actor_id: UUID
    ) -> Transfer:
        transfer = self._transfer(site_id, transfer_id, for_update=True)
        from_wh = self._warehouse(site_id, transfer.from_warehouse_id)
        to_wh = self._warehouse(site_id, transfer.to_warehouse_id)
        if from_wh.site_id != site_id or to_wh.site_id != site_id:
            raise InventoryNotFoundError("không tìm thấy điều chuyển trong cơ sở")
        if transfer.sender_id is None:
            raise InventoryConflictError("điều chuyển thiếu người xác nhận gửi")
        if transfer.sender_id == actor_id:
            raise InventoryConflictError("người xác nhận gửi không được tự xác nhận nhận hàng")
        existing = self.repository.get_document_by_code(site_id, code)
        if existing is not None:
            if existing.kind is not DocumentKind.RECEIPT or existing.transfer_id != transfer_id \
                    or existing.warehouse_id != transfer.to_warehouse_id or existing.actor_id != actor_id \
                    or not existing.lines or existing.lines[0].base_quantity != quantity:
                raise InventoryConflictError("mã nhận điều chuyển đã dùng cho nội dung khác")
            return transfer
        destination = self._balance_for(site_id, transfer.to_warehouse_id, transfer.lot_id, for_update=True)
        next_destination, received = receive_transfer(destination, transfer, quantity)
        received = replace(received, receiver_confirmed_by_id=actor_id)
        receipt = StockDocument(
            uuid4(), site_id, transfer.to_warehouse_id, code, DocumentKind.RECEIPT, DocumentState.POSTED,
            actor_id,
            (DocumentLine(uuid4(), transfer.lot_id, quantity, Decimal("1"), quantity),),
            posted_at=datetime.now().astimezone(), transfer_id=transfer.id,
        )
        self.repository.put_balance(next_destination)
        self.repository.put_document(receipt)
        self.repository.put_transfer(site_id, received)
        return received

    def get_transfer_warehouses(self, site_id: UUID, transfer_id: UUID) -> tuple[UUID, UUID]:
        transfer = self._transfer(site_id, transfer_id)
        source = self._warehouse(site_id, transfer.from_warehouse_id)
        destination = self._warehouse(site_id, transfer.to_warehouse_id)
        if source.site_id != site_id or destination.site_id != site_id:
            raise InventoryNotFoundError("không tìm thấy điều chuyển trong cơ sở")
        return transfer.from_warehouse_id, transfer.to_warehouse_id

    @_atomic
    def return_to_stock(
        self, *, site_id: UUID, warehouse_id: UUID, code: str, actor_id: UUID,
        original_line_id: UUID, quantity: Decimal,
    ) -> StockDocument:
        existing = self.repository.get_document_by_code(site_id, code)
        if existing:
            if existing.kind is not DocumentKind.RETURN or existing.warehouse_id != warehouse_id \
                    or existing.actor_id != actor_id or len(existing.lines) != 1 \
                    or existing.lines[0].original_id != original_line_id \
                    or existing.lines[0].base_quantity != quantity:
                raise InventoryConflictError("mã chứng từ đã dùng cho nội dung khác")
            return existing
        original, line = self._issue_line(site_id, original_line_id)
        if original.warehouse_id != warehouse_id:
            raise InventoryRuleError("hàng trả phải về kho đã cấp")
        return_documents = [d for d in self.repository.list_documents(site_id)
                            if d.kind is DocumentKind.RETURN and d.state is DocumentState.POSTED]
        returned = sum((dline.base_quantity for document in return_documents
                        for dline in document.lines if dline.original_id == original_line_id), Decimal("0"))
        records = self.repository.list_consumptions(site_id, original_line_id)
        known_used = sum((c.used or Decimal("0") for c in records), Decimal("0"))
        if known_used + returned + quantity > line.base_quantity:
            raise InventoryRuleError("lượng trả vượt số đã cấp còn có thể hoàn")
        if records:
            latest = max(records, key=lambda consumption: consumption.at)
            if latest.held is None:
                raise InventoryRuleError("lượng còn giữ chưa được xác định")
            returned_after_snapshot = sum((dline.base_quantity for document in return_documents
                                           if document.posted_at is not None and document.posted_at > latest.at
                                           for dline in document.lines if dline.original_id == original_line_id),
                                          Decimal("0"))
            if quantity + returned_after_snapshot > latest.held:
                raise InventoryRuleError("lượng trả vượt số đã cấp còn có thể hoàn")
        document = StockDocument(
            uuid4(), site_id, warehouse_id, code, DocumentKind.RETURN, DocumentState.DRAFT, actor_id,
            (DocumentLine(uuid4(), line.lot_id, quantity, Decimal("1"), quantity, original_line_id),),
        )
        self.repository.put_document(document)
        return self.post_document(site_id, document.id)

    @_atomic
    def record_usage(
        self, *, site_id: UUID, issue_line_id: UUID, used: Decimal | None, held: Decimal | None,
        source: str, recorded_by: UUID,
    ) -> Consumption:
        _, line = self._issue_line(site_id, issue_line_id)
        returned = sum((dline.base_quantity for d in self.repository.list_documents(site_id)
                        if d.kind is DocumentKind.RETURN and d.state is DocumentState.POSTED
                        for dline in d.lines if dline.original_id == issue_line_id), Decimal("0"))
        previous = self.repository.list_consumptions(site_id, issue_line_id)
        row = record_consumption(issue_line_id, issued=line.base_quantity, returned=Decimal("0"),
                                 used=used, held=held, source=source, recorded_by=recorded_by)
        known_total = returned + sum((c.used or Decimal("0") for c in previous), Decimal("0")) \
                      + (used or Decimal("0")) + (held or Decimal("0"))
        if used is None or held is None:
            row = replace(row, returned=returned, status="undetermined")
        else:
            row = replace(
                row, returned=returned,
                status="verified" if known_total == line.base_quantity else "discrepancy",
            )
        self.repository.put_consumption(site_id, row)
        return row

    def issue_warehouse(self, site_id: UUID, issue_line_id: UUID) -> UUID:
        document, _ = self._issue_line(site_id, issue_line_id)
        return document.warehouse_id

    def issue_recipient(self, site_id: UUID, issue_line_id: UUID) -> UUID | None:
        document, _ = self._issue_line(site_id, issue_line_id)
        return document.recipient_id

    def issue_assignment(self, site_id: UUID, issue_line_id: UUID) -> tuple[UUID | None, UUID | None]:
        document, _ = self._issue_line(site_id, issue_line_id)
        return document.team_id, document.robot_id

    @_atomic
    def create_count(self, *, site_id: UUID, warehouse_id: UUID, lot_id: UUID, actual: Decimal, counted_by: UUID) -> Count:
        warehouse = self._warehouse(site_id, warehouse_id)
        if warehouse.site_id != site_id:
            raise InventoryNotFoundError("không tìm thấy kho trong cơ sở")
        self._lot(site_id, lot_id)
        balance = self._balance_for(site_id, warehouse_id, lot_id)
        if actual < 0:
            raise InventoryRuleError("số đếm thực tế không được âm")
        count = Count(uuid4(), warehouse_id, lot_id, balance.on_hand, actual, counted_by, balance.version)
        self.repository.put_count(site_id, count)
        return count

    @_atomic
    def decide_count(
        self, *, site_id: UUID, count_id: UUID, reviewer_id: UUID, approve: bool = True,
        reason: str | None = None,
    ) -> Count:
        count = self._count(site_id, count_id, for_update=True)
        current = self._balance_for(site_id, count.warehouse_id, count.lot_id, for_update=approve)
        if approve and count.state is CountState.PENDING and (
            current.version != count.balance_version or current.on_hand != count.expected
        ):
            stale = replace(count, state=CountState.STALE)
            self.repository.put_count(site_id, stale)
            return stale
        next_balance, decided = approve_count(current, count, reviewer_id, approve=approve, reason=reason)
        if approve:
            if count.difference != Decimal("0"):
                adjustment = StockDocument(
                    uuid4(), site_id, count.warehouse_id, f"ADJ-{count.id.hex[:12]}",
                    DocumentKind.ADJUSTMENT_IN if count.difference > Decimal("0") else DocumentKind.ADJUSTMENT_OUT,
                    DocumentState.POSTED, reviewer_id,
                    (DocumentLine(uuid4(), count.lot_id, abs(count.difference), Decimal("1"), abs(count.difference)),),
                    posted_at=datetime.now().astimezone(),
                )
                self.repository.put_document(adjustment)
                decided = replace(decided, adjustment_id=adjustment.id)
            self.repository.put_balance(next_balance)
        self.repository.put_count(site_id, decided)
        return decided

    def count_warehouse(self, site_id: UUID, count_id: UUID) -> UUID:
        return self._count(site_id, count_id).warehouse_id

    def list_counts(self, site_id: UUID) -> list[Count]:
        return self.repository.list_counts(site_id)

    @_atomic
    def request_replenishment(
        self, *, site_id: UUID, warehouse_id: UUID, material_id: UUID, quantity: Decimal, maker_id: UUID
    ) -> Replenishment:
        warehouse, material = self._warehouse(site_id, warehouse_id), self._material(site_id, material_id)
        if warehouse.site_id != site_id:
            raise InventoryNotFoundError("không tìm thấy kho trong cơ sở")
        proposal = request_replenishment(site_id, warehouse_id, material.id, quantity, maker_id)
        self.repository.put_replenishment(proposal)
        return proposal

    def _conversion_for(self, site_id: UUID, material: Material, unit: str, at: datetime) -> Conversion:
        if unit == material.base_unit:
            return Conversion(uuid4(), material.id, unit, Decimal("1"), at)
        matches = [c for c in self.repository.list_conversions(site_id, material.id, unit)
                   if c.valid_from <= at and (c.valid_to is None or at < c.valid_to)]
        if len(matches) != 1:
            raise InventoryRuleError("không có duy nhất một quy đổi đang hiệu lực cho đơn vị này")
        return matches[0]

    def _warehouse(self, site_id: UUID, warehouse_id: UUID) -> Warehouse:
        value = self.repository.get_warehouse(site_id, warehouse_id)
        if value is None:
            raise InventoryNotFoundError("không tìm thấy kho")
        return value

    def _material(self, site_id: UUID, material_id: UUID) -> Material:
        value = self.repository.get_material(site_id, material_id)
        if value is None:
            raise InventoryNotFoundError("không tìm thấy vật tư")
        return value

    def _lot(self, site_id: UUID, lot_id: UUID) -> Lot:
        value = self.repository.get_lot(site_id, lot_id)
        if value is None:
            raise InventoryNotFoundError("không tìm thấy lô")
        return value

    def _document(self, site_id: UUID, document_id: UUID, *, for_update: bool = False) -> StockDocument:
        getter = self.repository.get_document_for_update if for_update else self.repository.get_document
        value = getter(site_id, document_id)
        if value is None:
            raise InventoryNotFoundError("không tìm thấy chứng từ")
        return value

    def _transfer(self, site_id: UUID, transfer_id: UUID, *, for_update: bool = False) -> Transfer:
        getter = self.repository.get_transfer_for_update if for_update else self.repository.get_transfer
        value = getter(site_id, transfer_id)
        if value is None:
            raise InventoryNotFoundError("không tìm thấy điều chuyển")
        return value

    def _count(self, site_id: UUID, count_id: UUID, *, for_update: bool = False) -> Count:
        getter = self.repository.get_count_for_update if for_update else self.repository.get_count
        value = getter(site_id, count_id)
        if value is None:
            raise InventoryNotFoundError("không tìm thấy phiếu kiểm kê")
        return value

    def _balance_for(
        self, site_id: UUID, warehouse_id: UUID, lot_id: UUID, *, for_update: bool = False
    ) -> Balance:
        getter = self.repository.get_balance_for_update if for_update else self.repository.get_balance
        current = getter(site_id, warehouse_id, lot_id)
        if current is not None:
            return current
        material_id = self._lot(site_id, lot_id).material_id
        configured = self.repository.get_minimum(site_id, warehouse_id, material_id)
        minimum = configured if configured is not None else max(
            (balance.minimum for balance in self.repository.list_balances(site_id, warehouse_id)
             if self._lot(site_id, balance.lot_id).material_id == material_id), default=Decimal("0")
        )
        return Balance(site_id, warehouse_id, lot_id, minimum=minimum)

    def _issue_line(self, site_id: UUID, issue_line_id: UUID) -> tuple[StockDocument, DocumentLine]:
        for document in self.repository.list_documents(site_id):
            if document.kind is DocumentKind.ISSUE and document.state is DocumentState.POSTED:
                for line in document.lines:
                    if line.id == issue_line_id:
                        return document, line
        raise InventoryNotFoundError("không tìm thấy dòng cấp phát đã ghi sổ")

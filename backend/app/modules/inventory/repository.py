"""Repository contract and isolated in-memory adapter used by domain/service tests."""

from __future__ import annotations

from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from typing import Protocol
from uuid import UUID

from .domain import Balance, Consumption, Conversion, Count, InventoryRuleError, Lot, Material, Replenishment, StockDocument, Transfer, Warehouse


def _check_numeric_18_4(value: Decimal, label: str) -> None:
    maximum = Decimal("99999999999999.9999")
    try:
        fits_scale = value == value.quantize(Decimal("0.0001"))
        finite = value.is_finite()
    except (InvalidOperation, AttributeError):
        fits_scale = finite = False
    if not finite or abs(value) > maximum or not fits_scale:
        raise InventoryRuleError(f"{label} không biểu diễn được chính xác trong numeric(18,4)")


class InventoryRepository(Protocol):
    def transaction(self): ...

    def list_balances(self, site_id: UUID, warehouse_id: UUID | None = None) -> list[Balance]: ...
    def get_balance(self, site_id: UUID, warehouse_id: UUID, lot_id: UUID) -> Balance | None: ...
    def get_balance_for_update(self, site_id: UUID, warehouse_id: UUID, lot_id: UUID) -> Balance | None: ...
    def put_balance(self, balance: Balance) -> None: ...
    def get_minimum(self, site_id: UUID, warehouse_id: UUID, material_id: UUID) -> Decimal | None: ...
    def list_minimums(self, site_id: UUID, warehouse_id: UUID | None = None) -> list[tuple[UUID, UUID, Decimal]]: ...
    def put_minimum(self, site_id: UUID, warehouse_id: UUID, material_id: UUID, minimum: Decimal) -> None: ...

    def get_warehouse(self, site_id: UUID, warehouse_id: UUID) -> Warehouse | None: ...
    def list_warehouses(self, site_id: UUID) -> list[Warehouse]: ...
    def put_warehouse(self, warehouse: Warehouse) -> None: ...
    def get_material(self, site_id: UUID, material_id: UUID) -> Material | None: ...
    def get_material_by_code(self, org_id: UUID, code: str) -> Material | None: ...
    def put_material(self, org_id: UUID, material: Material) -> None: ...
    def get_lot(self, site_id: UUID, lot_id: UUID) -> Lot | None: ...
    def list_lots(self, site_id: UUID, material_id: UUID) -> list[Lot]: ...
    def put_lot(self, site_id: UUID, lot: Lot) -> None: ...
    def list_conversions(self, site_id: UUID, material_id: UUID, pack: str) -> list[Conversion]: ...
    def put_conversion(self, site_id: UUID, conversion: Conversion) -> None: ...

    def get_document(self, site_id: UUID, document_id: UUID) -> StockDocument | None: ...
    def get_document_for_update(self, site_id: UUID, document_id: UUID) -> StockDocument | None: ...
    def list_documents(self, site_id: UUID) -> list[StockDocument]: ...
    def get_document_by_code(self, site_id: UUID, code: str) -> StockDocument | None: ...
    def put_document(self, document: StockDocument) -> None: ...
    def get_transfer(self, site_id: UUID, transfer_id: UUID) -> Transfer | None: ...
    def get_transfer_for_update(self, site_id: UUID, transfer_id: UUID) -> Transfer | None: ...
    def put_transfer(self, site_id: UUID, transfer: Transfer) -> None: ...
    def list_consumptions(self, site_id: UUID, issue_id: UUID) -> list[Consumption]: ...
    def put_consumption(self, site_id: UUID, consumption: Consumption) -> None: ...
    def get_count(self, site_id: UUID, count_id: UUID) -> Count | None: ...
    def get_count_for_update(self, site_id: UUID, count_id: UUID) -> Count | None: ...
    def list_counts(self, site_id: UUID) -> list[Count]: ...
    def put_count(self, site_id: UUID, count: Count) -> None: ...
    def list_replenishments(self, site_id: UUID) -> list[Replenishment]: ...
    def put_replenishment(self, replenishment: Replenishment) -> None: ...


class InMemoryInventoryRepository:
    """Simple adapter with the same operations expected from a transactional DB adapter."""

    def __init__(self) -> None:
        self.balances: dict[tuple[UUID, UUID, UUID], Balance] = {}
        self.minimums: dict[tuple[UUID, UUID, UUID], Decimal] = {}
        self.warehouses: dict[UUID, Warehouse] = {}
        self.site_orgs: dict[UUID, UUID] = {}
        self.materials: dict[UUID, Material] = {}
        self.lots: dict[UUID, Lot] = {}
        self.conversions: dict[UUID, Conversion] = {}
        self.documents: dict[UUID, StockDocument] = {}
        self.transfers: dict[tuple[UUID, UUID], Transfer] = {}
        self.consumptions: dict[tuple[UUID, UUID], Consumption] = {}
        self.counts: dict[tuple[UUID, UUID], Count] = {}
        self.replenishments: dict[UUID, Replenishment] = {}

    def bind_site_org(self, site_id: UUID, org_id: UUID) -> None:
        self.site_orgs[site_id] = org_id

    @contextmanager
    def transaction(self):
        """In-memory writes are immediate; this keeps the repository contract uniform."""
        yield

    def list_balances(self, site_id: UUID, warehouse_id: UUID | None = None) -> list[Balance]:
        return sorted(
            (b for b in self.balances.values()
             if b.site_id == site_id and (warehouse_id is None or b.warehouse_id == warehouse_id)),
            key=lambda balance: (balance.warehouse_id, balance.lot_id),
        )

    def get_balance(self, site_id: UUID, warehouse_id: UUID, lot_id: UUID) -> Balance | None:
        balance = self.balances.get((site_id, warehouse_id, lot_id))
        return balance

    def get_balance_for_update(self, site_id: UUID, warehouse_id: UUID, lot_id: UUID) -> Balance | None:
        return self.get_balance(site_id, warehouse_id, lot_id)

    def put_balance(self, balance: Balance) -> None:
        for value, label in ((balance.on_hand, "tồn kho"), (balance.reserved, "lượng giữ chỗ"),
                             (balance.minimum, "mức tồn tối thiểu")):
            _check_numeric_18_4(value, label)
            if value < 0:
                raise InventoryRuleError(f"{label} không được âm")
        if balance.reserved > balance.on_hand or balance.version < 1:
            raise InventoryRuleError("số dư kho không đáp ứng ràng buộc nghiệp vụ")
        if self.get_warehouse(balance.site_id, balance.warehouse_id) is None \
                or self.get_lot(balance.site_id, balance.lot_id) is None:
            raise InventoryRuleError("kho và lô không thuộc cơ sở")
        self.balances[(balance.site_id, balance.warehouse_id, balance.lot_id)] = balance

    def get_minimum(self, site_id: UUID, warehouse_id: UUID, material_id: UUID) -> Decimal | None:
        return self.minimums.get((site_id, warehouse_id, material_id))

    def list_minimums(self, site_id: UUID, warehouse_id: UUID | None = None) -> list[tuple[UUID, UUID, Decimal]]:
        return [
            (owner_warehouse, material_id, minimum)
            for (owner_site, owner_warehouse, material_id), minimum in self.minimums.items()
            if owner_site == site_id and (warehouse_id is None or owner_warehouse == warehouse_id)
        ]

    def put_minimum(self, site_id: UUID, warehouse_id: UUID, material_id: UUID, minimum: Decimal) -> None:
        _check_numeric_18_4(minimum, "mức tồn tối thiểu")
        if minimum < 0:
            raise InventoryRuleError("mức tồn tối thiểu không được âm")
        if self.get_warehouse(site_id, warehouse_id) is None or self.get_material(site_id, material_id) is None:
            raise InventoryRuleError("kho và vật tư không thuộc cơ sở")
        self.minimums[(site_id, warehouse_id, material_id)] = minimum

    def get_warehouse(self, site_id: UUID, warehouse_id: UUID) -> Warehouse | None:
        warehouse = self.warehouses.get(warehouse_id)
        return warehouse if warehouse is not None and warehouse.site_id == site_id else None

    def list_warehouses(self, site_id: UUID) -> list[Warehouse]:
        return sorted((w for w in self.warehouses.values() if w.site_id == site_id), key=lambda w: (w.code, w.id))

    def put_warehouse(self, warehouse: Warehouse) -> None:
        current = self.warehouses.get(warehouse.id)
        if current is not None and current.site_id != warehouse.site_id:
            raise InventoryRuleError("không thể chuyển kho giữa các cơ sở")
        self.warehouses[warehouse.id] = warehouse

    def get_material(self, site_id: UUID, material_id: UUID) -> Material | None:
        material = self.materials.get(material_id)
        org_id = self.site_orgs.get(site_id)
        return material if material is not None and material.org_id == org_id else None

    def get_material_by_code(self, org_id: UUID, code: str) -> Material | None:
        return next((m for m in self.materials.values() if m.org_id == org_id and m.code == code), None)

    def put_material(self, org_id: UUID, material: Material) -> None:
        if org_id != material.org_id:
            raise InventoryRuleError("không thể chuyển vật tư giữa các tổ chức")
        current = self.materials.get(material.id)
        if current is not None and current.org_id != org_id:
            raise InventoryRuleError("không thể chuyển vật tư giữa các tổ chức")
        self.materials[material.id] = material

    def get_lot(self, site_id: UUID, lot_id: UUID) -> Lot | None:
        lot = self.lots.get(lot_id)
        material = self.materials.get(lot.material_id) if lot is not None else None
        return lot if material is not None and material.org_id == self.site_orgs.get(site_id) else None

    def list_lots(self, site_id: UUID, material_id: UUID) -> list[Lot]:
        if self.get_material(site_id, material_id) is None:
            return []
        return sorted((lot for lot in self.lots.values() if lot.material_id == material_id), key=lambda lot: (lot.code, lot.id))

    def put_lot(self, site_id: UUID, lot: Lot) -> None:
        if self.get_material(site_id, lot.material_id) is None:
            raise InventoryRuleError("vật tư không thuộc tổ chức của cơ sở")
        current = self.lots.get(lot.id)
        if current is not None and current.material_id != lot.material_id:
            raise InventoryRuleError("không thể chuyển lô sang vật tư khác")
        self.lots[lot.id] = lot

    def list_conversions(self, site_id: UUID, material_id: UUID, pack: str) -> list[Conversion]:
        if self.get_material(site_id, material_id) is None:
            return []
        return [c for c in self.conversions.values() if c.material_id == material_id and c.pack == pack]

    def put_conversion(self, site_id: UUID, conversion: Conversion) -> None:
        _check_numeric_18_4(conversion.factor, "hệ số quy đổi")
        if conversion.factor <= 0:
            raise InventoryRuleError("hệ số quy đổi phải lớn hơn 0")
        if self.get_material(site_id, conversion.material_id) is None:
            raise InventoryRuleError("vật tư không thuộc tổ chức của cơ sở")
        current = self.conversions.get(conversion.id)
        if current is not None and current.material_id != conversion.material_id:
            raise InventoryRuleError("không thể chuyển quy đổi sang vật tư khác")
        self.conversions[conversion.id] = conversion

    def get_document(self, site_id: UUID, document_id: UUID) -> StockDocument | None:
        doc = self.documents.get(document_id)
        return doc if doc is not None and doc.site_id == site_id else None

    def get_document_for_update(self, site_id: UUID, document_id: UUID) -> StockDocument | None:
        return self.get_document(site_id, document_id)

    def list_documents(self, site_id: UUID) -> list[StockDocument]:
        return [doc for doc in self.documents.values() if doc.site_id == site_id]

    def get_document_by_code(self, site_id: UUID, code: str) -> StockDocument | None:
        return next((d for d in self.documents.values() if d.site_id == site_id and d.code == code), None)

    def put_document(self, document: StockDocument) -> None:
        current = self.documents.get(document.id)
        if current is not None and current.site_id != document.site_id:
            raise InventoryRuleError("không thể chuyển chứng từ giữa các cơ sở")
        if self.get_warehouse(document.site_id, document.warehouse_id) is None \
                or any(self.get_lot(document.site_id, line.lot_id) is None for line in document.lines):
            raise InventoryRuleError("kho hoặc lô không thuộc cơ sở")
        if document.transfer_id is not None and self.get_transfer(document.site_id, document.transfer_id) is None:
            raise InventoryRuleError("điều chuyển không thuộc cơ sở")
        self.documents[document.id] = document

    def get_transfer(self, site_id: UUID, transfer_id: UUID) -> Transfer | None:
        return self.transfers.get((site_id, transfer_id))

    def get_transfer_for_update(self, site_id: UUID, transfer_id: UUID) -> Transfer | None:
        return self.get_transfer(site_id, transfer_id)

    def put_transfer(self, site_id: UUID, transfer: Transfer) -> None:
        _check_numeric_18_4(transfer.shipped, "lượng điều chuyển")
        _check_numeric_18_4(transfer.received, "lượng đã nhận")
        if transfer.shipped <= 0 or transfer.received < 0 or transfer.received > transfer.shipped:
            raise InventoryRuleError("lượng điều chuyển không đáp ứng ràng buộc nghiệp vụ")
        if (transfer.sender_id is None) != (transfer.sender_confirmed_by_id is None):
            raise InventoryRuleError("xác nhận gửi điều chuyển không hợp lệ")
        if transfer.receiver_confirmed_by_id is not None and transfer.received <= 0:
            raise InventoryRuleError("xác nhận nhận hàng cần có lượng đã nhận")
        source = self.get_warehouse(site_id, transfer.from_warehouse_id)
        destination = self.get_warehouse(site_id, transfer.to_warehouse_id)
        if source is None or destination is None or self.get_lot(site_id, transfer.lot_id) is None:
            raise InventoryRuleError("hai kho điều chuyển phải cùng cơ sở")
        if any(owner_site != site_id and owner_id == transfer.id for owner_site, owner_id in self.transfers):
            raise InventoryRuleError("không thể chuyển điều chuyển giữa các cơ sở")
        key = (site_id, transfer.id)
        current = self.transfers.get(key)
        if current is not None and (current.from_warehouse_id, current.to_warehouse_id, current.lot_id) != (
            transfer.from_warehouse_id, transfer.to_warehouse_id, transfer.lot_id
        ):
            raise InventoryRuleError("không thể chuyển điều chuyển giữa các kho hoặc lô")
        self.transfers[key] = transfer

    def list_consumptions(self, site_id: UUID, issue_id: UUID) -> list[Consumption]:
        return [c for (owner_site, _), c in self.consumptions.items()
                if owner_site == site_id and c.issue_id == issue_id]

    def put_consumption(self, site_id: UUID, consumption: Consumption) -> None:
        for value, label in ((consumption.used, "lượng đã dùng"), (consumption.held, "lượng còn giữ"),
                             (consumption.returned, "lượng đã trả")):
            if value is not None:
                _check_numeric_18_4(value, label)
                if value < 0:
                    raise InventoryRuleError(f"{label} không được âm")
        if consumption.status not in {"undetermined", "verified", "discrepancy"}:
            raise InventoryRuleError("trạng thái tiêu hao không hợp lệ")
        issue_exists = any(
            document.site_id == site_id and document.kind.value == "issue"
            and any(line.id == consumption.issue_id for line in document.lines)
            for document in self.documents.values()
        )
        if not issue_exists:
            raise InventoryRuleError("dòng cấp phát không tồn tại trong cơ sở")
        if any(owner_site != site_id and owner_id == consumption.id for owner_site, owner_id in self.consumptions):
            raise InventoryRuleError("không thể chuyển báo cáo tiêu hao giữa các cơ sở")
        key = (site_id, consumption.id)
        current = self.consumptions.get(key)
        if current is not None and current.issue_id != consumption.issue_id:
            raise InventoryRuleError("không thể chuyển báo cáo tiêu hao sang phiếu khác")
        self.consumptions[key] = consumption

    def get_count(self, site_id: UUID, count_id: UUID) -> Count | None:
        return self.counts.get((site_id, count_id))

    def get_count_for_update(self, site_id: UUID, count_id: UUID) -> Count | None:
        return self.get_count(site_id, count_id)

    def list_counts(self, site_id: UUID) -> list[Count]:
        return [c for (owner_site, _), c in self.counts.items() if owner_site == site_id]

    def put_count(self, site_id: UUID, count: Count) -> None:
        for value, label in ((count.expected, "tồn sổ kiểm kê"), (count.actual, "số đếm kiểm kê"),
                             (count.before, "tồn trước điều chỉnh"), (count.after, "tồn sau điều chỉnh")):
            if value is not None:
                _check_numeric_18_4(value, label)
                if value < 0:
                    raise InventoryRuleError(f"{label} không được âm")
        if count.balance_version < 1:
            raise InventoryRuleError("phiên bản số dư kiểm kê không hợp lệ")
        if self.get_warehouse(site_id, count.warehouse_id) is None or self.get_lot(site_id, count.lot_id) is None:
            raise InventoryRuleError("kho hoặc lô kiểm kê không thuộc cơ sở")
        if any(owner_site != site_id and owner_id == count.id for owner_site, owner_id in self.counts):
            raise InventoryRuleError("không thể chuyển phiếu kiểm kê giữa các cơ sở")
        self.counts[(site_id, count.id)] = count

    def list_replenishments(self, site_id: UUID) -> list[Replenishment]:
        return [r for r in self.replenishments.values() if r.site_id == site_id]

    def put_replenishment(self, replenishment: Replenishment) -> None:
        _check_numeric_18_4(replenishment.quantity, "lượng đề nghị bổ sung")
        if replenishment.quantity <= 0:
            raise InventoryRuleError("lượng đề nghị bổ sung phải lớn hơn 0")
        if self.get_warehouse(replenishment.site_id, replenishment.warehouse_id) is None \
                or self.get_material(replenishment.site_id, replenishment.material_id) is None:
            raise InventoryRuleError("kho và vật tư đề nghị không thuộc cơ sở")
        current = self.replenishments.get(replenishment.id)
        if current is not None and current.site_id != replenishment.site_id:
            raise InventoryRuleError("không thể chuyển đề nghị bổ sung giữa các cơ sở")
        self.replenishments[replenishment.id] = replenishment

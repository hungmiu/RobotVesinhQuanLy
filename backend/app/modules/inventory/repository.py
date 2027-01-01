"""Repository contract and isolated in-memory adapter used by domain/service tests."""

from __future__ import annotations

from contextlib import contextmanager
from decimal import Decimal
from typing import Protocol
from uuid import UUID

from .domain import Balance, Consumption, Conversion, Count, Lot, Material, Replenishment, StockDocument, Transfer, Warehouse


class InventoryRepository(Protocol):
    def transaction(self): ...

    def list_balances(self, site_id: UUID, warehouse_id: UUID | None = None) -> list[Balance]: ...
    def get_balance(self, site_id: UUID, warehouse_id: UUID, lot_id: UUID) -> Balance | None: ...
    def get_balance_for_update(self, site_id: UUID, warehouse_id: UUID, lot_id: UUID) -> Balance | None: ...
    def put_balance(self, balance: Balance) -> None: ...
    def get_minimum(self, site_id: UUID, warehouse_id: UUID, material_id: UUID) -> Decimal | None: ...
    def list_minimums(self, site_id: UUID, warehouse_id: UUID | None = None) -> list[tuple[UUID, UUID, Decimal]]: ...
    def put_minimum(self, site_id: UUID, warehouse_id: UUID, material_id: UUID, minimum: Decimal) -> None: ...

    def get_warehouse(self, warehouse_id: UUID) -> Warehouse | None: ...
    def list_warehouses(self, site_id: UUID) -> list[Warehouse]: ...
    def put_warehouse(self, warehouse: Warehouse) -> None: ...
    def get_material(self, material_id: UUID) -> Material | None: ...
    def get_material_by_code(self, org_id: UUID, code: str) -> Material | None: ...
    def put_material(self, material: Material) -> None: ...
    def get_lot(self, lot_id: UUID) -> Lot | None: ...
    def list_lots(self, material_id: UUID) -> list[Lot]: ...
    def put_lot(self, lot: Lot) -> None: ...
    def list_conversions(self, material_id: UUID, pack: str) -> list[Conversion]: ...
    def put_conversion(self, conversion: Conversion) -> None: ...

    def get_document(self, site_id: UUID, document_id: UUID) -> StockDocument | None: ...
    def get_document_for_update(self, site_id: UUID, document_id: UUID) -> StockDocument | None: ...
    def list_documents(self, site_id: UUID) -> list[StockDocument]: ...
    def get_document_by_code(self, site_id: UUID, code: str) -> StockDocument | None: ...
    def put_document(self, document: StockDocument) -> None: ...
    def get_transfer(self, transfer_id: UUID) -> Transfer | None: ...
    def get_transfer_for_update(self, transfer_id: UUID) -> Transfer | None: ...
    def put_transfer(self, transfer: Transfer) -> None: ...
    def list_consumptions(self, issue_id: UUID) -> list[Consumption]: ...
    def put_consumption(self, consumption: Consumption) -> None: ...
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
        self.materials: dict[UUID, Material] = {}
        self.lots: dict[UUID, Lot] = {}
        self.conversions: dict[UUID, Conversion] = {}
        self.documents: dict[UUID, StockDocument] = {}
        self.transfers: dict[UUID, Transfer] = {}
        self.consumptions: dict[UUID, Consumption] = {}
        self.counts: dict[tuple[UUID, UUID], Count] = {}
        self.replenishments: dict[UUID, Replenishment] = {}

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
        self.minimums[(site_id, warehouse_id, material_id)] = minimum

    def get_warehouse(self, warehouse_id: UUID) -> Warehouse | None:
        return self.warehouses.get(warehouse_id)

    def list_warehouses(self, site_id: UUID) -> list[Warehouse]:
        return sorted((w for w in self.warehouses.values() if w.site_id == site_id), key=lambda w: (w.code, w.id))

    def put_warehouse(self, warehouse: Warehouse) -> None:
        self.warehouses[warehouse.id] = warehouse

    def get_material(self, material_id: UUID) -> Material | None:
        return self.materials.get(material_id)

    def get_material_by_code(self, org_id: UUID, code: str) -> Material | None:
        return next((m for m in self.materials.values() if m.org_id == org_id and m.code == code), None)

    def put_material(self, material: Material) -> None:
        self.materials[material.id] = material

    def get_lot(self, lot_id: UUID) -> Lot | None:
        return self.lots.get(lot_id)

    def list_lots(self, material_id: UUID) -> list[Lot]:
        return sorted((lot for lot in self.lots.values() if lot.material_id == material_id), key=lambda lot: (lot.code, lot.id))

    def put_lot(self, lot: Lot) -> None:
        self.lots[lot.id] = lot

    def list_conversions(self, material_id: UUID, pack: str) -> list[Conversion]:
        return [c for c in self.conversions.values() if c.material_id == material_id and c.pack == pack]

    def put_conversion(self, conversion: Conversion) -> None:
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
        self.documents[document.id] = document

    def get_transfer(self, transfer_id: UUID) -> Transfer | None:
        return self.transfers.get(transfer_id)

    def get_transfer_for_update(self, transfer_id: UUID) -> Transfer | None:
        return self.get_transfer(transfer_id)

    def put_transfer(self, transfer: Transfer) -> None:
        self.transfers[transfer.id] = transfer

    def list_consumptions(self, issue_id: UUID) -> list[Consumption]:
        return [c for c in self.consumptions.values() if c.issue_id == issue_id]

    def put_consumption(self, consumption: Consumption) -> None:
        self.consumptions[consumption.id] = consumption

    def get_count(self, site_id: UUID, count_id: UUID) -> Count | None:
        return self.counts.get((site_id, count_id))

    def get_count_for_update(self, site_id: UUID, count_id: UUID) -> Count | None:
        return self.get_count(site_id, count_id)

    def list_counts(self, site_id: UUID) -> list[Count]:
        return [c for (owner_site, _), c in self.counts.items() if owner_site == site_id]

    def put_count(self, site_id: UUID, count: Count) -> None:
        self.counts[(site_id, count.id)] = count

    def list_replenishments(self, site_id: UUID) -> list[Replenishment]:
        return [r for r in self.replenishments.values() if r.site_id == site_id]

    def put_replenishment(self, replenishment: Replenishment) -> None:
        self.replenishments[replenishment.id] = replenishment

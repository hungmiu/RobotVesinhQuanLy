"""Repository contract and in-memory adapter for cleaning (UC 01.01-01.05)."""

from __future__ import annotations

import threading
from contextlib import contextmanager
from datetime import datetime
from typing import Iterator, Protocol
from uuid import UUID

from .domain import CleaningRuleError, Item, Order, Plan, ZoneVersion


class CleaningRepository(Protocol):
    def transaction(self) -> object: ...
    def list_zone_versions(self, site_id: UUID, zone_id: UUID) -> list[ZoneVersion]: ...
    def list_zone_versions_for_update(self, site_id: UUID, zone_id: UUID) -> list[ZoneVersion]: ...
    def put_zone_versions(self, site_id: UUID, zone_id: UUID, versions: list[ZoneVersion]) -> None: ...
    def get_plan(self, site_id: UUID, plan_id: UUID) -> Plan | None: ...
    def get_plan_for_update(self, site_id: UUID, plan_id: UUID) -> Plan | None: ...
    def put_plan(self, site_id: UUID, plan: Plan) -> None: ...
    def get_order(self, site_id: UUID, order_id: UUID) -> Order | None: ...
    def get_order_for_update(self, site_id: UUID, order_id: UUID) -> Order | None: ...
    def list_orders(self, site_id: UUID) -> list[Order]: ...
    def find_order_by_slot(self, site_id: UUID, plan_id: UUID, start_at: datetime) -> Order | None: ...
    def put_order(self, site_id: UUID, order: Order) -> None: ...
    def insert_order_for_slot(self, site_id: UUID, order: Order) -> bool: ...  # False nếu slot đã có phiếu
    def insert_order_for_occurrence(self, site_id: UUID, order: Order) -> bool: ...  # False nếu occurrence đã có phiếu
    def insert_order_unplanned(self, site_id: UUID, order: Order) -> bool: ...
    def delete_order(self, site_id: UUID, order_id: UUID) -> bool: ...
    def list_orders_for_occurrences(self, site_id: UUID, occurrence_ids: list[UUID]) -> list[Order]: ...
    def find_zone_version(self, site_id: UUID, version_id: UUID) -> ZoneVersion | None: ...
    def find_zone_version_any_site(self, version_id: UUID) -> ZoneVersion | None: ...
    def list_items(self, site_id: UUID, order_id: UUID) -> list[Item]: ...
    def get_item_for_update(self, site_id: UUID, order_id: UUID, item_id: UUID) -> Item | None: ...
    def put_item(self, site_id: UUID, item: Item) -> None: ...


class InMemoryCleaningRepository:
    def __init__(self) -> None:
        self.zone_versions: dict[tuple[UUID, UUID], list[ZoneVersion]] = {}
        self.plans: dict[UUID, Plan] = {}
        self.orders: dict[UUID, Order] = {}
        self.items: dict[UUID, Item] = {}
        self._lock = threading.RLock()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        with self._lock:
            yield

    def list_zone_versions(self, site_id, zone_id):
        return list(self.zone_versions.get((site_id, zone_id), []))

    def list_zone_versions_for_update(self, site_id, zone_id):
        return self.list_zone_versions(site_id, zone_id)

    def put_zone_versions(self, site_id, zone_id, versions):
        if any(value.site_id != site_id or value.zone_id != zone_id for value in versions):
            raise CleaningRuleError("phiên bản vùng không thuộc cơ sở hoặc vùng hiện tại")
        with self._lock:
            self.zone_versions[(site_id, zone_id)] = list(versions)

    def get_plan(self, site_id, plan_id):
        p = self.plans.get(plan_id)
        return p if p and p.site_id == site_id else None

    def get_plan_for_update(self, site_id, plan_id):
        return self.get_plan(site_id, plan_id)

    def put_plan(self, site_id, plan):
        if site_id != plan.site_id:
            raise CleaningRuleError("kế hoạch không thuộc cơ sở hiện tại")
        current = self.plans.get(plan.id)
        if current is not None and current.site_id != site_id:
            raise CleaningRuleError("không thể chuyển kế hoạch giữa các cơ sở")
        with self._lock:
            self.plans[plan.id] = plan

    def get_order(self, site_id, order_id):
        o = self.orders.get(order_id)
        return o if o and o.site_id == site_id else None

    def get_order_for_update(self, site_id, order_id):
        return self.get_order(site_id, order_id)

    def list_orders(self, site_id):
        return [o for o in self.orders.values() if o.site_id == site_id]

    def find_order_by_slot(self, site_id, plan_id, start_at):
        return next((o for o in self.orders.values()
                     if o.site_id == site_id and o.plan_id == plan_id and o.start_at == start_at), None)

    def insert_order_for_slot(self, site_id, order):
        with self._lock:
            if site_id != order.site_id or order.plan_id is None:
                raise CleaningRuleError("phiếu theo lịch không thuộc cơ sở hoặc kế hoạch hợp lệ")
            if self.get_plan(site_id, order.plan_id) is None:
                raise CleaningRuleError("kế hoạch không thuộc cơ sở hiện tại")
            if self.find_order_by_slot(site_id, order.plan_id, order.start_at) is not None:
                return False
            existing = self.orders.get(order.id)
            if existing is not None:
                raise CleaningRuleError("mã phiếu đã được sử dụng")
            self.orders[order.id] = order
            return True

    def insert_order_for_occurrence(self, site_id, order):
        with self._lock:
            if site_id != order.site_id or order.occurrence_id is None:
                raise CleaningRuleError("phiếu nghĩa vụ không thuộc cơ sở hoặc lần đến hạn hợp lệ")
            if any(o.occurrence_id == order.occurrence_id for o in self.orders.values()):
                return False
            if order.id in self.orders:
                raise CleaningRuleError("mã phiếu đã được sử dụng")
            self.orders[order.id] = order
            return True

    def insert_order_unplanned(self, site_id, order):
        with self._lock:
            if site_id != order.site_id or order.plan_id is not None or order.occurrence_id is not None:
                raise CleaningRuleError("phiếu ngoài lịch không thuộc cơ sở hoặc nguồn hợp lệ")
            if any(o.site_id == site_id and o.zone_id == order.zone_id and o.start_at == order.start_at
                   and o.state.value != "cancelled" and o.plan_id is None and o.occurrence_id is None
                   for o in self.orders.values()):
                return False
            current = self.orders.get(order.id)
            if current is not None:
                raise CleaningRuleError("mã phiếu đã được sử dụng")
            self.orders[order.id] = order
            return True

    def delete_order(self, site_id, order_id):
        with self._lock:
            order = self.orders.get(order_id)
            if (order is None or order.site_id != site_id or order.occurrence_id is None
                    or order.state.value != "new" or order.assignees or order.workers
                    or self.list_items(site_id, order_id)):
                return False
            del self.orders[order_id]
            return True

    def list_orders_for_occurrences(self, site_id, occurrence_ids):
        wanted = set(occurrence_ids)
        return [o for o in self.orders.values() if o.site_id == site_id and o.occurrence_id in wanted]

    def find_zone_version(self, site_id, version_id):
        for (site, _zone), versions in self.zone_versions.items():
            if site == site_id:
                found = next((v for v in versions if v.id == version_id), None)
                if found is not None:
                    return found
        return None

    def find_zone_version_any_site(self, version_id):
        for versions in self.zone_versions.values():
            found = next((v for v in versions if v.id == version_id), None)
            if found is not None:
                return found
        return None

    def put_order(self, site_id, order):
        if site_id != order.site_id:
            raise CleaningRuleError("phiếu không thuộc cơ sở hiện tại")
        current = self.orders.get(order.id)
        if current is not None and current.site_id != site_id:
            raise CleaningRuleError("không thể chuyển phiếu giữa các cơ sở")
        if current is not None and (current.plan_id != order.plan_id or current.occurrence_id != order.occurrence_id):
            raise CleaningRuleError("không thể đổi khóa kế hoạch hoặc nghĩa vụ của phiếu")
        if current is not None and (current.zone_id != order.zone_id or current.source != order.source
                                    or current.created_by != order.created_by or current.start_at != order.start_at):
            raise CleaningRuleError("không thể đổi vùng, nguồn, người tạo hoặc giờ bắt đầu của phiếu")
        if current is None:
            if order.plan_id is not None and self.find_order_by_slot(site_id, order.plan_id, order.start_at):
                raise CleaningRuleError("kế hoạch đã có phiếu cho slot này")
            if order.occurrence_id is not None and any(
                existing.occurrence_id == order.occurrence_id for existing in self.orders.values()
            ):
                raise CleaningRuleError("lần đến hạn đã có phiếu")
            if order.plan_id is None and order.occurrence_id is None and order.state.value != "cancelled" and any(
                existing.site_id == site_id and existing.zone_id == order.zone_id
                and existing.start_at == order.start_at and existing.plan_id is None
                and existing.occurrence_id is None and existing.state.value != "cancelled"
                for existing in self.orders.values()
            ):
                raise CleaningRuleError("slot này đã có phiếu")
        with self._lock:
            self.orders[order.id] = order

    def list_items(self, site_id, order_id):
        order = self.get_order(site_id, order_id)
        return [i for i in self.items.values() if order is not None and i.order_id == order_id]

    def get_item_for_update(self, site_id, order_id, item_id):
        return next((item for item in self.list_items(site_id, order_id) if item.id == item_id), None)

    def put_item(self, site_id, item):
        order = self.orders.get(item.order_id)
        if order is None or order.site_id != site_id:
            raise CleaningRuleError("phần việc không thuộc phiếu của cơ sở hiện tại")
        current = self.items.get(item.id)
        if current is not None and current.order_id != item.order_id:
            raise CleaningRuleError("không thể chuyển phần việc sang phiếu khác")
        with self._lock:
            self.items[item.id] = item

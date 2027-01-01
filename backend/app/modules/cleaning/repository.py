"""Repository contract and in-memory adapter for cleaning (UC 01.01-01.05)."""

from __future__ import annotations

import threading
from datetime import datetime
from typing import Protocol
from uuid import UUID

from .domain import Item, Order, Plan, ZoneVersion


class CleaningRepository(Protocol):
    def list_zone_versions(self, site_id: UUID, zone_id: UUID) -> list[ZoneVersion]: ...
    def put_zone_versions(self, site_id: UUID, zone_id: UUID, versions: list[ZoneVersion]) -> None: ...
    def get_plan(self, site_id: UUID, plan_id: UUID) -> Plan | None: ...
    def put_plan(self, plan: Plan) -> None: ...
    def get_order(self, site_id: UUID, order_id: UUID) -> Order | None: ...
    def list_orders(self, site_id: UUID) -> list[Order]: ...
    def find_order_by_slot(self, plan_id: UUID, start_at: datetime) -> Order | None: ...
    def put_order(self, order: Order) -> None: ...
    def insert_order_for_slot(self, order: Order) -> bool: ...  # False nếu (plan_id, start_at) đã có
    def list_items(self, order_id: UUID) -> list[Item]: ...
    def put_item(self, item: Item) -> None: ...


class InMemoryCleaningRepository:
    def __init__(self) -> None:
        self.zone_versions: dict[tuple[UUID, UUID], list[ZoneVersion]] = {}
        self.plans: dict[UUID, Plan] = {}
        self.orders: dict[UUID, Order] = {}
        self.items: dict[UUID, Item] = {}
        self._lock = threading.Lock()

    def list_zone_versions(self, site_id, zone_id):
        return list(self.zone_versions.get((site_id, zone_id), []))

    def put_zone_versions(self, site_id, zone_id, versions):
        self.zone_versions[(site_id, zone_id)] = list(versions)

    def get_plan(self, site_id, plan_id):
        p = self.plans.get(plan_id)
        return p if p and p.site_id == site_id else None

    def put_plan(self, plan):
        self.plans[plan.id] = plan

    def get_order(self, site_id, order_id):
        o = self.orders.get(order_id)
        return o if o and o.site_id == site_id else None

    def list_orders(self, site_id):
        return [o for o in self.orders.values() if o.site_id == site_id]

    def find_order_by_slot(self, plan_id, start_at):
        return next((o for o in self.orders.values() if o.plan_id == plan_id and o.start_at == start_at), None)

    def insert_order_for_slot(self, order):
        with self._lock:
            if self.find_order_by_slot(order.plan_id, order.start_at) is not None:
                return False
            self.orders[order.id] = order
            return True

    def put_order(self, order):
        self.orders[order.id] = order

    def list_items(self, order_id):
        return [i for i in self.items.values() if i.order_id == order_id]

    def put_item(self, item):
        self.items[item.id] = item

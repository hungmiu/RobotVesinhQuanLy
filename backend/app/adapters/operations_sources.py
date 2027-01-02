"""Read-only operations sources backed by the owning module services."""

from __future__ import annotations

from datetime import date, datetime
from typing import Callable
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.modules.cleaning.service import CleaningService
from app.modules.inventory.service import InventoryService
from app.modules.operations.service import OperationsDependencyUnavailable, OperationsNotFoundError
from app.modules.resources.service import ResourcesNotFoundError, ResourcesService


class CleaningWorkSummaryProvider:
    """Summarize the cleaning orders exposed by CleaningService."""

    def __init__(self, cleaning: CleaningService, site_timezone: Callable[[UUID], str]) -> None:
        self.cleaning = cleaning
        self.site_timezone = site_timezone

    def summarize(
        self, site_id: UUID, *, floor_id: UUID | None, day: date | None,
        shift_id: UUID | None, now: datetime,
    ) -> dict[str, int]:
        if floor_id is not None or shift_id is not None:
            raise OperationsDependencyUnavailable(
                "CleaningService does not expose the floor or shift relation needed for this filter",
            )
        try:
            zone = ZoneInfo(self.site_timezone(site_id))
        except (LookupError, ZoneInfoNotFoundError) as exc:
            raise OperationsDependencyUnavailable("site timezone is unavailable for order summary") from exc

        orders = [row for row in self.cleaning.list_orders(site_id) if row.site_id == site_id]
        if day is not None:
            orders = [row for row in orders if row.start_at.astimezone(zone).date() == day]

        valid = [row for row in orders if row.state not in {"pending_verification", "cancelled"}]
        active = [row for row in valid if row.state not in {"closed", "cancelled"}]
        return {
            "due": len(valid),
            "unassigned": sum(row.state == "new" and not row.assignees for row in valid),
            "overdue": sum(row.due_at <= now for row in active),
            "closed": sum(row.state == "closed" for row in valid),
        }


class InventorySummaryAdapter:
    def __init__(self, inventory: InventoryService, site_timezone: Callable[[UUID], str]) -> None:
        self.inventory = inventory
        self.site_timezone = site_timezone

    def count_low_stock(self, site_id: UUID) -> int:
        try:
            zone = ZoneInfo(self.site_timezone(site_id))
        except (LookupError, ZoneInfoNotFoundError) as exc:
            raise OperationsDependencyUnavailable("site timezone is unavailable for stock summary") from exc
        today = datetime.now(zone).date()
        alerts = self.inventory.list_low_stock_alerts(site_id, today=today)
        return sum(row.site_id == site_id for row in alerts)


def _robots_with_active_placements(resources: ResourcesService, site_id: UUID) -> list[object]:
    # The owner returns placement history, so a site match alone includes robots already moved away.
    active_robot_ids = {
        row.robot_id for row in resources.list_placements(site_id)
        if row.site_id == site_id and row.removed_at is None
    }
    return [row for row in resources.list_robots(site_id) if row.id in active_robot_ids]


class ResourcesReadAdapter:
    """Pass through only site scoped resources and verify their returned scope."""

    def __init__(self, resources: ResourcesService) -> None:
        self.resources = resources

    def get_position(self, site_id: UUID, employee_id: UUID, *, now: datetime) -> object | None:
        row = self.resources.get_position(site_id, employee_id, now=now)
        if row is None or row.site_id != site_id or row.employee_id != employee_id:
            return None
        return row

    def list_bindings(self, site_id: UUID) -> list[object]:
        return [row for row in self.resources.list_bindings(site_id) if row.site_id == site_id]

    def list_assignments(self, site_id: UUID) -> list[object]:
        return [row for row in self.resources.list_assignments(site_id) if row.site_id == site_id]

    def list_shifts(self, site_id: UUID) -> list[object]:
        return [row for row in self.resources.list_shifts(site_id) if row.site_id == site_id]

    def list_employees(self, org_id: UUID) -> list[object]:
        # This protocol is org scoped. OperationsService checks for an active assignment
        # and shift at its requested site before returning an employee detail.
        return [row for row in self.resources.list_employees(org_id) if row.org_id == org_id]

    def list_robots(self, site_id: UUID) -> list[object]:
        # Robot has no site field; only an active placement establishes current site membership.
        return _robots_with_active_placements(self.resources, site_id)

    def list_placements(self, site_id: UUID) -> list[object]:
        return [row for row in self.resources.list_placements(site_id) if row.site_id == site_id]

    def robot_availability(self, site_id: UUID, robot_id: UUID) -> object:
        if not any(row.id == robot_id for row in _robots_with_active_placements(self.resources, site_id)):
            raise OperationsNotFoundError("robot not found at site")
        try:
            return self.resources.robot_availability(site_id, robot_id)
        except ResourcesNotFoundError as exc:
            raise OperationsNotFoundError("robot not found at site") from exc


class ResourcesRobotSummaryAdapter:
    """Count owner-reported robot faults; no floor relation exists in ResourcesService."""

    def __init__(self, resources: ResourcesService) -> None:
        self.resources = resources

    def count_faulty_robots(self, site_id: UUID, *, floor_id: UUID | None) -> int:
        if floor_id is not None:
            raise OperationsDependencyUnavailable(
                "ResourcesService does not expose a robot-to-floor relation",
            )
        faulty_states = {"offline", "damaged"}
        count = 0
        for robot in _robots_with_active_placements(self.resources, site_id):
            try:
                availability = self.resources.robot_availability(site_id, robot.id)
            except ResourcesNotFoundError:
                # The site-scoped robot disappeared between the list and availability reads.
                continue
            if availability.state == "retired":
                continue
            if availability.state in faulty_states or availability.maintenance_id is not None:
                count += 1
        return count

"""Repository contract and in-memory adapter for isolated UC 02 tests."""

from __future__ import annotations

from contextlib import AbstractContextManager, contextmanager
from threading import RLock
from typing import Protocol
from uuid import UUID

from .domain import (
    Assignment,
    Binding,
    Employee,
    Maintenance,
    Placement,
    Position,
    Rework,
    Robot,
    RobotCommand,
    RobotModel,
    Roster,
    ResourcesConflictError,
    Run,
    Shift,
    WearableDevice,
    overlaps,
)


class ResourcesRepository(Protocol):
    def transaction(self) -> AbstractContextManager[None]: ...
    def put_employee(self, value: Employee) -> None: ...
    def get_employee(self, employee_id: UUID, site_id: UUID | None = None) -> Employee | None: ...
    def list_employees(self, org_id: UUID) -> list[Employee]: ...
    def get_employee_by_code(self, org_id: UUID, code: str) -> Employee | None: ...
    def put_model(self, value: RobotModel) -> None: ...
    def get_model(self, model_id: UUID, site_id: UUID | None = None) -> RobotModel | None: ...
    def list_models(self, site_id: UUID | None = None) -> list[RobotModel]: ...
    def put_robot(self, value: Robot) -> None: ...
    def get_robot(self, robot_id: UUID, site_id: UUID | None = None) -> Robot | None: ...
    def list_robots(self, site_id: UUID | None = None) -> list[Robot]: ...
    def get_robot_by_serial(self, serial: str) -> Robot | None: ...
    def get_robot_by_asset_code(self, asset_code: str) -> Robot | None: ...
    def put_placement(self, value: Placement) -> None: ...
    def get_placement(self, placement_id: UUID, site_id: UUID | None = None) -> Placement | None: ...
    def list_placements(self, site_id: UUID) -> list[Placement]: ...
    def list_all_placements(self, site_id: UUID) -> list[Placement]: ...
    def put_shift(self, value: Shift) -> None: ...
    def get_shift(self, shift_id: UUID, site_id: UUID | None = None) -> Shift | None: ...
    def list_shifts(self, site_id: UUID | None = None) -> list[Shift]: ...
    def put_roster(self, value: Roster) -> None: ...
    def list_rosters(self, site_id: UUID) -> list[Roster]: ...
    def list_all_rosters(self, site_id: UUID) -> list[Roster]: ...
    def put_assignment(self, value: Assignment) -> None: ...
    def get_assignment(self, site_id: UUID, assignment_id: UUID) -> Assignment | None: ...
    def list_assignments(self, site_id: UUID) -> list[Assignment]: ...
    def list_all_assignments(self, site_id: UUID) -> list[Assignment]: ...
    def find_run(self, placement_id: UUID, source_id: UUID, external_run: str, site_id: UUID) -> Run | None: ...
    def put_run(self, value: Run) -> None: ...
    def list_runs(self, site_id: UUID) -> list[Run]: ...
    def get_counted_obligation(self, site_id: UUID, obligation_id: UUID) -> UUID | None: ...
    def mark_obligation_counted(self, site_id: UUID, obligation_id: UUID, run_id: UUID) -> None: ...
    def unmark_obligation_counted(self, site_id: UUID, obligation_id: UUID, run_id: UUID) -> None: ...
    def put_rework(self, value: Rework) -> None: ...
    def get_rework(self, site_id: UUID, rework_id: UUID) -> Rework | None: ...
    def list_reworks(self, site_id: UUID) -> list[Rework]: ...
    def put_maintenance(self, value: Maintenance) -> None: ...
    def get_maintenance(self, site_id: UUID, maintenance_id: UUID) -> Maintenance | None: ...
    def list_maintenance(self, site_id: UUID) -> list[Maintenance]: ...
    def put_device(self, value: WearableDevice) -> None: ...
    def get_device(self, device_id: UUID, org_id: UUID | None = None) -> WearableDevice | None: ...
    def list_devices(self, org_id: UUID | None = None) -> list[WearableDevice]: ...
    def put_binding(self, value: Binding) -> None: ...
    def get_binding(self, site_id: UUID, binding_id: UUID) -> Binding | None: ...
    def list_bindings(self, site_id: UUID) -> list[Binding]: ...
    def put_position(self, value: Position) -> None: ...
    def get_position(self, employee_id: UUID, site_id: UUID | None = None) -> Position | None: ...
    def list_positions(self, site_id: UUID | None = None) -> list[Position]: ...
    def delete_position(self, employee_id: UUID, site_id: UUID | None = None) -> None: ...
    def put_command(self, value: RobotCommand) -> None: ...
    def get_command(self, site_id: UUID, request_id: UUID) -> RobotCommand | None: ...
    def get_command_for_update(self, site_id: UUID, request_id: UUID) -> RobotCommand | None: ...


class InMemoryResourcesRepository:
    """Small atomic adapter; a database implementation must preserve the same keys."""

    def __init__(self) -> None:
        self._lock = RLock()
        self.employees: dict[UUID, Employee] = {}
        self.models: dict[UUID, RobotModel] = {}
        self.robots: dict[UUID, Robot] = {}
        self.placements: dict[UUID, Placement] = {}
        self.shifts: dict[UUID, Shift] = {}
        self.rosters: dict[UUID, Roster] = {}
        self.assignments: dict[UUID, Assignment] = {}
        self.runs: dict[UUID, Run] = {}
        self.counted_obligations: dict[tuple[UUID, UUID], UUID] = {}
        self.reworks: dict[UUID, Rework] = {}
        self.maintenance: dict[UUID, Maintenance] = {}
        self.devices: dict[UUID, WearableDevice] = {}
        self.bindings: dict[UUID, Binding] = {}
        self.positions: dict[UUID, Position] = {}
        self.commands: dict[UUID, RobotCommand] = {}

    @contextmanager
    def transaction(self) -> AbstractContextManager[None]:
        """Match PostgreSQL rollback behavior while keeping calls thread safe."""
        with self._lock:
            snapshot = {
                name: dict(getattr(self, name))
                for name in (
                    "employees", "models", "robots", "placements", "shifts", "rosters", "assignments",
                    "runs", "counted_obligations", "reworks", "maintenance", "devices", "bindings",
                    "positions", "commands",
                )
            }
            try:
                yield
            except Exception:
                for name, values in snapshot.items():
                    setattr(self, name, values)
                raise

    def put_employee(self, value: Employee) -> None: self.employees[value.id] = value
    def get_employee(self, employee_id: UUID, site_id: UUID | None = None) -> Employee | None:
        value = self.employees.get(employee_id)
        if value is None or site_id is None:
            return value
        site_employee_ids = {r.employee_id for r in self.rosters.values() if r.site_id == site_id}
        site_employee_ids.update(a.employee_id for a in self.assignments.values() if a.site_id == site_id)
        site_employee_ids.update(b.employee_id for b in self.bindings.values() if b.site_id == site_id)
        site_employee_ids.update(p.employee_id for p in self.positions.values() if p.site_id == site_id)
        known_orgs = {self.employees[employee_id].org_id for employee_id in site_employee_ids if employee_id in self.employees}
        if known_orgs:
            return value if value.org_id in known_orgs else None
        return value if employee_id in site_employee_ids else None
    def list_employees(self, org_id: UUID) -> list[Employee]: return [e for e in self.employees.values() if e.org_id == org_id]
    def get_employee_by_code(self, org_id: UUID, code: str) -> Employee | None:
        return next((e for e in self.employees.values() if e.org_id == org_id and e.code == code), None)

    def put_model(self, value: RobotModel) -> None: self.models[value.id] = value
    def get_model(self, model_id: UUID, site_id: UUID | None = None) -> RobotModel | None:
        value = self.models.get(model_id)
        if value is None or site_id is None:
            return value
        robot_ids = {p.robot_id for p in self.placements.values() if p.site_id == site_id}
        return value if any(r.id in robot_ids and r.model_id == model_id for r in self.robots.values()) else None
    def list_models(self, site_id: UUID | None = None) -> list[RobotModel]:
        if site_id is None:
            return list(self.models.values())
        robot_ids = {p.robot_id for p in self.placements.values() if p.site_id == site_id}
        model_ids = {r.model_id for r in self.robots.values() if r.id in robot_ids}
        return [m for m in self.models.values() if m.id in model_ids]
    def put_robot(self, value: Robot) -> None: self.robots[value.id] = value
    def get_robot(self, robot_id: UUID, site_id: UUID | None = None) -> Robot | None:
        value = self.robots.get(robot_id)
        if value is None or site_id is None:
            return value
        return value if any(p.site_id == site_id and p.robot_id == robot_id for p in self.placements.values()) else None
    def list_robots(self, site_id: UUID | None = None) -> list[Robot]:
        if site_id is None:
            return list(self.robots.values())
        ids = {p.robot_id for p in self.placements.values() if p.site_id == site_id}
        return [r for r in self.robots.values() if r.id in ids]
    def get_robot_by_serial(self, serial: str) -> Robot | None:
        return next((r for r in self.robots.values() if r.serial == serial), None)
    def get_robot_by_asset_code(self, asset_code: str) -> Robot | None:
        return next((r for r in self.robots.values() if r.asset_code == asset_code), None)

    def put_placement(self, value: Placement) -> None:
        old = self.placements.get(value.id)
        is_shrinking = (
            old is not None and old.placed_at <= value.placed_at
            and (old.removed_at is None or (value.removed_at is not None and value.removed_at <= old.removed_at))
        )
        if not is_shrinking and any(
            p.id != value.id and p.robot_id == value.robot_id
            and (p.removed_at is None or value.placed_at < p.removed_at)
            and (value.removed_at is None or p.placed_at < value.removed_at)
            for p in self.placements.values()
        ):
            raise ResourcesConflictError("thời kỳ bố trí robot bị chồng với một cơ sở khác")
        self.placements[value.id] = value
    def get_placement(self, placement_id: UUID, site_id: UUID | None = None) -> Placement | None:
        value = self.placements.get(placement_id)
        return value if value is not None and (site_id is None or value.site_id == site_id) else None
    def list_placements(self, site_id: UUID) -> list[Placement]: return [p for p in self.placements.values() if p.site_id == site_id]
    def list_all_placements(self, site_id: UUID) -> list[Placement]:
        return [p for p in self.placements.values() if p.site_id == site_id]
    def put_shift(self, value: Shift) -> None: self.shifts[value.id] = value
    def get_shift(self, shift_id: UUID, site_id: UUID | None = None) -> Shift | None:
        value = self.shifts.get(shift_id)
        return value if value is not None and (site_id is None or value.site_id == site_id) else None
    def list_shifts(self, site_id: UUID | None = None) -> list[Shift]:
        return [s for s in self.shifts.values() if site_id is None or s.site_id == site_id]
    def put_roster(self, value: Roster) -> None: self.rosters[value.id] = value
    def list_rosters(self, site_id: UUID) -> list[Roster]: return [r for r in self.rosters.values() if r.site_id == site_id]
    def list_all_rosters(self, site_id: UUID) -> list[Roster]:
        return [r for r in self.rosters.values() if r.site_id == site_id]
    def put_assignment(self, value: Assignment) -> None:
        if value.state in {"assigned", "active"} and any(
            other.id != value.id and other.site_id == value.site_id
            and other.state in {"assigned", "active"}
            and overlaps(value.start_at, value.end_at, other.start_at, other.end_at)
            and (other.employee_id == value.employee_id
                 or (value.robot_id is not None and other.robot_id == value.robot_id))
            for other in self.assignments.values()
        ):
            raise ResourcesConflictError("lịch phân công bị trùng")
        self.assignments[value.id] = value
    def get_assignment(self, site_id: UUID, assignment_id: UUID) -> Assignment | None:
        value = self.assignments.get(assignment_id)
        return value if value is not None and value.site_id == site_id else None
    def list_assignments(self, site_id: UUID) -> list[Assignment]: return [a for a in self.assignments.values() if a.site_id == site_id]
    def list_all_assignments(self, site_id: UUID) -> list[Assignment]:
        return [a for a in self.assignments.values() if a.site_id == site_id]

    def find_run(self, placement_id: UUID, source_id: UUID, external_run: str, site_id: UUID) -> Run | None:
        return next((r for r in self.runs.values() if (r.placement_id, r.source_id, r.external_run) == (placement_id, source_id, external_run)
                     and r.site_id == site_id), None)
    def put_run(self, value: Run) -> None:
        from decimal import Decimal
        from .domain import ResourcesRuleError

        maximum = Decimal("99999999999999.9999")
        for number, name in ((value.area_m2, "diện tích"), (value.minutes, "thời lượng")):
            if number is None:
                continue
            try:
                number = Decimal(number)
                representable = number.is_finite() and abs(number) <= maximum and number == number.quantize(Decimal("0.0001"))
            except Exception:
                representable = False
            if not representable:
                raise ResourcesRuleError(f"{name} không biểu diễn được chính xác trong numeric(18,4)")
        self.runs[value.id] = value
    def list_runs(self, site_id: UUID) -> list[Run]: return [r for r in self.runs.values() if r.site_id == site_id]
    def get_counted_obligation(self, site_id: UUID, obligation_id: UUID) -> UUID | None:
        return self.counted_obligations.get((site_id, obligation_id))
    def mark_obligation_counted(self, site_id: UUID, obligation_id: UUID, run_id: UUID) -> None:
        self.counted_obligations.setdefault((site_id, obligation_id), run_id)

    def unmark_obligation_counted(self, site_id: UUID, obligation_id: UUID, run_id: UUID) -> None:
        key = (site_id, obligation_id)
        if self.counted_obligations.get(key) == run_id:
            self.counted_obligations.pop(key, None)

    def put_rework(self, value: Rework) -> None: self.reworks[value.id] = value
    def get_rework(self, site_id: UUID, rework_id: UUID) -> Rework | None:
        value = self.reworks.get(rework_id)
        return value if value is not None and value.site_id == site_id else None
    def list_reworks(self, site_id: UUID) -> list[Rework]: return [r for r in self.reworks.values() if r.site_id == site_id]
    def put_maintenance(self, value: Maintenance) -> None: self.maintenance[value.id] = value
    def get_maintenance(self, site_id: UUID, maintenance_id: UUID) -> Maintenance | None:
        value = self.maintenance.get(maintenance_id)
        return value if value is not None and value.site_id == site_id else None
    def list_maintenance(self, site_id: UUID) -> list[Maintenance]: return [m for m in self.maintenance.values() if m.site_id == site_id]
    def put_device(self, value: WearableDevice) -> None: self.devices[value.id] = value
    def get_device(self, device_id: UUID, org_id: UUID | None = None) -> WearableDevice | None:
        value = self.devices.get(device_id)
        return value if value is not None and (org_id is None or value.org_id == org_id) else None
    def list_devices(self, org_id: UUID | None = None) -> list[WearableDevice]:
        return [d for d in self.devices.values() if org_id is None or d.org_id == org_id]
    def put_binding(self, value: Binding) -> None: self.bindings[value.id] = value
    def get_binding(self, site_id: UUID, binding_id: UUID) -> Binding | None:
        value = self.bindings.get(binding_id)
        return value if value is not None and value.site_id == site_id else None
    def list_bindings(self, site_id: UUID) -> list[Binding]:
        return [b for b in self.bindings.values() if b.site_id == site_id]
    def put_position(self, value: Position) -> None: self.positions[value.employee_id] = value
    def get_position(self, employee_id: UUID, site_id: UUID | None = None) -> Position | None:
        value = self.positions.get(employee_id)
        return value if value is not None and (site_id is None or value.site_id == site_id) else None
    def list_positions(self, site_id: UUID | None = None) -> list[Position]:
        return [p for p in self.positions.values() if site_id is None or p.site_id == site_id]
    def delete_position(self, employee_id: UUID, site_id: UUID | None = None) -> None:
        value = self.positions.get(employee_id)
        if value is not None and (site_id is None or value.site_id == site_id):
            self.positions.pop(employee_id, None)
    def put_command(self, value: RobotCommand) -> None: self.commands[value.request_id] = value
    def get_command(self, site_id: UUID, request_id: UUID) -> RobotCommand | None:
        value = self.commands.get(request_id)
        return value if value is not None and value.site_id == site_id else None

    def get_command_for_update(self, site_id: UUID, request_id: UUID) -> RobotCommand | None:
        return self.get_command(site_id, request_id)

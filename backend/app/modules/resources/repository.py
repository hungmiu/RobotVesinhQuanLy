"""Repository contract and in-memory adapter for isolated UC 02 tests."""

from __future__ import annotations

from contextlib import AbstractContextManager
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
    Run,
    Shift,
    WearableDevice,
)


class ResourcesRepository(Protocol):
    def transaction(self) -> AbstractContextManager[None]: ...
    def put_employee(self, value: Employee) -> None: ...
    def get_employee(self, employee_id: UUID) -> Employee | None: ...
    def list_employees(self, org_id: UUID) -> list[Employee]: ...
    def get_employee_by_code(self, org_id: UUID, code: str) -> Employee | None: ...
    def put_model(self, value: RobotModel) -> None: ...
    def get_model(self, model_id: UUID) -> RobotModel | None: ...
    def list_models(self) -> list[RobotModel]: ...
    def put_robot(self, value: Robot) -> None: ...
    def get_robot(self, robot_id: UUID) -> Robot | None: ...
    def list_robots(self) -> list[Robot]: ...
    def get_robot_by_serial(self, serial: str) -> Robot | None: ...
    def get_robot_by_asset_code(self, asset_code: str) -> Robot | None: ...
    def put_placement(self, value: Placement) -> None: ...
    def get_placement(self, placement_id: UUID) -> Placement | None: ...
    def list_placements(self, site_id: UUID) -> list[Placement]: ...
    def list_all_placements(self) -> list[Placement]: ...
    def put_shift(self, value: Shift) -> None: ...
    def get_shift(self, shift_id: UUID) -> Shift | None: ...
    def list_shifts(self) -> list[Shift]: ...
    def put_roster(self, value: Roster) -> None: ...
    def list_rosters(self, site_id: UUID) -> list[Roster]: ...
    def list_all_rosters(self) -> list[Roster]: ...
    def put_assignment(self, value: Assignment) -> None: ...
    def get_assignment(self, site_id: UUID, assignment_id: UUID) -> Assignment | None: ...
    def list_assignments(self, site_id: UUID) -> list[Assignment]: ...
    def list_all_assignments(self) -> list[Assignment]: ...
    def find_run(self, placement_id: UUID, source_id: UUID, external_run: str) -> Run | None: ...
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
    def get_device(self, device_id: UUID) -> WearableDevice | None: ...
    def list_devices(self) -> list[WearableDevice]: ...
    def put_binding(self, value: Binding) -> None: ...
    def get_binding(self, site_id: UUID, binding_id: UUID) -> Binding | None: ...
    def list_bindings(self, site_id: UUID | None = None) -> list[Binding]: ...
    def put_position(self, value: Position) -> None: ...
    def get_position(self, employee_id: UUID) -> Position | None: ...
    def list_positions(self) -> list[Position]: ...
    def delete_position(self, employee_id: UUID) -> None: ...
    def put_command(self, value: RobotCommand) -> None: ...
    def get_command(self, site_id: UUID, request_id: UUID) -> RobotCommand | None: ...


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

    def transaction(self) -> AbstractContextManager[None]:
        return self._lock

    def put_employee(self, value: Employee) -> None: self.employees[value.id] = value
    def get_employee(self, employee_id: UUID) -> Employee | None: return self.employees.get(employee_id)
    def list_employees(self, org_id: UUID) -> list[Employee]: return [e for e in self.employees.values() if e.org_id == org_id]
    def get_employee_by_code(self, org_id: UUID, code: str) -> Employee | None:
        return next((e for e in self.employees.values() if e.org_id == org_id and e.code == code), None)

    def put_model(self, value: RobotModel) -> None: self.models[value.id] = value
    def get_model(self, model_id: UUID) -> RobotModel | None: return self.models.get(model_id)
    def list_models(self) -> list[RobotModel]: return list(self.models.values())
    def put_robot(self, value: Robot) -> None: self.robots[value.id] = value
    def get_robot(self, robot_id: UUID) -> Robot | None: return self.robots.get(robot_id)
    def list_robots(self) -> list[Robot]: return list(self.robots.values())
    def get_robot_by_serial(self, serial: str) -> Robot | None:
        return next((r for r in self.robots.values() if r.serial == serial), None)
    def get_robot_by_asset_code(self, asset_code: str) -> Robot | None:
        return next((r for r in self.robots.values() if r.asset_code == asset_code), None)

    def put_placement(self, value: Placement) -> None: self.placements[value.id] = value
    def get_placement(self, placement_id: UUID) -> Placement | None: return self.placements.get(placement_id)
    def list_placements(self, site_id: UUID) -> list[Placement]: return [p for p in self.placements.values() if p.site_id == site_id]
    def list_all_placements(self) -> list[Placement]: return list(self.placements.values())
    def put_shift(self, value: Shift) -> None: self.shifts[value.id] = value
    def get_shift(self, shift_id: UUID) -> Shift | None: return self.shifts.get(shift_id)
    def list_shifts(self) -> list[Shift]: return list(self.shifts.values())
    def put_roster(self, value: Roster) -> None: self.rosters[value.id] = value
    def list_rosters(self, site_id: UUID) -> list[Roster]: return [r for r in self.rosters.values() if r.site_id == site_id]
    def list_all_rosters(self) -> list[Roster]: return list(self.rosters.values())
    def put_assignment(self, value: Assignment) -> None: self.assignments[value.id] = value
    def get_assignment(self, site_id: UUID, assignment_id: UUID) -> Assignment | None:
        value = self.assignments.get(assignment_id)
        return value if value is not None and value.site_id == site_id else None
    def list_assignments(self, site_id: UUID) -> list[Assignment]: return [a for a in self.assignments.values() if a.site_id == site_id]
    def list_all_assignments(self) -> list[Assignment]: return list(self.assignments.values())

    def find_run(self, placement_id: UUID, source_id: UUID, external_run: str) -> Run | None:
        return next((r for r in self.runs.values() if (r.placement_id, r.source_id, r.external_run) == (placement_id, source_id, external_run)), None)
    def put_run(self, value: Run) -> None: self.runs[value.id] = value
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
    def get_device(self, device_id: UUID) -> WearableDevice | None: return self.devices.get(device_id)
    def list_devices(self) -> list[WearableDevice]: return list(self.devices.values())
    def put_binding(self, value: Binding) -> None: self.bindings[value.id] = value
    def get_binding(self, site_id: UUID, binding_id: UUID) -> Binding | None:
        value = self.bindings.get(binding_id)
        return value if value is not None and value.site_id == site_id else None
    def list_bindings(self, site_id: UUID | None = None) -> list[Binding]:
        return [b for b in self.bindings.values() if site_id is None or b.site_id == site_id]
    def put_position(self, value: Position) -> None: self.positions[value.employee_id] = value
    def get_position(self, employee_id: UUID) -> Position | None: return self.positions.get(employee_id)
    def list_positions(self) -> list[Position]: return list(self.positions.values())
    def delete_position(self, employee_id: UUID) -> None: self.positions.pop(employee_id, None)
    def put_command(self, value: RobotCommand) -> None: self.commands[value.request_id] = value
    def get_command(self, site_id: UUID, request_id: UUID) -> RobotCommand | None:
        value = self.commands.get(request_id)
        return value if value is not None and value.site_id == site_id else None

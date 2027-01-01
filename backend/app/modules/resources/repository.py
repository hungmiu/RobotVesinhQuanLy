"""Repository contract and in-memory adapter for isolated UC 02 tests."""

from __future__ import annotations

from contextlib import AbstractContextManager, contextmanager
from contextvars import ContextVar
from dataclasses import replace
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
    ResourcesRuleError,
    Run,
    Shift,
    WearableDevice,
    overlaps,
)


class ResourcesRepository(Protocol):
    def transaction(self) -> AbstractContextManager[None]: ...
    def put_employee(self, value: Employee) -> None: ...
    def get_employee(self, employee_id: UUID, org_id: UUID) -> Employee | None: ...
    def get_site_org_id(self, site_id: UUID) -> UUID | None: ...
    def list_employees(self, org_id: UUID) -> list[Employee]: ...
    def get_employee_by_code(self, org_id: UUID, code: str) -> Employee | None: ...
    def put_model(self, value: RobotModel) -> None: ...
    def get_model(self, model_id: UUID) -> RobotModel | None: ...
    def list_models(self) -> list[RobotModel]: ...
    def put_robot(self, value: Robot) -> None: ...
    def get_robot(self, robot_id: UUID, site_id: UUID) -> Robot | None: ...
    def list_robots(self, site_id: UUID) -> list[Robot]: ...
    def get_robot_by_serial(self, serial: str, site_id: UUID) -> Robot | None: ...
    def get_robot_by_asset_code(self, asset_code: str, site_id: UUID) -> Robot | None: ...
    def put_placement(self, value: Placement) -> None: ...
    def get_placement(self, placement_id: UUID, site_id: UUID) -> Placement | None: ...
    def list_placements(self, site_id: UUID) -> list[Placement]: ...
    def list_all_placements(self, site_id: UUID) -> list[Placement]: ...
    def put_shift(self, value: Shift) -> None: ...
    def get_shift(self, shift_id: UUID, site_id: UUID) -> Shift | None: ...
    def list_shifts(self, site_id: UUID) -> list[Shift]: ...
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
    def get_device(self, device_id: UUID, org_id: UUID) -> WearableDevice | None: ...
    def list_devices(self, org_id: UUID) -> list[WearableDevice]: ...
    def put_binding(self, value: Binding) -> None: ...
    def get_binding(self, site_id: UUID, binding_id: UUID) -> Binding | None: ...
    def list_bindings(self, site_id: UUID) -> list[Binding]: ...
    def put_position(self, value: Position) -> None: ...
    def get_position(self, employee_id: UUID, site_id: UUID) -> Position | None: ...
    def list_positions(self, site_id: UUID) -> list[Position]: ...
    def delete_position(self, employee_id: UUID, site_id: UUID) -> None: ...
    def put_command(self, value: RobotCommand) -> None: ...
    def get_command(self, site_id: UUID, request_id: UUID) -> RobotCommand | None: ...
    def get_command_for_update(self, site_id: UUID, request_id: UUID) -> RobotCommand | None: ...


class InMemoryResourcesRepository:
    """Small atomic adapter; a database implementation must preserve the same keys."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._transaction_depth: ContextVar[int] = ContextVar(f"resources_memory_depth_{id(self)}", default=0)
        self.employees: dict[UUID, Employee] = {}
        self.site_orgs: dict[UUID, UUID] = {}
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
            token = self._transaction_depth.set(self._transaction_depth.get() + 1)
            snapshot = {
                name: dict(getattr(self, name))
                for name in (
                    "employees", "site_orgs", "models", "robots", "placements", "shifts", "rosters", "assignments",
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
            finally:
                self._transaction_depth.reset(token)

    def put_employee(self, value: Employee) -> None: self.employees[value.id] = value
    def get_employee(self, employee_id: UUID, org_id: UUID) -> Employee | None:
        value = self.employees.get(employee_id)
        return value if value is not None and value.org_id == org_id else None
    def get_site_org_id(self, site_id: UUID) -> UUID | None: return self.site_orgs.get(site_id)
    def list_employees(self, org_id: UUID) -> list[Employee]: return [e for e in self.employees.values() if e.org_id == org_id]
    def get_employee_by_code(self, org_id: UUID, code: str) -> Employee | None:
        return next((e for e in self.employees.values() if e.org_id == org_id and e.code == code), None)

    def _remember_site_org(self, site_id: UUID, employee_id: UUID) -> None:
        employee = self.employees.get(employee_id)
        if employee is None:
            raise ResourcesRuleError("nhân viên không tồn tại")
        existing_org = self.site_orgs.get(site_id)
        if existing_org is not None and existing_org != employee.org_id:
            raise ResourcesRuleError("nhân viên không thuộc tổ chức của cơ sở")
        self.site_orgs[site_id] = employee.org_id

    def put_model(self, value: RobotModel) -> None: self.models[value.id] = value
    def get_model(self, model_id: UUID) -> RobotModel | None: return self.models.get(model_id)
    def list_models(self) -> list[RobotModel]: return list(self.models.values())
    def put_robot(self, value: Robot) -> None:
        if any(r.id != value.id and (r.serial == value.serial or r.asset_code == value.asset_code)
               for r in self.robots.values()):
            raise ResourcesConflictError("số sê-ri hoặc mã tài sản đã tồn tại")
        self.robots[value.id] = value
    def get_robot(self, robot_id: UUID, site_id: UUID) -> Robot | None:
        value = self.robots.get(robot_id)
        return value if value is not None and any(
            p.site_id == site_id and p.robot_id == robot_id for p in self.placements.values()
        ) else None
    def list_robots(self, site_id: UUID) -> list[Robot]:
        ids = {p.robot_id for p in self.placements.values() if p.site_id == site_id}
        return [r for r in self.robots.values() if r.id in ids]
    def get_robot_by_serial(self, serial: str, site_id: UUID) -> Robot | None:
        ids = {r.id for r in self.list_robots(site_id)}
        return next((r for r in self.robots.values() if r.id in ids and r.serial == serial), None)
    def get_robot_by_asset_code(self, asset_code: str, site_id: UUID) -> Robot | None:
        ids = {r.id for r in self.list_robots(site_id)}
        return next((r for r in self.robots.values() if r.id in ids and r.asset_code == asset_code), None)

    def put_placement(self, value: Placement) -> None:
        if value.robot_id not in self.robots:
            raise ResourcesRuleError("robot không tồn tại")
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
    def get_placement(self, placement_id: UUID, site_id: UUID) -> Placement | None:
        value = self.placements.get(placement_id)
        return value if value is not None and value.site_id == site_id else None
    def list_placements(self, site_id: UUID) -> list[Placement]: return [p for p in self.placements.values() if p.site_id == site_id]
    def list_all_placements(self, site_id: UUID) -> list[Placement]:
        return [p for p in self.placements.values() if p.site_id == site_id]
    def put_shift(self, value: Shift) -> None: self.shifts[value.id] = value
    def get_shift(self, shift_id: UUID, site_id: UUID) -> Shift | None:
        value = self.shifts.get(shift_id)
        return value if value is not None and value.site_id == site_id else None
    def list_shifts(self, site_id: UUID) -> list[Shift]:
        return [s for s in self.shifts.values() if s.site_id == site_id]
    def put_roster(self, value: Roster) -> None:
        shift = self.shifts.get(value.shift_id)
        if shift is None or shift.site_id != value.site_id:
            raise ResourcesRuleError("ca không thuộc cơ sở")
        self._remember_site_org(value.site_id, value.employee_id)
        self.rosters[value.id] = value
    def list_rosters(self, site_id: UUID) -> list[Roster]: return [r for r in self.rosters.values() if r.site_id == site_id]
    def list_all_rosters(self, site_id: UUID) -> list[Roster]:
        return [r for r in self.rosters.values() if r.site_id == site_id]
    def put_assignment(self, value: Assignment) -> None:
        shift = self.shifts.get(value.shift_id)
        if shift is None or shift.site_id != value.site_id:
            raise ResourcesRuleError("ca không thuộc cơ sở")
        if value.robot_id is not None and not any(
            placement.site_id == value.site_id and placement.robot_id == value.robot_id
            and placement.placed_at < value.end_at
            and (placement.removed_at is None or value.start_at < placement.removed_at)
            for placement in self.placements.values()
        ):
            raise ResourcesRuleError("robot không thuộc cơ sở trong thời gian phân công")
        if value.state in {"assigned", "active"} and any(
            other.id != value.id and other.site_id == value.site_id
            and other.state in {"assigned", "active"}
            and overlaps(value.start_at, value.end_at, other.start_at, other.end_at)
            and (other.employee_id == value.employee_id
                 or (value.robot_id is not None and other.robot_id == value.robot_id))
            for other in self.assignments.values()
        ):
            raise ResourcesConflictError("lịch phân công bị trùng")
        self._remember_site_org(value.site_id, value.employee_id)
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
        previous = self.runs.get(value.id)
        previous_assignment = self.assignments.get(previous.assignment_id) if previous and previous.assignment_id else None
        assignment = self.assignments.get(value.assignment_id) if value.assignment_id else None
        previous_obligation = previous_assignment.obligation_id if previous_assignment else None
        obligation = assignment.obligation_id if assignment else None
        if previous_obligation is not None and previous_obligation != obligation:
            key = (value.site_id, previous_obligation)
            if self.counted_obligations.get(key) == value.id:
                self.counted_obligations.pop(key, None)
        complete = value.status.lower() in {"complete", "completed", "success", "succeeded"}
        should_count = bool(value.obligation_recorded and obligation is not None and value.end_at is not None and complete)
        key = (value.site_id, obligation) if obligation is not None else None
        if should_count and key is not None:
            self.counted_obligations.setdefault(key, value.id)
            recorded = self.counted_obligations.get(key) == value.id
        else:
            for old_key, run_id in list(self.counted_obligations.items()):
                if run_id == value.id:
                    self.counted_obligations.pop(old_key, None)
            recorded = False
        self.runs[value.id] = replace(value, obligation_recorded=recorded)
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
    def put_maintenance(self, value: Maintenance) -> None:
        placement = self.placements.get(value.placement_id)
        if placement is None or placement.site_id != value.site_id:
            raise ResourcesRuleError("robot placement không thuộc cơ sở")
        self._remember_site_org(value.site_id, value.technician_id)
        self.maintenance[value.id] = value
    def get_maintenance(self, site_id: UUID, maintenance_id: UUID) -> Maintenance | None:
        value = self.maintenance.get(maintenance_id)
        return value if value is not None and value.site_id == site_id else None
    def list_maintenance(self, site_id: UUID) -> list[Maintenance]: return [m for m in self.maintenance.values() if m.site_id == site_id]
    def put_device(self, value: WearableDevice) -> None: self.devices[value.id] = value
    def get_device(self, device_id: UUID, org_id: UUID) -> WearableDevice | None:
        value = self.devices.get(device_id)
        return value if value is not None and value.org_id == org_id else None
    def list_devices(self, org_id: UUID) -> list[WearableDevice]:
        return [d for d in self.devices.values() if d.org_id == org_id]
    def put_binding(self, value: Binding) -> None:
        employee = self.employees.get(value.employee_id)
        device = self.devices.get(value.device_id)
        shift = self.shifts.get(value.shift_id)
        if employee is None or device is None or shift is None or shift.site_id != value.site_id or device.org_id != employee.org_id:
            raise ResourcesRuleError("nhân viên, thiết bị hoặc ca không thuộc phạm vi cơ sở")
        self._remember_site_org(value.site_id, value.employee_id)
        self.bindings[value.id] = value
    def get_binding(self, site_id: UUID, binding_id: UUID) -> Binding | None:
        value = self.bindings.get(binding_id)
        return value if value is not None and value.site_id == site_id else None
    def list_bindings(self, site_id: UUID) -> list[Binding]:
        return [b for b in self.bindings.values() if b.site_id == site_id]
    def put_position(self, value: Position) -> None:
        binding = self.bindings.get(value.binding_id)
        if (binding is None or binding.site_id != value.site_id or binding.employee_id != value.employee_id
                or binding.device_id != value.source_id):
            raise ResourcesRuleError("vị trí không khớp binding, nhân viên, thiết bị hoặc cơ sở")
        self._remember_site_org(value.site_id, value.employee_id)
        self.positions[value.employee_id] = value
    def get_position(self, employee_id: UUID, site_id: UUID) -> Position | None:
        value = self.positions.get(employee_id)
        return value if value is not None and value.site_id == site_id else None
    def list_positions(self, site_id: UUID) -> list[Position]:
        return [p for p in self.positions.values() if p.site_id == site_id]
    def delete_position(self, employee_id: UUID, site_id: UUID) -> None:
        value = self.positions.get(employee_id)
        if value is not None and value.site_id == site_id:
            self.positions.pop(employee_id, None)
    def put_command(self, value: RobotCommand) -> None: self.commands[value.request_id] = value
    def get_command(self, site_id: UUID, request_id: UUID) -> RobotCommand | None:
        value = self.commands.get(request_id)
        return value if value is not None and value.site_id == site_id else None

    def get_command_for_update(self, site_id: UUID, request_id: UUID) -> RobotCommand | None:
        if self._transaction_depth.get() == 0:
            raise RuntimeError("get_command_for_update requires an active repository transaction")
        return self.get_command(site_id, request_id)

"""Use case orchestration for robot and employee resources (UC 02)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Protocol
from uuid import UUID, uuid4

from .domain import (
    Assignment,
    Binding,
    BindingState,
    Employee,
    Maintenance,
    Placement,
    Position,
    Rework,
    ReworkState,
    ResourcesConflictError,
    Robot,
    RobotCommand,
    RobotModel,
    Roster,
    Run,
    Shift,
    WearableDevice,
    overlaps,
)
from .repository import ResourcesRepository


MAX_POSITION_TTL = timedelta(minutes=5)
ROBOT_COMMAND_ACTIONS = frozenset({"start", "pause", "resume", "stop"})


class ResourcesNotFoundError(LookupError):
    """The requested resource is outside the caller's site or does not exist."""


class ResourcesForbiddenError(PermissionError):
    """The caller is authenticated but is not assigned to this resource operation."""


class CommandUnavailableError(RuntimeError):
    """Robot command integration is not configured and explicitly enabled."""


class ResourcesUnavailableError(RuntimeError):
    """A transient PostgreSQL failure blocked a resource operation."""

    def __init__(self, retryable: bool = False):
        super().__init__("dịch vụ nguồn lực tạm thời không khả dụng")
        self.retryable = retryable


class RobotCommandAdapter(Protocol):
    """Partner adapter contract; this module intentionally ships no network client."""

    def submit(self, *, placement: Placement, request_id: UUID, action: str) -> str | None: ...

    def lookup(self, *, placement: Placement, request_id: UUID) -> str | None: ...


class RobotCapabilityVerifier(Protocol):
    """Resolve a model capability and vendor action against verified site configuration."""

    def is_verified(
        self, *, site_id: UUID, model_id: UUID, capability: str, action: str,
    ) -> bool: ...


@dataclass(frozen=True)
class RobotAvailability:
    robot_id: UUID
    state: str
    available: bool
    blocked_reason: str | None
    maintenance_id: UUID | None = None


class ResourcesService:
    def __init__(
        self,
        repository: ResourcesRepository,
        *,
        commands_enabled: bool = False,
        command_adapter: RobotCommandAdapter | None = None,
        command_capability_verifier: RobotCapabilityVerifier | None = None,
    ) -> None:
        self.repository = repository
        self.commands_enabled = commands_enabled
        self.command_adapter = command_adapter
        self.command_capability_verifier = command_capability_verifier

    # UC 02.01: source resource catalog and placement history.
    def add_employee(self, employee: Employee) -> Employee:
        self._required(employee.code, "mã nhân viên")
        self._required(employee.name, "tên nhân viên")
        with self.repository.transaction():
            if self.repository.get_employee_by_code(employee.org_id, employee.code):
                raise ResourcesConflictError("mã nhân viên đã tồn tại trong tổ chức")
            self.repository.put_employee(employee)
        return employee

    def add_model(self, model: RobotModel) -> RobotModel:
        self._required(model.code, "mã model")
        self._required(model.machine_type, "loại máy")
        with self.repository.transaction():
            if any(m.vendor_id == model.vendor_id and m.code == model.code for m in self.repository.list_models()):
                raise ResourcesConflictError("mã model đã tồn tại với hãng")
            self.repository.put_model(model)
        return model

    def add_robot(self, robot: Robot, *, site_id: UUID) -> Robot:
        self._required(robot.serial, "số sê-ri")
        self._required(robot.asset_code, "mã tài sản")
        self._model(robot.model_id)
        with self.repository.transaction():
            serial_owner = self.repository.get_robot_by_serial(robot.serial, site_id)
            asset_owner = self.repository.get_robot_by_asset_code(robot.asset_code, site_id)
            if serial_owner is not None and serial_owner.model_id == robot.model_id:
                raise ResourcesConflictError("số sê-ri đã tồn tại với model")
            if asset_owner is not None:
                raise ResourcesConflictError("mã tài sản đã tồn tại")
            self.repository.put_robot(robot)
        return robot

    def place_robot(
        self, *, site_id: UUID, robot_id: UUID, local_code: str, vendor_ref: str, at: datetime
    ) -> Placement:
        self._required(local_code, "mã máy tại cơ sở")
        self._required(vendor_ref, "mã máy hãng")
        self._aware(at, "thời điểm bố trí")
        with self.repository.transaction():
            for old in self.repository.list_placements(site_id):
                if old.robot_id == robot_id and old.removed_at is None:
                    if at <= old.placed_at:
                        raise ResourcesConflictError("thời điểm điều chuyển phải sau thời điểm bố trí hiện tại")
                    self.repository.put_placement(replace(old, removed_at=at))
            placement = Placement(uuid4(), site_id, robot_id, local_code, vendor_ref, at)
            self.repository.put_placement(placement)
        return placement

    def withdraw_placement(self, site_id: UUID, placement_id: UUID, *, at: datetime) -> Placement:
        self._aware(at, "thời điểm rút bố trí")
        with self.repository.transaction():
            placement = self._placement(site_id, placement_id)
            if placement.removed_at is not None:
                raise ResourcesConflictError("bố trí robot đã được rút")
            if at <= placement.placed_at:
                raise ResourcesConflictError("thời điểm rút phải sau thời điểm bố trí")
            updated = replace(placement, removed_at=at)
            self.repository.put_placement(updated)
        return updated

    def add_shift(self, shift: Shift) -> Shift:
        with self.repository.transaction():
            if self.repository.get_shift(shift.id, shift.site_id) is not None:
                raise ResourcesConflictError("ca đã tồn tại")
            self.repository.put_shift(shift)
        return shift

    def add_roster(self, roster: Roster, *, org_id: UUID) -> Roster:
        employee = self.repository.get_employee(roster.employee_id, org_id)
        if employee is None:
            raise ResourcesNotFoundError("không tìm thấy nhân viên trong tổ chức")
        shift = self._shift(roster.shift_id, roster.site_id)
        if shift.site_id != roster.site_id or employee.state != "active":
            raise ResourcesConflictError("nhân viên hoặc ca không hợp lệ tại cơ sở")
        self._window(roster.start_at, roster.end_at, "lịch trực")
        if roster.start_at < shift.start_at or roster.end_at > shift.end_at:
            raise ResourcesConflictError("lịch trực phải nằm trong ca")
        with self.repository.transaction():
            if any(
                r.employee_id == roster.employee_id and r.state == "active"
                and overlaps(roster.start_at, roster.end_at, r.start_at, r.end_at)
                for r in self.repository.list_all_rosters(roster.site_id)
            ):
                raise ResourcesConflictError("lịch trực nhân viên bị trùng")
            self.repository.put_roster(roster)
        return roster

    def list_employees(
        self, org_id: UUID, *, site_id: UUID | None = None, now: datetime | None = None,
    ) -> list[Employee]:
        employees = self.repository.list_employees(org_id)
        if site_id is None:
            return employees
        if now is None:
            raise ValueError("cần thời điểm máy chủ để lọc nhân viên theo cơ sở")
        self._aware(now, "thời điểm lọc nhân viên")
        rostered_ids = {
            roster.employee_id
            for roster in self.repository.list_rosters(site_id)
            if roster.state == "active" and roster.start_at <= now < roster.end_at
        }
        return [employee for employee in employees if employee.id in rostered_ids]

    def employee_for_user(self, org_id: UUID, user_id: UUID) -> Employee:
        matches = [employee for employee in self.repository.list_employees(org_id) if employee.user_id == user_id]
        if not matches:
            raise ResourcesNotFoundError("không tìm thấy hồ sơ nhân viên cho tài khoản tại tổ chức")
        if len(matches) > 1:
            raise ResourcesConflictError("tài khoản có nhiều hồ sơ nhân viên trong tổ chức")
        return matches[0]

    def list_robots(self, site_id: UUID) -> list[Robot]:
        return self.repository.list_robots(site_id)

    def list_models(self) -> list[RobotModel]:
        return self.repository.list_models()

    def list_placements(self, site_id: UUID) -> list[Placement]:
        return self.repository.list_placements(site_id)

    def list_shifts(self, site_id: UUID) -> list[Shift]:
        return self.repository.list_shifts(site_id)

    def machine_type_for_robot(self, site_id: UUID, robot_id: UUID) -> str:
        """Resolve inventory compatibility from a robot placed at this site."""
        placements = [
            p for p in self.repository.list_placements(site_id)
            if p.robot_id == robot_id and p.removed_at is None
        ]
        if not placements:
            raise ResourcesNotFoundError("không tìm thấy robot trong cơ sở")
        robot = self._robot(robot_id, site_id)
        return self._model(robot.model_id).machine_type

    def robot_capabilities_for_site(self, site_id: UUID, robot_id: UUID) -> frozenset[str]:
        self.machine_type_for_robot(site_id, robot_id)
        return self._model(self._robot(robot_id, site_id).model_id).capabilities

    # UC 02.02: schedules must fit both the shift and the employee's roster.
    def create_assignment(
        self,
        *,
        site_id: UUID,
        item_id: UUID,
        employee_id: UUID,
        robot_id: UUID | None,
        shift_id: UUID,
        start_at: datetime,
        end_at: datetime,
        required_skill: str | None,
        required_capability: str | None,
        assigned_by: UUID,
        obligation_id: UUID | None = None,
        _ignore_assignment_id: UUID | None = None,
    ) -> Assignment:
        self._window(start_at, end_at, "phân công")
        employee = self._employee(employee_id, site_id)
        shift = self._shift(shift_id, site_id)
        if shift.site_id != site_id or start_at < shift.start_at or end_at > shift.end_at:
            raise ResourcesConflictError("thời gian phân công phải nằm trong ca tại cơ sở")
        if employee.state != "active":
            raise ResourcesConflictError("nhân viên không ở trạng thái sẵn sàng")
        if required_skill and required_skill not in employee.skills:
            raise ResourcesConflictError("nhân viên không có kỹ năng yêu cầu")
        if not any(
            roster.employee_id == employee_id and roster.shift_id == shift_id and roster.site_id == site_id
            and roster.state == "active" and roster.start_at <= start_at and roster.end_at >= end_at
            for roster in self.repository.list_rosters(site_id)
        ):
            raise ResourcesConflictError("nhân viên không có lịch trực trong khung giờ này")
        if robot_id is not None:
            robot = self._robot(robot_id, site_id)
            if robot.state not in {"ready", "available", "active"}:
                raise ResourcesConflictError("robot không sẵn sàng nhận việc")
            model = self._model(robot.model_id)
            if required_capability and required_capability not in model.capabilities:
                raise ResourcesConflictError("robot không có chức năng yêu cầu")
            if not any(
                p.robot_id == robot_id and p.placed_at <= start_at
                and (p.removed_at is None or p.removed_at >= end_at)
                for p in self.repository.list_placements(site_id)
            ):
                raise ResourcesConflictError("robot không được bố trí tại cơ sở trong thời gian này")
        with self.repository.transaction():
            if robot_id is not None and any(
                m.placement_id in {p.id for p in self.repository.list_placements(site_id) if p.robot_id == robot_id}
                and m.state != "closed"
                for m in self.repository.list_maintenance(site_id)
            ):
                raise ResourcesConflictError("robot đang bảo trì")
            for old in self.repository.list_all_assignments(site_id):
                if old.id == _ignore_assignment_id:
                    continue
                if old.state not in {"assigned", "active"} or not overlaps(start_at, end_at, old.start_at, old.end_at):
                    continue
                if old.employee_id == employee_id or (robot_id is not None and old.robot_id == robot_id):
                    raise ResourcesConflictError("lịch phân công bị trùng")
            assignment = Assignment(
                uuid4(), site_id, item_id, employee_id, robot_id, shift_id,
                start_at, end_at, required_skill, required_capability, assigned_by, obligation_id,
            )
            self.repository.put_assignment(assignment)
        return assignment

    def reassign(
        self, site_id: UUID, assignment_id: UUID, *, employee_id: UUID, robot_id: UUID | None,
        assigned_by: UUID,
    ) -> Assignment:
        old = self._assignment(site_id, assignment_id)
        with self.repository.transaction():
            self.repository.put_assignment(replace(old, state="handed_over"))
            created = self.create_assignment(
                site_id=old.site_id, item_id=old.item_id, employee_id=employee_id, robot_id=robot_id,
                shift_id=old.shift_id, start_at=old.start_at, end_at=old.end_at,
                required_skill=old.required_skill, required_capability=old.required_capability,
                assigned_by=assigned_by, obligation_id=old.obligation_id,
                _ignore_assignment_id=old.id,
            )
            return created

    def list_assignments(self, site_id: UUID) -> list[Assignment]:
        return self.repository.list_assignments(site_id)

    # UC 02.03: stable vendor key, idempotent updates, and single obligation count.
    def record_run(
        self,
        site_id: UUID,
        placement_id: UUID,
        source_id: UUID,
        external_run: str,
        start_at: datetime,
        end_at: datetime | None,
        status: str,
        area_m2: Decimal | None,
        minutes: Decimal | int | None,
        warning: bool,
        *,
        actor_id: UUID,
        assignment_id: UUID | None = None,
    ) -> Run:
        self._required(external_run, "mã lượt")
        self._required(status, "trạng thái lượt")
        self._aware(start_at, "thời điểm bắt đầu lượt")
        if end_at is not None:
            self._aware(end_at, "thời điểm kết thúc lượt")
            if end_at < start_at:
                raise ResourcesConflictError("thời điểm kết thúc lượt trước khi bắt đầu")
        if area_m2 is not None and area_m2 < 0 or minutes is not None and Decimal(minutes) < 0:
            raise ResourcesConflictError("diện tích và thời lượng không được âm")
        placement = self._placement(site_id, placement_id)
        if start_at < placement.placed_at or (placement.removed_at is not None and start_at >= placement.removed_at):
            raise ResourcesConflictError("lượt chạy nằm ngoài thời kỳ bố trí robot")
        assignment = self._assignment(site_id, assignment_id) if assignment_id is not None else None
        if assignment is not None:
            self._require_assignment_actor(assignment, actor_id)
        if assignment is not None and (
            assignment.robot_id != placement.robot_id
            or not overlaps(
                assignment.start_at, assignment.end_at,
                start_at, end_at or start_at + timedelta(microseconds=1),
            )
        ):
            raise ResourcesConflictError("lượt chạy không khớp robot hoặc thời gian phân công")
        with self.repository.transaction():
            existing = self.repository.find_run(placement_id, source_id, external_run, site_id)
            if existing is not None:
                if existing.site_id != site_id:
                    raise ResourcesConflictError("mã lượt đã tồn tại ngoài cơ sở hiện tại")
                if existing.assignment_id is not None and assignment is not None and existing.assignment_id != assignment.id:
                    raise ResourcesConflictError("lượt chạy đã ghép với một phân công khác")
                linked_assignment = assignment or (
                    self.repository.get_assignment(site_id, existing.assignment_id)
                    if existing.assignment_id else None
                )
                if linked_assignment is not None:
                    self._require_assignment_actor(linked_assignment, actor_id)
                updated = replace(
                    existing, start_at=start_at, end_at=end_at, status=status, area_m2=area_m2,
                    minutes=Decimal(minutes) if minutes is not None else None, warning=warning,
                    assignment_id=linked_assignment.id if linked_assignment else existing.assignment_id,
                    needs_reconciliation=linked_assignment is None,
                )
                self.repository.put_run(updated)
                if linked_assignment is not None:
                    updated = self._count_run_obligation(updated, linked_assignment)
                return updated
            run = Run(
                uuid4(), site_id, placement_id, source_id, external_run, start_at, end_at, status,
                area_m2, Decimal(minutes) if minutes is not None else None, warning,
                assignment.id if assignment else None, assignment is None, False,
            )
            self.repository.put_run(run)
            return self._count_run_obligation(run, assignment) if assignment is not None else run

    def reconcile_run(self, site_id: UUID, run_id: UUID, assignment_id: UUID, *, actor_id: UUID) -> Run:
        run = next((r for r in self.repository.list_runs(site_id) if r.id == run_id), None)
        if run is None:
            raise ResourcesNotFoundError("không tìm thấy lượt chạy trong cơ sở")
        assignment = self._assignment(site_id, assignment_id)
        if run.assignment_id is not None and run.assignment_id != assignment.id:
            raise ResourcesConflictError("lượt chạy đã ghép với một phân công khác")
        self._require_assignment_actor(assignment, actor_id)
        placement = self._placement(site_id, run.placement_id)
        if assignment.robot_id != placement.robot_id or not overlaps(
            assignment.start_at, assignment.end_at,
            run.start_at, run.end_at or run.start_at + timedelta(microseconds=1),
        ):
            raise ResourcesConflictError("lượt chạy không khớp robot hoặc thời gian phân công")
        with self.repository.transaction():
            updated = replace(run, assignment_id=assignment.id, needs_reconciliation=False)
            self.repository.put_run(updated)
            return self._count_run_obligation(updated, assignment)

    def list_runs(self, site_id: UUID) -> list[Run]:
        return self.repository.list_runs(site_id)

    def counted_obligations(self, site_id: UUID) -> set[UUID]:
        return {
            assignment.obligation_id
            for assignment in self.repository.list_assignments(site_id)
            if assignment.obligation_id is not None
            and self.repository.get_counted_obligation(site_id, assignment.obligation_id) is not None
        }

    # UC 02.05: keep rework history separate from the original obligation.
    def open_rework(self, site_id: UUID, assignment_id: UUID, location: str, reason: str, *, created_by: UUID) -> Rework:
        self._assignment(site_id, assignment_id)
        self._required(location, "vị trí bỏ sót")
        self._required(reason, "lý do bỏ sót")
        row = Rework(uuid4(), site_id, assignment_id, location.strip(), reason.strip(), created_by)
        self.repository.put_rework(row)
        return row

    def assign_rework(self, site_id: UUID, rework_id: UUID, *, handler_id: UUID, assigned_by: UUID) -> Rework:
        del assigned_by
        row = self._rework(site_id, rework_id)
        if row.state not in {ReworkState.OPEN, ReworkState.ASSIGNED}:
            raise ResourcesConflictError("phần bổ sung không ở trạng thái chờ giao")
        self._employee(handler_id, site_id)
        updated = replace(row, handler_id=handler_id, state=ReworkState.ASSIGNED)
        self.repository.put_rework(updated)
        return updated

    def complete_rework(
        self, site_id: UUID, rework_id: UUID, *, completed_by: UUID, completed_by_user_id: UUID | None = None,
    ) -> Rework:
        row = self._rework(site_id, rework_id)
        employee = self._employee(completed_by, site_id)
        if (
            row.state is not ReworkState.ASSIGNED or row.handler_id != employee.id
            or (completed_by_user_id is not None and employee.user_id != completed_by_user_id)
        ):
            raise ResourcesConflictError("chỉ người được giao mới có thể báo hoàn tất")
        updated = replace(row, completed_by=employee.id, state=ReworkState.WAITING_REVIEW)
        self.repository.put_rework(updated)
        return updated

    def verify_rework(
        self, site_id: UUID, rework_id: UUID, *, reviewer_id: UUID, passed: bool,
        reviewer_user_id: UUID | None = None,
    ) -> Rework:
        row = self._rework(site_id, rework_id)
        if row.state is not ReworkState.WAITING_REVIEW:
            raise ResourcesConflictError("phần bổ sung chưa sẵn sàng để kiểm tra")
        completed_employee = self._employee(row.completed_by, site_id) if row.completed_by is not None else None
        reviewer_is_worker = (
            reviewer_id == row.completed_by
            or (
                completed_employee is not None
                and reviewer_user_id is not None
                and completed_employee.user_id == reviewer_user_id
            )
        )
        if reviewer_is_worker:
            raise ResourcesConflictError("người thực hiện không thể tự duyệt kết quả")
        state = ReworkState.VERIFIED if passed else ReworkState.OPEN
        updated = replace(row, reviewer_id=reviewer_id, state=state)
        self.repository.put_rework(updated)
        return updated

    def list_reworks(self, site_id: UUID) -> list[Rework]:
        return self.repository.list_reworks(site_id)

    # UC 02.06: maintenance is an independent scheduling lock.
    def open_maintenance(self, site_id: UUID, placement_id: UUID, technician_id: UUID, reason: str) -> Maintenance:
        self._placement(site_id, placement_id)
        self._required(reason, "lý do bảo trì")
        with self.repository.transaction():
            if any(m.placement_id == placement_id and m.state != "closed" for m in self.repository.list_maintenance(site_id)):
                raise ResourcesConflictError("robot đã có hồ sơ bảo trì đang mở")
            row = Maintenance(uuid4(), site_id, placement_id, technician_id, reason.strip())
            self.repository.put_maintenance(row)
        return row

    def record_maintenance_test(
        self, site_id: UUID, maintenance_id: UUID, *, technician_id: UUID, result: str
    ) -> Maintenance:
        row = self._maintenance(site_id, maintenance_id)
        if row.technician_id != technician_id or row.state != "open":
            raise ResourcesConflictError("kỹ thuật viên hoặc trạng thái hồ sơ không hợp lệ")
        if result not in {"pass", "fail"}:
            raise ResourcesConflictError("kết quả chạy thử phải là pass hoặc fail")
        updated = replace(row, test_result=result, state="tested")
        self.repository.put_maintenance(updated)
        return updated

    def accept_maintenance(self, site_id: UUID, maintenance_id: UUID, *, accepted_by: UUID) -> Maintenance:
        row = self._maintenance(site_id, maintenance_id)
        if row.state != "tested" or row.test_result != "pass":
            raise ResourcesConflictError("chỉ nhận bàn giao sau khi chạy thử đạt")
        if accepted_by == row.technician_id:
            raise ResourcesConflictError("người chạy thử không thể tự nhận bàn giao")
        updated = replace(row, state="closed", returned_at=datetime.now().astimezone(), accepted_by=accepted_by)
        self.repository.put_maintenance(updated)
        return updated

    def list_maintenance(self, site_id: UUID) -> list[Maintenance]:
        return self.repository.list_maintenance(site_id)

    def robot_availability(self, site_id: UUID, robot_id: UUID) -> RobotAvailability:
        robot = self._robot(robot_id, site_id)
        placement = next((
            p for p in self.repository.list_placements(site_id)
            if p.robot_id == robot_id and p.removed_at is None
        ), None)
        if placement is None:
            return RobotAvailability(robot_id, robot.state, False, "robot không được bố trí tại cơ sở")
        maintenance = next((
            row for row in self.repository.list_maintenance(site_id)
            if row.placement_id == placement.id and row.state != "closed"
        ), None)
        if maintenance is not None:
            return RobotAvailability(robot_id, robot.state, False, "robot đang bảo trì", maintenance.id)
        available = robot.state in {"ready", "available", "active"}
        return RobotAvailability(
            robot_id, robot.state, available,
            None if available else "trạng thái robot không cho phép nhận việc",
        )

    def update_robot_state(self, site_id: UUID, robot_id: UUID, *, state: str) -> Robot:
        self.machine_type_for_robot(site_id, robot_id)
        if state not in {"ready", "available", "active", "offline", "damaged", "retired"}:
            raise ResourcesConflictError("trạng thái robot không hợp lệ")
        updated = replace(self._robot(robot_id, site_id), state=state)
        self.repository.put_robot(updated)
        return updated

    # UC 02.07: a binding is only valid inside its shift window.
    def add_device(self, device: WearableDevice) -> WearableDevice:
        self._required(device.serial, "mã thiết bị")
        self._required(device.kind, "loại thiết bị")
        with self.repository.transaction():
            if any(d.org_id == device.org_id and d.serial == device.serial for d in self.repository.list_devices(device.org_id)):
                raise ResourcesConflictError("mã thiết bị đã tồn tại trong tổ chức")
            self.repository.put_device(device)
        return device

    def bind_device(
        self, *, site_id: UUID, device_id: UUID, employee_id: UUID, shift_id: UUID,
        start_at: datetime, end_at: datetime, issued_by: UUID,
    ) -> Binding:
        self._window(start_at, end_at, "phiên thiết bị")
        employee = self._employee(employee_id, site_id)
        device = self.repository.get_device(device_id, employee.org_id)
        if device is None:
            raise ResourcesConflictError("thiết bị và nhân viên phải thuộc cùng tổ chức")
        shift = self._shift(shift_id, site_id)
        if device.state != "ready" or employee.state != "active" or shift.site_id != site_id:
            raise ResourcesConflictError("thiết bị, nhân viên hoặc ca không sẵn sàng")
        if device.org_id != employee.org_id:
            raise ResourcesConflictError("thiết bị và nhân viên phải thuộc cùng tổ chức")
        if start_at < shift.start_at or end_at > shift.end_at:
            raise ResourcesConflictError("phiên thiết bị phải nằm trong ca")
        with self.repository.transaction():
            if any(
                b.state is BindingState.ACTIVE and overlaps(start_at, end_at, b.start_at, b.end_at)
                and (b.device_id == device_id or b.employee_id == employee_id)
                for b in self.repository.list_bindings(site_id)
            ):
                raise ResourcesConflictError("người hoặc thiết bị đã được gán trong khung giờ này")
            row = Binding(uuid4(), site_id, device_id, employee_id, shift_id, start_at, end_at, issued_by)
            self.repository.put_binding(row)
        return row

    def return_device(
        self, site_id: UUID, binding_id: UUID, *, actor_id: UUID, returned_at: datetime,
        lost: bool = False, allow_any: bool = False,
    ) -> Binding:
        self._aware(returned_at, "thời điểm thu hồi")
        row = self._binding(site_id, binding_id)
        employee = self._employee(row.employee_id, site_id)
        if not allow_any:
            if employee.user_id is None or employee.user_id != actor_id:
                raise ResourcesForbiddenError("chỉ người giữ phiên thiết bị mới được thu hồi")
        if row.state is not BindingState.ACTIVE or returned_at <= row.start_at:
            raise ResourcesConflictError("phiên thiết bị không thể thu hồi tại thời điểm này")
        updated = replace(
            row, end_at=min(row.end_at, returned_at), returned_at=returned_at,
            state=BindingState.LOST if lost else BindingState.RETURNED,
        )
        self.repository.put_binding(updated)
        if lost:
            device = self._device(row.device_id, employee.org_id)
            self.repository.put_device(replace(device, state="lost"))
        self.repository.delete_position(row.employee_id, site_id)
        return updated

    def list_bindings(self, site_id: UUID, *, employee_id: UUID | None = None) -> list[Binding]:
        bindings = self.repository.list_bindings(site_id)
        if employee_id is None:
            return bindings
        return [binding for binding in bindings if binding.employee_id == employee_id]

    # UC 02.08: accept only coarse, already mapped identifiers; coordinates are not modeled.
    def ingest_position(
        self, *, site_id: UUID, binding_id: UUID, source_id: UUID, floor_id: UUID,
        zone_id: UUID | None, map_id: UUID | None, calibrated: bool,
        precision: str, measured_at: datetime, received_at: datetime, expires_at: datetime,
        actor_id: UUID,
    ) -> Position | None:
        self._aware(measured_at, "thời điểm đo")
        self._aware(received_at, "thời điểm nhận")
        self._aware(expires_at, "hạn vị trí")
        binding = self._binding(site_id, binding_id)
        employee = self._employee(binding.employee_id, site_id)
        if employee.user_id is None or employee.user_id != actor_id:
            raise ResourcesForbiddenError("chỉ chủ sở hữu phiên thiết bị mới được gửi vị trí")
        if source_id != binding.device_id:
            raise ResourcesConflictError("nguồn vị trí không khớp thiết bị của phiên gán")
        if self._device(binding.device_id, employee.org_id).state != "ready":
            raise ResourcesConflictError("thiết bị gửi vị trí không hoạt động")
        if (
            binding.state is not BindingState.ACTIVE
            or not (binding.start_at <= measured_at < binding.end_at)
            or not (binding.start_at <= received_at < binding.end_at)
        ):
            raise ResourcesConflictError("bản tin không thuộc phiên gán đang hoạt động tại thời điểm đo")
        if expires_at <= received_at or measured_at > received_at:
            raise ResourcesConflictError("thời điểm hoặc hạn bản tin vị trí không hợp lệ")
        expires_at = min(expires_at, received_at + MAX_POSITION_TTL)
        if not calibrated:
            zone_id, map_id = None, None
            precision = "floor"
        elif precision not in {"floor", "zone"} or (precision == "zone" and zone_id is None):
            raise ResourcesConflictError("mức chi tiết vị trí không khớp bản đồ đã hiệu chuẩn")
        elif precision == "floor":
            zone_id = None
        current = self.repository.get_position(binding.employee_id, site_id)
        if current is not None:
            current_binding = self.repository.get_binding(current.site_id, current.binding_id)
            if (
                current.expires_at <= received_at or current_binding is None
                or current_binding.state is not BindingState.ACTIVE
                or not (current_binding.start_at <= received_at < current_binding.end_at)
            ):
                self.repository.delete_position(binding.employee_id, site_id)
                current = None
        if current is not None and current.measured_at >= measured_at:
            return None
        row = Position(
            uuid4(), site_id, binding.id, binding.employee_id, source_id, floor_id,
            zone_id, map_id, calibrated, precision, measured_at, received_at, expires_at,
        )
        self.repository.put_position(row)
        return row

    def get_position(self, site_id: UUID, employee_id: UUID, *, now: datetime) -> Position | None:
        self._aware(now, "thời điểm tra cứu")
        row = self.repository.get_position(employee_id, site_id)
        if row is None:
            return None
        if row.site_id != site_id:
            return None
        binding = self.repository.get_binding(row.site_id, row.binding_id)
        if (
            row.expires_at <= now or binding is None
            or binding.state is not BindingState.ACTIVE or not (binding.start_at <= now < binding.end_at)
        ):
            self.repository.delete_position(employee_id, site_id)
            return None
        return row

    # UC 02.04: disabled by default; there is deliberately no vendor call here.
    def request_robot_command(
        self, *, site_id: UUID, assignment_id: UUID, actor_id: UUID,
        request_id: UUID, action: str,
    ) -> RobotCommand:
        if action not in ROBOT_COMMAND_ACTIONS:
            raise ResourcesConflictError("hành động điều khiển robot không được hỗ trợ")
        if not self.commands_enabled or self.command_adapter is None:
            raise CommandUnavailableError("API điều khiển robot chưa được bật bởi tích hợp hãng")
        assignment = self._assignment(site_id, assignment_id)
        assigned_employee = self._employee(assignment.employee_id, site_id)
        if assigned_employee.user_id is None or assigned_employee.user_id != actor_id:
            raise ResourcesForbiddenError("chỉ nhân viên được giao mới được điều khiển robot cho phân công này")
        if assignment.robot_id is None:
            raise ResourcesConflictError("phân công hiện không đủ điều kiện điều khiển robot")
        model = self._model(self._robot(assignment.robot_id, site_id).model_id)
        capability = assignment.required_capability
        if capability is None or capability not in model.capabilities:
            raise ResourcesConflictError("model không có chức năng đã phân công cho robot")
        verifier = self.command_capability_verifier
        if verifier is None or not verifier.is_verified(
            site_id=site_id, model_id=model.id, capability=capability, action=action,
        ):
            raise CommandUnavailableError("khả năng model hoặc lệnh robot chưa được xác minh")
        if not (assignment.start_at <= datetime.now().astimezone() < assignment.end_at):
            raise ResourcesConflictError("phân công hiện không đủ điều kiện điều khiển robot")
        placement = next((p for p in self.repository.list_placements(site_id) if p.robot_id == assignment.robot_id and p.removed_at is None), None)
        if placement is None:
            raise ResourcesNotFoundError("không tìm thấy robot đang bố trí tại cơ sở")
        with self.repository.transaction():
            existing = self.repository.get_command_for_update(site_id, request_id)
            if existing is not None:
                if existing.assignment_id != assignment_id or existing.action != action:
                    raise ResourcesConflictError("mã yêu cầu đã dùng cho lệnh khác")
                return existing
            command = RobotCommand(uuid4(), site_id, assignment_id, placement.id, actor_id, request_id, action, "queued")
            self.repository.put_command(command)
            try:
                adapter_state = self.command_adapter.submit(
                    placement=placement, request_id=request_id, action=action,
                )
            except Exception:
                command = replace(command, state="unknown")
            else:
                command = replace(command, state=adapter_state or "accepted")
            self.repository.put_command(command)
            return command

    def get_command(self, site_id: UUID, request_id: UUID) -> RobotCommand | None:
        return self.repository.get_command(site_id, request_id)

    # Scoped accessors.
    def _count_run_obligation(self, run: Run, assignment: Assignment | None) -> Run:
        if assignment is None or assignment.obligation_id is None:
            return run
        existing = self.repository.get_counted_obligation(run.site_id, assignment.obligation_id)
        if run.status.lower() not in {"complete", "completed", "success", "succeeded"}:
            if existing == run.id:
                self.repository.unmark_obligation_counted(run.site_id, assignment.obligation_id, run.id)
            uncounted = replace(run, obligation_recorded=False)
            self.repository.put_run(uncounted)
            return self._stored_run(uncounted)
        if run.end_at is None:
            return run
        if existing is None:
            self.repository.mark_obligation_counted(run.site_id, assignment.obligation_id, run.id)
            counted = replace(run, obligation_recorded=True)
            self.repository.put_run(counted)
            return self._stored_run(counted)
        counted = replace(run, obligation_recorded=existing == run.id)
        self.repository.put_run(counted)
        return self._stored_run(counted)

    def _stored_run(self, run: Run) -> Run:
        return next((stored for stored in self.repository.list_runs(run.site_id) if stored.id == run.id), run)

    def _employee(self, employee_id: UUID, site_id: UUID) -> Employee:
        org_id = self.repository.get_site_org_id(site_id)
        if org_id is None:
            raise ResourcesNotFoundError("không tìm thấy tổ chức của cơ sở")
        value = self.repository.get_employee(employee_id, org_id)
        if value is None:
            raise ResourcesNotFoundError("không tìm thấy nhân viên")
        return value

    def _model(self, model_id: UUID) -> RobotModel:
        value = self.repository.get_model(model_id)
        if value is None:
            raise ResourcesNotFoundError("không tìm thấy model robot")
        return value

    def _robot(self, robot_id: UUID, site_id: UUID) -> Robot:
        value = self.repository.get_robot(robot_id, site_id)
        if value is None:
            raise ResourcesNotFoundError("không tìm thấy robot")
        return value

    def _placement(self, site_id: UUID, placement_id: UUID) -> Placement:
        value = self.repository.get_placement(placement_id, site_id)
        if value is None or value.site_id != site_id:
            raise ResourcesNotFoundError("không tìm thấy bố trí robot trong cơ sở")
        return value

    def _shift(self, shift_id: UUID, site_id: UUID) -> Shift:
        value = self.repository.get_shift(shift_id, site_id)
        if value is None:
            raise ResourcesNotFoundError("không tìm thấy ca")
        return value

    def _assignment(self, site_id: UUID, assignment_id: UUID) -> Assignment:
        value = self.repository.get_assignment(site_id, assignment_id)
        if value is None:
            raise ResourcesNotFoundError("không tìm thấy phân công trong cơ sở")
        return value

    def _require_assignment_actor(self, assignment: Assignment, actor_id: UUID) -> None:
        employee = self._employee(assignment.employee_id, assignment.site_id)
        if employee.user_id is None or employee.user_id != actor_id:
            raise ResourcesForbiddenError("chỉ nhân viên được giao mới được ghi hoặc đối chiếu lượt này")

    def _rework(self, site_id: UUID, rework_id: UUID) -> Rework:
        value = self.repository.get_rework(site_id, rework_id)
        if value is None:
            raise ResourcesNotFoundError("không tìm thấy phần bổ sung trong cơ sở")
        return value

    def _maintenance(self, site_id: UUID, maintenance_id: UUID) -> Maintenance:
        value = self.repository.get_maintenance(site_id, maintenance_id)
        if value is None:
            raise ResourcesNotFoundError("không tìm thấy bảo trì trong cơ sở")
        return value

    def _device(self, device_id: UUID, org_id: UUID | None = None) -> WearableDevice:
        value = self.repository.get_device(device_id, org_id)
        if value is None:
            raise ResourcesNotFoundError("không tìm thấy thiết bị đeo")
        return value

    def _binding(self, site_id: UUID, binding_id: UUID) -> Binding:
        value = self.repository.get_binding(site_id, binding_id)
        if value is None:
            raise ResourcesNotFoundError("không tìm thấy phiên gán trong cơ sở")
        return value

    @staticmethod
    def _required(value: str, label: str) -> None:
        if not value.strip():
            raise ValueError(f"{label} là bắt buộc")

    @staticmethod
    def _aware(value: datetime, label: str) -> None:
        if value.utcoffset() is None:
            raise ValueError(f"{label} phải có múi giờ")

    @classmethod
    def _window(cls, start_at: datetime, end_at: datetime, label: str) -> None:
        cls._aware(start_at, f"{label} bắt đầu")
        cls._aware(end_at, f"{label} kết thúc")
        if end_at <= start_at:
            raise ValueError(f"khoảng thời gian {label} không hợp lệ")

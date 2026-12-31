from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

from fastapi import HTTPException
import pytest
from pydantic import ValidationError

from app.modules.admin.domain import Grant, Role
from app.modules.resources.domain import Employee, Placement, Robot, RobotModel, Roster, Shift
from app.modules.resources.repository import InMemoryResourcesRepository
from app.modules.resources.router import (
    AssignmentCreate,
    ResourcesAccessContext,
    create_assignment,
    create_run,
    get_access_context,
)
from app.modules.resources.schemas import PositionIngest, RunCreate
from app.modules.resources.schemas import MaintenanceCreate, ReworkCreate, RobotStateUpdate
from app.modules.resources.service import ResourcesService
from app.modules.resources.router import create_maintenance, create_rework, update_robot_state


NOW = datetime(2026, 12, 31, 9, tzinfo=timezone.utc)


def setup(role: Role):
    site_id, org_id, user_id = uuid4(), uuid4(), uuid4()
    repo = InMemoryResourcesRepository()
    service = ResourcesService(repo)
    employee = Employee(uuid4(), org_id, "EMP-01", "Lan", frozenset({"cleaning"}))
    model = RobotModel(uuid4(), uuid4(), "M-01", "scrubber", frozenset({"wet_scrub"}))
    robot = Robot(uuid4(), model.id, "SN-01", "RB-01")
    shift = Shift(uuid4(), site_id, NOW - timedelta(hours=1), NOW + timedelta(hours=7))
    placement = Placement(uuid4(), site_id, robot.id, "RB-01", "vendor-1", NOW - timedelta(days=1))
    repo.put_employee(employee)
    repo.put_model(model)
    repo.put_robot(robot)
    repo.put_shift(shift)
    repo.put_placement(placement)
    repo.put_roster(Roster(uuid4(), site_id, employee.id, shift.id, shift.start_at, shift.end_at))
    grant = Grant(
        user_id, site_id, role, NOW - timedelta(days=1), None, "active", 1,
        scopes=frozenset({("site", None)}), explicit=frozenset({"02.run_robot"}),
    )
    context = ResourcesAccessContext(user_id, site_id, [grant], NOW, org_id)
    return context, service, employee, robot, shift, placement


def test_router_fails_closed_without_access_context():
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    with pytest.raises(HTTPException) as error:
        get_access_context(request)
    assert error.value.status_code == 503


def test_assignment_endpoint_checks_permission_and_uses_server_actor():
    context, service, employee, robot, shift, _ = setup(Role.QL)
    created = create_assignment(AssignmentCreate(
        item_id=uuid4(), employee_id=employee.id, robot_id=robot.id, shift_id=shift.id,
        start_at=NOW, end_at=NOW + timedelta(minutes=30),
        required_skill="cleaning", required_capability="wet_scrub",
    ), context=context, service=service)
    assert created.state == "assigned"
    assert created.assigned_by == context.user_id


def test_run_endpoint_requires_record_run_permission():
    context, service, _, _, _, placement = setup(Role.QL)
    with pytest.raises(HTTPException) as error:
        create_run(RunCreate(
            placement_id=placement.id, source_id=uuid4(), external_run="R-01",
            start_at=NOW, end_at=NOW + timedelta(minutes=20), status="complete",
            area_m2=10, warning=False,
        ), context=context, service=service)
    assert error.value.status_code == 403


def test_position_contract_rejects_raw_coordinates():
    with pytest.raises(ValidationError):
        PositionIngest(
            binding_id=uuid4(), source_id=uuid4(), floor_id=uuid4(), calibrated=False,
            precision="floor", measured_at=NOW, expires_at=NOW + timedelta(minutes=1), x=12, y=18,
        )


def test_rework_endpoint_keeps_actor_from_access_context():
    context, service, employee, robot, shift, _ = setup(Role.VH)
    assignment = service.create_assignment(
        site_id=context.site_id, item_id=uuid4(), employee_id=employee.id, robot_id=robot.id,
        shift_id=shift.id, start_at=NOW, end_at=NOW + timedelta(minutes=20),
        required_skill="cleaning", required_capability="wet_scrub", assigned_by=context.user_id,
    )
    created = create_rework(
        ReworkCreate(assignment_id=assignment.id, location="cạnh cửa", reason="bị chắn"),
        context=context,
        service=service,
    )
    assert created.created_by == context.user_id


def test_maintenance_endpoint_requires_technician_permission():
    context, service, _, _, _, placement = setup(Role.QL)
    with pytest.raises(HTTPException) as error:
        create_maintenance(
            MaintenanceCreate(placement_id=placement.id, reason="kẹt chổi"),
            context=context,
            service=service,
        )
    assert error.value.status_code == 403


def test_robot_state_endpoint_is_site_scoped_and_technician_only():
    context, service, _, robot, _, _ = setup(Role.KT)
    updated = update_robot_state(
        robot.id,
        RobotStateUpdate(state="offline"),
        context=context,
        service=service,
    )
    assert updated.state == "offline"
    assert service.robot_availability(context.site_id, robot.id).available is False

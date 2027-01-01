from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

from fastapi import HTTPException
import pytest
from pydantic import ValidationError

from app.modules.admin.domain import Grant, Role
from app.modules.resources.domain import Assignment, Employee, Placement, Robot, RobotModel, Roster, Shift, WearableDevice
from app.modules.resources.router import (
    AssignmentCreate,
    ResourcesAccessContext,
    BindingReturn,
    create_assignment,
    create_run,
    complete_rework,
    create_placement,
    get_position,
    get_access_context,
    ingest_position,
    list_employees,
    list_bindings,
    list_placements,
    verify_rework,
    withdraw_placement,
)
from app.modules.resources.schemas import (
    AssignmentReassign,
    MaintenanceCreate,
    PositionIngest,
    PlacementCreate,
    PlacementWithdraw,
    ReworkCreate,
    ReworkVerify,
    RobotCommandCreate,
    RobotStateUpdate,
    RunCreate,
    RunReconcile,
)
from app.modules.resources.service import ResourcesService
from app.modules.resources.router import (
    create_maintenance,
    create_rework,
    reassign_assignment,
    reconcile_run,
    request_robot_command,
    return_binding,
    update_robot_state,
)


NOW = datetime(2026, 12, 31, 9, tzinfo=timezone.utc)

_ACTIVE_RESOURCES_BACKEND = None
_ACTIVE_RESOURCES_REPOSITORY = None


@pytest.fixture(autouse=True)
def _resources_test_backend(resources_backend, resources_repo):
    global _ACTIVE_RESOURCES_BACKEND, _ACTIVE_RESOURCES_REPOSITORY
    _ACTIVE_RESOURCES_BACKEND = resources_backend
    _ACTIVE_RESOURCES_REPOSITORY = resources_repo
    yield
    _ACTIVE_RESOURCES_BACKEND = None
    _ACTIVE_RESOURCES_REPOSITORY = None


def setup(role: Role):
    site_id, org_id, user_id = uuid4(), uuid4(), uuid4()
    if _ACTIVE_RESOURCES_BACKEND is None or _ACTIVE_RESOURCES_REPOSITORY is None:
        raise RuntimeError("resources backend fixture is not active")
    _ACTIVE_RESOURCES_BACKEND.prepare_context(site_id, org_id, user_id)
    repo = _ACTIVE_RESOURCES_REPOSITORY
    service = ResourcesService(repo)
    employee = Employee(uuid4(), org_id, "EMP-01", "Lan", frozenset({"cleaning"}), user_id=user_id)
    model = RobotModel(uuid4(), uuid4(), f"M-{uuid4()}", "scrubber", frozenset({"wet_scrub"}))
    robot = Robot(uuid4(), model.id, f"SN-{uuid4()}", f"RB-{uuid4()}")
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


def test_robot_command_contract_forbids_unknown_fields_and_actions():
    with pytest.raises(ValidationError):
        RobotCommandCreate(assignment_id=uuid4(), action="unrestricted-action")
    with pytest.raises(ValidationError):
        RobotCommandCreate(assignment_id=uuid4(), action="start", robot_id=uuid4())


def test_robot_command_is_limited_to_the_assigned_employee():
    context, service, employee, robot, shift, _ = setup(Role.VH)
    now = datetime.now(timezone.utc)
    assignment = Assignment(
        uuid4(), context.site_id, uuid4(), employee.id, robot.id, shift.id,
        now - timedelta(minutes=1), now + timedelta(hours=1), "cleaning", "wet_scrub", uuid4(),
    )
    service.repository.put_assignment(assignment)

    class Adapter:
        submitted = []

        def submit(self, *, placement, request_id, action):
            self.submitted.append((request_id, action))
            return "accepted"

        def lookup(self, *, placement, request_id):
            return None

    class Verifier:
        def is_verified(self, *, site_id, model_id, capability, action):
            return True

    adapter = Adapter()
    service.commands_enabled = True
    service.command_adapter = adapter
    service.command_capability_verifier = Verifier()

    other_user = uuid4()
    other_context = ResourcesAccessContext(
        other_user, context.site_id,
        [Grant(
            other_user, context.site_id, Role.VH, NOW - timedelta(days=1), None, "active", 1,
            scopes=frozenset({("site", None)}), explicit=frozenset({"02.run_robot"}),
        )],
        NOW, context.org_id,
    )
    with pytest.raises(HTTPException) as error:
        request_robot_command(
            RobotCommandCreate(assignment_id=assignment.id, action="start"),
            context=other_context,
            service=service,
        )
    assert error.value.status_code == 403
    assert adapter.submitted == []

    command = request_robot_command(
        RobotCommandCreate(assignment_id=assignment.id, action="start"),
        context=context,
        service=service,
    )
    assert command.actor_id == context.user_id
    assert adapter.submitted == [(command.request_id, "start")]


def test_qt_cannot_read_or_ingest_employee_positions():
    context, service, employee, _, shift, _ = setup(Role.QT)
    device = service.add_device(WearableDevice(uuid4(), context.org_id, "WR-POS"))
    binding = service.bind_device(
        site_id=context.site_id, device_id=device.id, employee_id=employee.id, shift_id=shift.id,
        start_at=NOW, end_at=shift.end_at, issued_by=context.user_id,
    )

    body = PositionIngest(
        binding_id=binding.id, source_id=device.id, floor_id=uuid4(), calibrated=True,
        precision="floor", measured_at=NOW, expires_at=NOW + timedelta(minutes=1),
    )
    with pytest.raises(HTTPException) as post_error:
        ingest_position(body, context=context, service=service)
    assert post_error.value.status_code == 403
    with pytest.raises(HTTPException) as get_error:
        get_position(employee.id, context=context, service=service)
    assert get_error.value.status_code == 403


@pytest.mark.parametrize("role", [Role.VH, Role.VS])
def test_worker_employee_list_is_limited_to_current_site_shift(role):
    context, service, employee_a, _, _, _ = setup(role)
    site_b = uuid4()
    employee_b = Employee(uuid4(), context.org_id, "EMP-B", "Binh", frozenset({"cleaning"}))
    shift_b = Shift(uuid4(), site_b, NOW - timedelta(hours=1), NOW + timedelta(hours=2))
    service.repository.put_employee(employee_b)
    service.repository.put_shift(shift_b)
    service.repository.put_roster(
        Roster(uuid4(), site_b, employee_b.id, shift_b.id, shift_b.start_at, shift_b.end_at),
    )

    worker_list = list_employees(context=context, service=service)
    assert {row.id for row in worker_list} == {employee_a.id}

    qt_context = ResourcesAccessContext(
        context.user_id, context.site_id,
        [Grant(
            context.user_id, context.site_id, Role.QT, NOW - timedelta(days=1), None, "active", 1,
            scopes=frozenset({("site", None)}),
        )],
        NOW, context.org_id,
    )
    catalog_list = list_employees(context=qt_context, service=service)
    assert {row.id for row in catalog_list} == {employee_a.id, employee_b.id}
    ql_context = ResourcesAccessContext(
        context.user_id, context.site_id,
        [Grant(
            context.user_id, context.site_id, Role.QL, NOW - timedelta(days=1), None, "active", 1,
            scopes=frozenset({("site", None)}),
        )],
        NOW, context.org_id,
    )
    manager_list = list_employees(context=ql_context, service=service)
    assert {row.id for row in manager_list} == {employee_a.id, employee_b.id}


def test_vs_sees_and_returns_only_own_binding_while_ql_can_manage_others():
    context, service, owner, _, shift, _ = setup(Role.VS)
    owner_device = service.add_device(WearableDevice(uuid4(), context.org_id, "WR-VS-OWN"))
    owner_binding = service.bind_device(
        site_id=context.site_id, device_id=owner_device.id, employee_id=owner.id, shift_id=shift.id,
        start_at=NOW, end_at=shift.end_at, issued_by=context.user_id,
    )
    another_user = uuid4()
    another_employee = Employee(
        uuid4(), context.org_id, "EMP-VS-OTHER", "Other worker", frozenset({"cleaning"}), user_id=another_user,
    )
    service.repository.put_employee(another_employee)
    other_device = service.add_device(WearableDevice(uuid4(), context.org_id, "WR-VS-OTHER"))
    other_binding = service.bind_device(
        site_id=context.site_id, device_id=other_device.id, employee_id=another_employee.id, shift_id=shift.id,
        start_at=NOW, end_at=shift.end_at, issued_by=context.user_id,
    )

    visible = list_bindings(context=context, service=service)
    assert {row.id for row in visible} == {owner_binding.id}

    own_lost = return_binding(
        owner_binding.id, BindingReturn(returned_at=NOW + timedelta(seconds=1), lost=True), context=context, service=service,
    )
    assert own_lost.state.value == "lost"
    with pytest.raises(HTTPException) as error:
        return_binding(
            other_binding.id, BindingReturn(returned_at=NOW + timedelta(seconds=1), lost=True), context=context, service=service,
        )
    assert error.value.status_code == 403
    assert service.repository.get_binding(context.site_id, other_binding.id).state.value == "active"
    assert service.repository.get_device(other_device.id, context.org_id).state == "ready"

    ql_context = ResourcesAccessContext(
        context.user_id, context.site_id,
        [Grant(
            context.user_id, context.site_id, Role.QL, NOW - timedelta(days=1), None, "active", 1,
            scopes=frozenset({("site", None)}),
        )],
        NOW, context.org_id,
    )
    returned_by_ql = return_binding(
        other_binding.id, BindingReturn(returned_at=NOW + timedelta(seconds=1), lost=True), context=ql_context, service=service,
    )
    assert returned_by_ql.state.value == "lost"
    assert service.repository.get_device(other_device.id, context.org_id).state == "lost"


def test_position_ingest_requires_owner_and_matching_bound_device():
    context, service, employee, _, shift, _ = setup(Role.VH)
    device = service.add_device(WearableDevice(uuid4(), context.org_id, "WR-OWNER"))
    binding = service.bind_device(
        site_id=context.site_id, device_id=device.id, employee_id=employee.id, shift_id=shift.id,
        start_at=NOW, end_at=shift.end_at, issued_by=context.user_id,
    )
    valid_body = PositionIngest(
        binding_id=binding.id, source_id=device.id, floor_id=uuid4(), calibrated=True,
        precision="floor", measured_at=NOW, expires_at=NOW + timedelta(minutes=1),
    )
    accepted = ingest_position(valid_body, context=context, service=service)
    assert accepted.binding_id == binding.id

    other_user = uuid4()
    other_context = ResourcesAccessContext(
        other_user, context.site_id,
        [Grant(
            other_user, context.site_id, Role.VH, NOW - timedelta(days=1), None, "active", 1,
            scopes=frozenset({("site", None)}),
        )],
        NOW, context.org_id,
    )
    with pytest.raises(HTTPException) as owner_error:
        ingest_position(valid_body, context=other_context, service=service)
    assert owner_error.value.status_code == 403

    with pytest.raises(HTTPException) as error:
        ingest_position(
            PositionIngest(
                binding_id=binding.id, source_id=uuid4(), floor_id=uuid4(), calibrated=True,
                precision="floor", measured_at=NOW, expires_at=NOW + timedelta(minutes=1),
            ),
            context=context,
            service=service,
        )
    assert error.value.status_code == 409


def test_position_context_from_another_site_does_not_delete_owner_position():
    context, service, employee, _, shift, _ = setup(Role.GS)
    device = service.add_device(WearableDevice(uuid4(), context.org_id, "WR-SCOPE"))
    binding = service.bind_device(
        site_id=context.site_id, device_id=device.id, employee_id=employee.id, shift_id=shift.id,
        start_at=NOW, end_at=shift.end_at, issued_by=context.user_id,
    )
    position = service.ingest_position(
        site_id=context.site_id, binding_id=binding.id, source_id=device.id, floor_id=uuid4(),
        zone_id=None, map_id=None, calibrated=True, precision="floor", measured_at=NOW,
        received_at=NOW, expires_at=NOW + timedelta(minutes=1), actor_id=context.user_id,
    )
    other_site = uuid4()
    other_context = ResourcesAccessContext(
        context.user_id,
        other_site,
        [Grant(
            context.user_id, other_site, Role.GS, NOW - timedelta(days=1), None, "active", 1,
            scopes=frozenset({("site", None)}),
        )],
        NOW + timedelta(seconds=10),
        context.org_id,
    )
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
        resources_access_context_provider=lambda _: other_context,
    )))
    provider_context = get_access_context(request)
    assert provider_context.site_id == other_site

    assert get_position(employee.id, context=provider_context, service=service) is None
    assert service.repository.get_position(employee.id, context.site_id) == position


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


def test_rework_router_resolves_user_to_employee_and_blocks_self_review():
    context, service, employee, robot, shift, _ = setup(Role.VS)
    assert context.user_id != employee.id
    assignment = service.create_assignment(
        site_id=context.site_id, item_id=uuid4(), employee_id=employee.id, robot_id=robot.id,
        shift_id=shift.id, start_at=NOW, end_at=NOW + timedelta(minutes=20),
        required_skill="cleaning", required_capability="wet_scrub", assigned_by=context.user_id,
    )
    rework = service.open_rework(
        context.site_id, assignment.id, "cạnh cửa", "bị chắn", created_by=context.user_id,
    )
    service.assign_rework(context.site_id, rework.id, handler_id=employee.id, assigned_by=context.user_id)

    completed = complete_rework(rework.id, context=context, service=service)

    assert completed.completed_by == employee.id
    assert completed.completed_by != context.user_id

    review_grant = Grant(
        context.user_id, context.site_id, Role.GS, NOW - timedelta(days=1), None, "active", 1,
        scopes=frozenset({("site", None)}),
    )
    review_context = ResourcesAccessContext(
        context.user_id, context.site_id, [review_grant], NOW, context.org_id,
    )

    with pytest.raises(HTTPException) as error:
        verify_rework(
            rework.id, ReworkVerify(passed=True), context=review_context, service=service,
        )
    assert error.value.status_code == 409
    assert "tự duyệt" in error.value.detail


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


def test_placement_router_scopes_sites_and_requires_owner_withdrawal():
    context, service, _, robot, _, _ = setup(Role.QT)
    site_b = uuid4()
    robot_b = Robot(uuid4(), robot.model_id, f"SN-{uuid4()}", f"RB-{uuid4()}")
    service.repository.put_robot(robot_b)
    placement_b = Placement(
        uuid4(), site_b, robot_b.id, "RB-B", "vendor-b", NOW - timedelta(days=1),
    )
    service.repository.put_placement(placement_b)

    listed = list_placements(context=context, service=service)
    assert placement_b.id not in {placement.id for placement in listed}

    with pytest.raises(HTTPException) as withdraw_error:
        withdraw_placement(
            placement_b.id,
            PlacementWithdraw(removed_at=NOW),
            context=context,
            service=service,
        )
    assert withdraw_error.value.status_code == 404
    assert service.repository.get_placement(placement_b.id, site_b).removed_at is None

    moved_at_site_a = create_placement(
        PlacementCreate(robot_id=robot.id, local_code="RB-A2", vendor_ref="vendor-a2", placed_at=NOW),
        context=context,
        service=service,
    )
    assert moved_at_site_a.site_id == context.site_id

    site_b_context = ResourcesAccessContext(
        context.user_id,
        site_b,
        [Grant(
            context.user_id, site_b, Role.QT, NOW - timedelta(days=1), None, "active", 1,
            scopes=frozenset({("site", None)}),
        )],
        NOW,
        context.org_id,
    )
    withdrawn = withdraw_placement(
        placement_b.id,
        PlacementWithdraw(removed_at=NOW),
        context=site_b_context,
        service=service,
    )
    assert withdrawn.removed_at == NOW

    placed = create_placement(
        PlacementCreate(
            robot_id=robot.id, local_code="RB-A2", vendor_ref="vendor-a2", placed_at=NOW + timedelta(seconds=1),
        ),
        context=context,
        service=service,
    )
    assert placed.site_id == context.site_id


def test_router_rejects_run_write_using_another_sites_placement():
    context, service, _, robot, _, _ = setup(Role.VH)
    site_b = uuid4()
    robot_b = Robot(uuid4(), robot.model_id, f"SN-{uuid4()}", f"RB-{uuid4()}")
    service.repository.put_robot(robot_b)
    placement_b = Placement(
        uuid4(), site_b, robot_b.id, "RB-B", "vendor-b", NOW - timedelta(days=1),
    )
    service.repository.put_placement(placement_b)

    with pytest.raises(HTTPException) as error:
        create_run(
            RunCreate(
                placement_id=placement_b.id, source_id=uuid4(), external_run="R-B",
                start_at=NOW, end_at=NOW + timedelta(minutes=10), status="complete", warning=False,
            ),
            context=context,
            service=service,
        )
    assert error.value.status_code == 404


def test_run_from_another_user_is_not_recorded_or_counted_for_assignment():
    context, service, employee, robot, shift, placement = setup(Role.VH)
    now = datetime.now(timezone.utc)
    assignment = Assignment(
        uuid4(), context.site_id, uuid4(), employee.id, robot.id, shift.id,
        now - timedelta(minutes=1), now + timedelta(hours=1), "cleaning", "wet_scrub", uuid4(), uuid4(),
    )
    service.repository.put_assignment(assignment)
    other_user = uuid4()
    other_context = ResourcesAccessContext(
        other_user, context.site_id,
        [Grant(
            other_user, context.site_id, Role.VH, NOW - timedelta(days=1), None, "active", 1,
            scopes=frozenset({("site", None)}),
        )],
        NOW, context.org_id,
    )
    body = RunCreate(
        placement_id=placement.id, source_id=uuid4(), external_run="other-actor-run",
        start_at=now, end_at=now + timedelta(minutes=10), status="complete", area_m2=10,
        warning=False, assignment_id=assignment.id,
    )

    with pytest.raises(HTTPException) as error:
        create_run(body, context=other_context, service=service)
    assert error.value.status_code == 403
    assert service.list_runs(context.site_id) == []
    assert service.counted_obligations(context.site_id) == set()

    recorded = create_run(body, context=context, service=service)
    assert recorded.assignment_id == assignment.id
    assert recorded.obligation_recorded is True

    replay_without_assignment = RunCreate(
        placement_id=placement.id, source_id=body.source_id, external_run=body.external_run,
        start_at=now, end_at=now + timedelta(minutes=10), status="failed", area_m2=999,
        warning=False,
    )
    with pytest.raises(HTTPException) as replay_error:
        create_run(replay_without_assignment, context=other_context, service=service)
    assert replay_error.value.status_code == 403
    assert service.list_runs(context.site_id)[0].area_m2 == 10
    assert service.list_runs(context.site_id)[0].obligation_recorded is True


def test_another_user_cannot_reconcile_a_run_to_someone_elses_assignment():
    context, service, employee, robot, shift, placement = setup(Role.VH)
    assignment = service.create_assignment(
        site_id=context.site_id, item_id=uuid4(), employee_id=employee.id, robot_id=robot.id,
        shift_id=shift.id, start_at=NOW, end_at=NOW + timedelta(minutes=40),
        required_skill="cleaning", required_capability="wet_scrub", assigned_by=context.user_id,
        obligation_id=uuid4(),
    )
    pending = service.record_run(
        context.site_id, placement.id, uuid4(), "pending-for-assignee", NOW, NOW + timedelta(minutes=10),
        "complete", 10, 10, False, actor_id=context.user_id,
    )
    other_user = uuid4()
    other_context = ResourcesAccessContext(
        other_user, context.site_id,
        [Grant(
            other_user, context.site_id, Role.VH, NOW - timedelta(days=1), None, "active", 1,
            scopes=frozenset({("site", None)}),
        )],
        NOW, context.org_id,
    )

    with pytest.raises(HTTPException) as error:
        reconcile_run(
            pending.id, RunReconcile(assignment_id=assignment.id), context=other_context, service=service,
        )
    assert error.value.status_code == 403
    assert service.list_runs(context.site_id)[0].assignment_id is None
    assert service.counted_obligations(context.site_id) == set()

    reconciled = reconcile_run(
        pending.id, RunReconcile(assignment_id=assignment.id), context=context, service=service,
    )
    assert reconciled.obligation_recorded is True


def test_reassign_endpoint_records_handover_and_keeps_obligation():
    context, service, employee, robot, shift, _ = setup(Role.QL)
    old = service.create_assignment(
        site_id=context.site_id, item_id=uuid4(), employee_id=employee.id, robot_id=robot.id,
        shift_id=shift.id, start_at=NOW, end_at=NOW + timedelta(minutes=20),
        required_skill="cleaning", required_capability="wet_scrub", assigned_by=context.user_id,
        obligation_id=uuid4(),
    )
    next_employee = Employee(uuid4(), employee.org_id, "EMP-02", "Minh", frozenset({"cleaning"}))
    service.repository.put_employee(next_employee)
    service.add_roster(
        Roster(uuid4(), context.site_id, next_employee.id, shift.id, shift.start_at, shift.end_at),
        org_id=context.org_id,
    )

    replacement = reassign_assignment(
        old.id,
        AssignmentReassign(employee_id=next_employee.id, robot_id=robot.id),
        context=context,
        service=service,
    )

    assert service.repository.get_assignment(context.site_id, old.id).state == "handed_over"
    assert replacement.employee_id == next_employee.id
    assert replacement.obligation_id == old.obligation_id


def test_reconcile_endpoint_links_run_and_counts_the_obligation_once():
    context, service, employee, robot, shift, placement = setup(Role.VH)
    assignment = service.create_assignment(
        site_id=context.site_id, item_id=uuid4(), employee_id=employee.id, robot_id=robot.id,
        shift_id=shift.id, start_at=NOW, end_at=NOW + timedelta(minutes=40),
        required_skill="cleaning", required_capability="wet_scrub", assigned_by=context.user_id,
        obligation_id=uuid4(),
    )
    pending = service.record_run(
        context.site_id, placement.id, uuid4(), "pending-api", NOW, NOW + timedelta(minutes=10),
        "complete", 10, 10, False, actor_id=context.user_id,
    )

    result = reconcile_run(
        pending.id,
        RunReconcile(assignment_id=assignment.id),
        context=context,
        service=service,
    )

    assert result.assignment_id == assignment.id
    assert result.needs_reconciliation is False
    assert result.obligation_recorded is True


def test_gs_can_view_runs_but_cannot_reconcile_them():
    context, service, employee, robot, shift, placement = setup(Role.GS)
    assignment = service.create_assignment(
        site_id=context.site_id, item_id=uuid4(), employee_id=employee.id, robot_id=robot.id,
        shift_id=shift.id, start_at=NOW, end_at=NOW + timedelta(minutes=40),
        required_skill="cleaning", required_capability="wet_scrub", assigned_by=context.user_id,
    )
    pending = service.record_run(
        context.site_id, placement.id, uuid4(), "pending-gs", NOW, NOW + timedelta(minutes=10),
        "complete", 10, 10, False, actor_id=context.user_id,
    )

    with pytest.raises(HTTPException) as error:
        reconcile_run(
            pending.id, RunReconcile(assignment_id=assignment.id), context=context, service=service,
        )
    assert error.value.status_code == 403


def test_gs_keeps_permission_to_verify_another_employees_rework():
    context, service, reviewer, robot, shift, _ = setup(Role.GS)
    worker_user_id = uuid4()
    worker = Employee(
        uuid4(), context.org_id, "EMP-WORKER", "Worker", frozenset({"cleaning"}), user_id=worker_user_id,
    )
    service.repository.put_employee(worker)
    service.add_roster(
        Roster(uuid4(), context.site_id, worker.id, shift.id, shift.start_at, shift.end_at),
        org_id=context.org_id,
    )
    assignment = service.create_assignment(
        site_id=context.site_id, item_id=uuid4(), employee_id=worker.id, robot_id=robot.id,
        shift_id=shift.id, start_at=NOW, end_at=NOW + timedelta(minutes=20),
        required_skill="cleaning", required_capability="wet_scrub", assigned_by=context.user_id,
    )
    rework = service.open_rework(context.site_id, assignment.id, "cửa", "bị chắn", created_by=worker_user_id)
    service.assign_rework(context.site_id, rework.id, handler_id=worker.id, assigned_by=context.user_id)
    service.complete_rework(
        context.site_id, rework.id, completed_by=worker.id, completed_by_user_id=worker_user_id,
    )

    verified = verify_rework(
        rework.id, ReworkVerify(passed=True), context=context, service=service,
    )

    assert verified.state == "verified"
    assert verified.reviewer_id == reviewer.id

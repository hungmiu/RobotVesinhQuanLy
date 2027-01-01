from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest

from app.modules.resources.domain import (
    Assignment,
    Employee,
    Placement,
    ResourcesRuleError,
    ReworkState,
    Robot,
    RobotModel,
    Shift,
    Roster,
    WearableDevice,
)
from app.modules.resources.service import CommandUnavailableError, ResourcesConflictError, ResourcesService


NOW = datetime(2026, 12, 31, 9, tzinfo=timezone.utc)


@pytest.fixture
def resources(resources_backend, resources_repo):
    repo = resources_repo
    service = ResourcesService(repo)
    site_id, org_id = uuid4(), uuid4()
    resources_backend.prepare_context(site_id, org_id, uuid4())
    employee = Employee(uuid4(), org_id, "EMP-01", "Lan", frozenset({"cleaning"}), user_id=uuid4())
    model = RobotModel(uuid4(), uuid4(), f"M-{uuid4()}", "scrubber", frozenset({"wet_scrub", "vacuum"}))
    robot = Robot(uuid4(), model.id, f"SN-{uuid4()}", f"RB-{uuid4()}")
    placement = Placement(uuid4(), site_id, robot.id, "RB-01", "vendor-1", NOW - timedelta(days=5))
    shift = Shift(uuid4(), site_id, NOW - timedelta(hours=1), NOW + timedelta(hours=7))
    roster = Roster(uuid4(), site_id, employee.id, shift.id, shift.start_at, shift.end_at)
    repo.put_employee(employee)
    repo.put_model(model)
    repo.put_robot(robot)
    repo.put_placement(placement)
    repo.put_shift(shift)
    repo.put_roster(roster)
    return repo, service, site_id, employee, robot, placement, shift


def make_assignment(service, site_id, employee, robot, shift, *, start=None, end=None, item_id=None):
    return service.create_assignment(
        site_id=site_id,
        item_id=item_id or uuid4(),
        employee_id=employee.id,
        robot_id=robot.id,
        shift_id=shift.id,
        start_at=start or NOW,
        end_at=end or NOW + timedelta(hours=1),
        required_skill="cleaning",
        required_capability="wet_scrub",
        obligation_id=uuid4(),
        assigned_by=uuid4(),
    )


def test_assignment_rejects_overlapping_person_or_robot_and_incompatible_skill(resources):
    _, service, site, employee, robot, _, shift = resources
    make_assignment(service, site, employee, robot, shift)

    with pytest.raises(ResourcesConflictError, match="lịch"):
        make_assignment(service, site, employee, robot, shift, start=NOW + timedelta(minutes=30))

    with pytest.raises(ResourcesConflictError, match="kỹ năng"):
        service.create_assignment(
            site_id=site, item_id=uuid4(), employee_id=employee.id, robot_id=robot.id,
            shift_id=shift.id, start_at=NOW + timedelta(hours=2), end_at=NOW + timedelta(hours=3),
            required_skill="electrical", required_capability="wet_scrub", assigned_by=uuid4(),
        )


def test_assignment_blocks_robot_under_maintenance_even_if_robot_state_says_ready(resources):
    _, service, site, employee, robot, placement, shift = resources
    maintenance = service.open_maintenance(site, placement.id, employee.id, "kẹt chổi")
    service.record_maintenance_test(site, maintenance.id, technician_id=maintenance.technician_id, result="pass")

    with pytest.raises(ResourcesConflictError, match="bảo trì"):
        make_assignment(service, site, employee, robot, shift)

    service.accept_maintenance(site, maintenance.id, accepted_by=employee.user_id)
    assignment = make_assignment(service, site, employee, robot, shift)
    assert assignment.robot_id == robot.id


def test_runs_are_idempotent_and_only_one_run_counts_the_obligation(resources):
    _, service, site, employee, robot, placement, shift = resources
    obligation = uuid4()
    assignment = service.create_assignment(
        site_id=site, item_id=uuid4(), employee_id=employee.id, robot_id=robot.id,
        shift_id=shift.id, start_at=NOW, end_at=NOW + timedelta(hours=2),
        required_skill="cleaning", required_capability="wet_scrub", obligation_id=obligation,
        assigned_by=uuid4(),
    )
    first = service.record_run(
        site, placement.id, uuid4(), "vendor-run-1", NOW, NOW + timedelta(minutes=20),
        "complete", Decimal("120"), 20, False, actor_id=employee.user_id, assignment_id=assignment.id,
    )
    second = service.record_run(
        site, placement.id, uuid4(), "vendor-run-2", NOW + timedelta(minutes=25),
        NOW + timedelta(minutes=40), "complete", Decimal("40"), 15, True,
        actor_id=employee.user_id, assignment_id=assignment.id,
    )
    duplicate = service.record_run(
        site, placement.id, first.source_id, "vendor-run-1", NOW, NOW + timedelta(minutes=20),
        "complete", Decimal("125"), 20, False, actor_id=employee.user_id, assignment_id=assignment.id,
    )

    assert first.id == duplicate.id
    assert duplicate.area_m2 == Decimal("125")
    assert first.obligation_recorded is True
    assert second.obligation_recorded is False
    assert len(service.list_runs(site)) == 2
    assert service.counted_obligations(site) == {obligation}


def test_record_run_rejects_assignment_outside_its_time_window(resources):
    _, service, site, employee, robot, placement, shift = resources
    assignment = make_assignment(service, site, employee, robot, shift)

    with pytest.raises(ResourcesConflictError, match="thời gian phân công"):
        service.record_run(
            site, placement.id, uuid4(), "outside-window", NOW + timedelta(hours=2),
            NOW + timedelta(hours=2, minutes=10), "complete", Decimal("10"), 10, False,
            actor_id=employee.user_id, assignment_id=assignment.id,
        )


def test_run_numeric_scale_matches_numeric_18_4(resources):
    _, service, site, employee, _, placement, _ = resources
    with pytest.raises(ResourcesRuleError, match=r"numeric\(18,4\)"):
        service.record_run(
            site, placement.id, uuid4(), "bad-scale", NOW, NOW + timedelta(minutes=1),
            "running", Decimal("1.00001"), None, False, actor_id=employee.user_id,
        )


def test_failed_run_releases_its_counted_obligation(resources):
    _, service, site, employee, robot, placement, shift = resources
    assignment = make_assignment(service, site, employee, robot, shift)
    source_id = uuid4()
    counted = service.record_run(
        site, placement.id, source_id, "run-to-fail", NOW, NOW + timedelta(minutes=20),
        "complete", Decimal("10"), 20, False, actor_id=employee.user_id, assignment_id=assignment.id,
    )
    assert counted.obligation_recorded is True

    failed = service.record_run(
        site, placement.id, source_id, "run-to-fail", NOW, NOW + timedelta(minutes=20),
        "failed", Decimal("10"), 20, False, actor_id=employee.user_id, assignment_id=assignment.id,
    )

    assert failed.obligation_recorded is False
    assert service.counted_obligations(site) == set()


def test_unmatched_run_waits_for_reconciliation_and_rework_does_not_add_obligation(resources):
    _, service, site, employee, robot, placement, shift = resources
    assignment = make_assignment(service, site, employee, robot, shift)
    run = service.record_run(
        site, placement.id, uuid4(), "unknown-run", NOW, None, "running", None, None, False,
        actor_id=employee.user_id,
    )
    assert run.needs_reconciliation is True

    rework = service.open_rework(site, assignment.id, "góc cạnh cửa", "bị chắn", created_by=uuid4())
    service.assign_rework(site, rework.id, handler_id=employee.id, assigned_by=uuid4())
    service.complete_rework(site, rework.id, completed_by=employee.id)
    with pytest.raises(ResourcesConflictError, match="không thể tự duyệt"):
        service.verify_rework(site, rework.id, reviewer_id=employee.id, passed=True)
    verified = service.verify_rework(site, rework.id, reviewer_id=uuid4(), passed=True)

    assert verified.state is ReworkState.VERIFIED
    assert len(service.list_assignments(site)) == 1
    assert service.counted_obligations(site) == set()


def test_rework_rejects_review_by_another_employee_profile_for_same_user(resources):
    repo, service, site, employee, robot, _, shift = resources
    shared_user_id = uuid4()
    worker = Employee(
        uuid4(), employee.org_id, "EMP-WORKER", "Lan", frozenset({"cleaning"}), user_id=shared_user_id,
    )
    reviewer_profile = Employee(
        uuid4(), employee.org_id, "EMP-REVIEWER", "Lan alias", user_id=shared_user_id,
    )
    repo.put_employee(worker)
    repo.put_employee(reviewer_profile)
    assignment = make_assignment(service, site, employee, robot, shift)
    rework = service.open_rework(site, assignment.id, "góc", "bỏ sót", created_by=uuid4())
    service.assign_rework(site, rework.id, handler_id=worker.id, assigned_by=uuid4())
    service.complete_rework(site, rework.id, completed_by=worker.id, completed_by_user_id=shared_user_id)

    with pytest.raises(ResourcesConflictError, match="không thể tự duyệt"):
        service.verify_rework(
            site, rework.id, reviewer_id=reviewer_profile.id, reviewer_user_id=shared_user_id, passed=True,
        )


def test_machine_type_lookup_is_site_scoped(resources):
    _, service, site, _, robot, _, _ = resources
    assert service.machine_type_for_robot(site, robot.id) == "scrubber"
    with pytest.raises(LookupError):
        service.machine_type_for_robot(uuid4(), robot.id)


def test_resource_codes_are_unique_and_relocation_keeps_placement_history(resources):
    repo, service, site, employee, robot, placement, _ = resources
    with pytest.raises(ResourcesConflictError, match="mã nhân viên"):
        service.add_employee(Employee(uuid4(), employee.org_id, employee.code, "Trùng mã"))

    new_site = uuid4()
    with pytest.raises(ResourcesConflictError, match="cơ sở khác"):
        service.place_robot(
            site_id=new_site, robot_id=robot.id, local_code="RB-NEW", vendor_ref="vendor-new",
            at=NOW + timedelta(days=1),
        )
    assert repo.get_placement(placement.id, site).removed_at is None

    withdrawn = service.withdraw_placement(site, placement.id, at=NOW + timedelta(days=1))
    moved = service.place_robot(
        site_id=new_site, robot_id=robot.id, local_code="RB-NEW", vendor_ref="vendor-new",
        at=NOW + timedelta(days=1, seconds=1),
    )
    assert moved.site_id == new_site
    assert withdrawn.removed_at == NOW + timedelta(days=1)
    assert repo.get_placement(placement.id, site).removed_at == withdrawn.removed_at
    assert service.machine_type_for_robot(new_site, robot.id) == "scrubber"
    with pytest.raises(LookupError):
        service.machine_type_for_robot(site, robot.id)


def test_placement_repository_rejects_overlap_with_closed_history(resources):
    repo, _, site, _, robot, _, _ = resources
    other_robot = Robot(uuid4(), robot.model_id, f"SN-HISTORY-{uuid4()}", f"RB-HISTORY-{uuid4()}")
    repo.put_robot(other_robot)
    closed = Placement(uuid4(), site, other_robot.id, "old", "old-vendor",
                       NOW - timedelta(days=5), NOW - timedelta(days=4))
    repo.put_placement(closed)
    overlap = Placement(uuid4(), uuid4(), other_robot.id, "overlap", "new-vendor",
                        NOW - timedelta(days=6), NOW - timedelta(days=4, hours=12))
    with pytest.raises(ResourcesConflictError, match="chồng"):
        repo.put_placement(overlap)


def test_place_robot_does_not_close_another_sites_open_placement(resources):
    repo, service, site_a, _, robot, placement_a, _ = resources
    site_b = uuid4()
    with pytest.raises(ResourcesConflictError, match="cơ sở khác"):
        service.place_robot(
            site_id=site_b, robot_id=robot.id, local_code="RB-B", vendor_ref="vendor-b", at=NOW,
        )

    assert repo.get_placement(placement_a.id, site_a).removed_at is None
    assert repo.list_placements(site_b) == []


def test_reconciled_runs_count_the_obligation_only_once(resources):
    _, service, site, employee, robot, placement, shift = resources
    obligation = uuid4()
    assignment = service.create_assignment(
        site_id=site, item_id=uuid4(), employee_id=employee.id, robot_id=robot.id,
        shift_id=shift.id, start_at=NOW, end_at=NOW + timedelta(hours=2),
        required_skill="cleaning", required_capability="wet_scrub", assigned_by=uuid4(),
        obligation_id=obligation,
    )
    pending = service.record_run(
        site, placement.id, uuid4(), "pending-1", NOW, NOW + timedelta(minutes=30),
        "complete", Decimal("15"), 30, False, actor_id=employee.user_id,
    )
    assert pending.needs_reconciliation
    counted = service.reconcile_run(site, pending.id, assignment.id, actor_id=employee.user_id)
    assert counted.obligation_recorded
    duplicate_obligation_run = service.record_run(
        site, placement.id, uuid4(), "pending-2", NOW + timedelta(minutes=35),
        NOW + timedelta(minutes=50), "complete", Decimal("9"), 15, False,
        actor_id=employee.user_id, assignment_id=assignment.id,
    )
    assert duplicate_obligation_run.obligation_recorded is False
    assert service.counted_obligations(site) == {obligation}


def test_command_adapter_is_disabled_by_default(resources):
    _, service, site, employee, robot, _, shift = resources
    assignment = make_assignment(service, site, employee, robot, shift)
    with pytest.raises(CommandUnavailableError, match="chưa được bật"):
        service.request_robot_command(
            site_id=site, assignment_id=assignment.id, actor_id=uuid4(),
            request_id=uuid4(), action="start",
        )


def test_reassign_keeps_previous_assignment_history(resources):
    repo, service, site, employee, robot, _, shift = resources
    second_employee = Employee(uuid4(), employee.org_id, "EMP-02", "Minh", frozenset({"cleaning"}))
    repo.put_employee(second_employee)
    repo.put_roster(Roster(uuid4(), site, second_employee.id, shift.id, shift.start_at, shift.end_at))
    old = make_assignment(service, site, employee, robot, shift)

    replacement = service.reassign(site, old.id, employee_id=second_employee.id, robot_id=robot.id, assigned_by=uuid4())

    assert repo.get_assignment(site, old.id).state == "handed_over"
    assert replacement.employee_id == second_employee.id
    assert replacement.obligation_id == old.obligation_id
    assert len(service.list_assignments(site)) == 2


def test_run_cannot_be_reassigned_to_a_different_assignment(resources):
    _, service, site, employee, robot, placement, shift = resources
    first = make_assignment(service, site, employee, robot, shift)
    # Keep the same obligation and schedule while making a distinct item assignment after handover.
    replacement_employee = Employee(
        uuid4(), employee.org_id, "EMP-02", "Minh", frozenset({"cleaning"}), user_id=uuid4(),
    )
    service.repository.put_employee(replacement_employee)
    service.repository.put_roster(Roster(uuid4(), site, replacement_employee.id, shift.id, shift.start_at, shift.end_at))
    replacement = service.reassign(
        site, first.id, employee_id=replacement_employee.id, robot_id=robot.id, assigned_by=uuid4(),
    )
    run = service.record_run(
        site, placement.id, uuid4(), "locked-run", NOW, NOW + timedelta(minutes=20),
        "complete", Decimal("20"), 20, False, actor_id=replacement_employee.user_id, assignment_id=replacement.id,
    )
    with pytest.raises(ResourcesConflictError, match="một phân công khác"):
        service.record_run(
            site, placement.id, run.source_id, "locked-run", NOW, NOW + timedelta(minutes=20),
            "complete", Decimal("20"), 20, False, actor_id=employee.user_id, assignment_id=first.id,
        )


def test_wearable_binding_is_unique_per_person_and_device_within_shift(resources):
    repo, service, site, employee, _, _, shift = resources
    device = WearableDevice(uuid4(), employee.org_id, "WR-01")
    service.add_device(device)
    binding = service.bind_device(
        site_id=site, device_id=device.id, employee_id=employee.id, shift_id=shift.id,
        start_at=NOW, end_at=NOW + timedelta(hours=1), issued_by=uuid4(),
    )
    second_device = service.add_device(WearableDevice(uuid4(), employee.org_id, "WR-02"))
    with pytest.raises(ResourcesConflictError, match="người hoặc thiết bị"):
        service.bind_device(
            site_id=site, device_id=second_device.id, employee_id=employee.id, shift_id=shift.id,
            start_at=NOW + timedelta(minutes=30), end_at=NOW + timedelta(hours=1), issued_by=uuid4(),
        )
    assert repo.get_binding(site, binding.id).state.value == "active"


def test_wearable_cannot_be_assigned_across_organizations(resources):
    _, service, site, employee, _, _, shift = resources
    foreign_device = service.add_device(WearableDevice(uuid4(), uuid4(), "WR-FOREIGN"))
    with pytest.raises(ResourcesConflictError, match="cùng tổ chức"):
        service.bind_device(
            site_id=site, device_id=foreign_device.id, employee_id=employee.id, shift_id=shift.id,
            start_at=NOW, end_at=NOW + timedelta(minutes=30), issued_by=uuid4(),
        )


def test_binding_cannot_be_returned_at_its_start_time(resources):
    repo, service, site, employee, _, _, shift = resources
    device = service.add_device(WearableDevice(uuid4(), employee.org_id, f"WR-{uuid4()}"))
    binding = service.bind_device(
        site_id=site, device_id=device.id, employee_id=employee.id, shift_id=shift.id,
        start_at=NOW, end_at=shift.end_at, issued_by=uuid4(),
    )
    with pytest.raises(ResourcesConflictError, match="không thể thu hồi"):
        service.return_device(site, binding.id, actor_id=employee.user_id, returned_at=NOW)
    assert repo.get_binding(site, binding.id).state.value == "active"


def test_position_is_coarse_expires_and_is_removed_on_device_return(resources):
    repo, service, site, employee, _, _, shift = resources
    device = service.add_device(WearableDevice(uuid4(), employee.org_id, "WR-03"))
    binding = service.bind_device(
        site_id=site, device_id=device.id, employee_id=employee.id, shift_id=shift.id,
        start_at=NOW, end_at=shift.end_at, issued_by=uuid4(),
    )
    position = service.ingest_position(
        site_id=site, binding_id=binding.id, source_id=device.id, floor_id=uuid4(),
        zone_id=uuid4(), map_id=uuid4(), calibrated=False, precision="room",
        measured_at=NOW, received_at=NOW, expires_at=NOW + timedelta(minutes=1), actor_id=employee.user_id,
    )
    assert position.zone_id is None
    assert position.map_id is None
    assert position.precision == "floor"
    assert service.get_position(uuid4(), employee.id, now=NOW + timedelta(seconds=30)) is None
    assert repo.get_position(employee.id, site) == position
    assert service.get_position(site, employee.id, now=NOW + timedelta(seconds=30)) == position
    assert service.get_position(site, employee.id, now=NOW + timedelta(minutes=1)) is None
    assert repo.get_position(employee.id, site) is None

    service.ingest_position(
        site_id=site, binding_id=binding.id, source_id=device.id, floor_id=uuid4(),
        zone_id=None, map_id=None, calibrated=True, precision="floor",
        measured_at=NOW + timedelta(minutes=2), received_at=NOW + timedelta(minutes=2),
        expires_at=NOW + timedelta(minutes=10), actor_id=employee.user_id,
    )
    service.return_device(site, binding.id, actor_id=employee.user_id, returned_at=NOW + timedelta(minutes=3))
    assert service.get_position(site, employee.id, now=NOW + timedelta(minutes=3)) is None


def test_position_expiration_is_capped_to_five_minutes_from_receipt(resources):
    _, service, site, employee, _, _, shift = resources
    device = service.add_device(WearableDevice(uuid4(), employee.org_id, "WR-TTL"))
    binding = service.bind_device(
        site_id=site, device_id=device.id, employee_id=employee.id, shift_id=shift.id,
        start_at=NOW, end_at=shift.end_at, issued_by=uuid4(),
    )

    position = service.ingest_position(
        site_id=site, binding_id=binding.id, source_id=device.id, floor_id=uuid4(),
        zone_id=None, map_id=None, calibrated=True, precision="floor", measured_at=NOW,
        received_at=NOW, expires_at=NOW + timedelta(hours=1), actor_id=employee.user_id,
    )

    assert position.expires_at == NOW + timedelta(minutes=5)


def test_repository_reads_and_position_delete_require_matching_scope(resources):
    repo, _, site_id, employee, robot, placement, shift = resources
    other_org = uuid4()
    other_site = uuid4()
    assert repo.get_employee(employee.id, other_org) is None
    assert repo.get_employee(employee.id, employee.org_id) == employee
    assert repo.get_robot(robot.id, other_site) is None
    assert repo.get_robot_by_serial(robot.serial, other_site) is None
    assert repo.get_robot_by_asset_code(robot.asset_code, other_site) is None
    assert repo.get_robot_by_serial(robot.serial, site_id) == robot
    assert repo.get_robot_by_asset_code(robot.asset_code, site_id) == robot
    assert repo.get_shift(shift.id, other_site) is None
    assert repo.list_shifts(other_site) == []
    assert repo.get_placement(placement.id, other_site) is None
    assert repo.get_model(robot.model_id) is not None
    assert repo.list_models()

    device = WearableDevice(uuid4(), employee.org_id, "WR-SCOPE-REPO")
    repo.put_device(device)
    assert repo.get_device(device.id, other_org) is None
    assert repo.list_devices(other_org) == []


def test_find_run_and_wrong_site_position_delete_are_scoped(resources):
    repo, service, site_id, employee, _, placement, _ = resources
    other_site = uuid4()
    run = service.record_run(
        site_id, placement.id, uuid4(), "scope-run", NOW, NOW + timedelta(minutes=5),
        "complete", Decimal("1"), 5, False, actor_id=employee.user_id,
    )
    assert repo.find_run(placement.id, run.source_id, run.external_run, other_site) is None
    assert repo.find_run(placement.id, run.source_id, run.external_run, site_id) == run

    device = service.add_device(WearableDevice(uuid4(), employee.org_id, "WR-POS-SCOPE"))
    binding = service.bind_device(
        site_id=site_id, device_id=device.id, employee_id=employee.id, shift_id=repo.list_shifts(site_id)[0].id,
        start_at=NOW, end_at=NOW + timedelta(minutes=10), issued_by=uuid4(),
    )
    position = service.ingest_position(
        site_id=site_id, binding_id=binding.id, source_id=device.id, floor_id=uuid4(),
        zone_id=None, map_id=None, calibrated=True, precision="floor", measured_at=NOW,
        received_at=NOW, expires_at=NOW + timedelta(minutes=1), actor_id=employee.user_id,
    )
    assert repo.get_position(employee.id, other_site) is None
    assert repo.list_positions(other_site) == []
    repo.delete_position(employee.id, other_site)
    assert repo.get_position(employee.id, site_id) == position


def test_robot_command_requires_verified_capabilities_even_when_constructor_enabled(resources):
    repo, base_service, site, employee, robot, _, shift = resources
    now = datetime.now(timezone.utc)
    current_shift = Shift(uuid4(), site, now - timedelta(hours=1), now + timedelta(hours=1))
    repo.put_shift(current_shift)
    repo.put_roster(Roster(uuid4(), site, employee.id, current_shift.id, current_shift.start_at, current_shift.end_at))
    assignment = base_service.create_assignment(
        site_id=site, item_id=uuid4(), employee_id=employee.id, robot_id=robot.id,
        shift_id=current_shift.id, start_at=now - timedelta(minutes=5), end_at=now + timedelta(minutes=5),
        required_skill="cleaning", required_capability="wet_scrub", assigned_by=uuid4(),
    )

    class Adapter:
        def __init__(self):
            self.submitted = []

        def submit(self, *, placement, request_id, action):
            self.submitted.append(action)
            return "accepted"

        def lookup(self, *, placement, request_id):
            return None

    class Verifier:
        def __init__(self, verified):
            self.verified = verified
            self.calls = []

        def is_verified(self, *, site_id, model_id, capability, action):
            self.calls.append((site_id, model_id, capability, action))
            return self.verified

    adapter = Adapter()
    no_verifier = ResourcesService(repo, commands_enabled=True, command_adapter=adapter)
    with pytest.raises(CommandUnavailableError, match="chưa được xác minh"):
        no_verifier.request_robot_command(
            site_id=site, assignment_id=assignment.id, actor_id=employee.user_id, request_id=uuid4(), action="start",
        )

    unverified = Verifier(False)
    service = ResourcesService(
        repo, commands_enabled=True, command_adapter=adapter, command_capability_verifier=unverified,
    )

    with pytest.raises(CommandUnavailableError, match="chưa được xác minh"):
        service.request_robot_command(
            site_id=site, assignment_id=assignment.id, actor_id=employee.user_id, request_id=uuid4(), action="start",
        )

    assert unverified.calls == [(site, robot.model_id, "wet_scrub", "start")]
    assert adapter.submitted == []

    verified = Verifier(True)
    service = ResourcesService(
        repo, commands_enabled=True, command_adapter=adapter, command_capability_verifier=verified,
    )
    command = service.request_robot_command(
        site_id=site, assignment_id=assignment.id, actor_id=employee.user_id, request_id=uuid4(), action="start",
    )
    assert command.state == "accepted"
    assert adapter.submitted == ["start"]


def test_late_position_from_returned_binding_is_rejected(resources):
    _, service, site, employee, _, _, shift = resources
    device = service.add_device(WearableDevice(uuid4(), employee.org_id, "WR-04"))
    binding = service.bind_device(
        site_id=site, device_id=device.id, employee_id=employee.id, shift_id=shift.id,
        start_at=NOW, end_at=shift.end_at, issued_by=uuid4(),
    )
    service.return_device(site, binding.id, actor_id=employee.user_id, returned_at=NOW + timedelta(minutes=5))
    with pytest.raises(ResourcesConflictError, match="phiên gán đang hoạt động"):
        service.ingest_position(
            site_id=site, binding_id=binding.id, source_id=device.id, floor_id=uuid4(),
            zone_id=uuid4(), map_id=uuid4(), calibrated=True, precision="zone",
            measured_at=NOW + timedelta(minutes=4), received_at=NOW + timedelta(minutes=6),
            expires_at=NOW + timedelta(minutes=10), actor_id=employee.user_id,
        )

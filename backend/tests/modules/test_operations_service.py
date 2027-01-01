from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app.modules.operations.domain import AlertRule, FreshnessSource
from app.modules.operations.repository import InMemoryOperationsRepository
from app.modules.operations.service import OperationsService


NOW = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)
pytestmark = pytest.mark.usefixtures("operations_repository_contract")


def make_service():
    repo = InMemoryOperationsRepository()
    service = OperationsService(repo)
    site_id = uuid4()
    rule = AlertRule(uuid4(), site_id, "source-stale", "connection", "high", 30, frozenset({uuid4()}))
    source = FreshnessSource(
        uuid4(), site_id, "robot-feed", "Robot feed", 60, 0, rule.id,
        last_measured_at=NOW - timedelta(seconds=90),
        last_received_at=NOW - timedelta(seconds=90),
    )
    repo.put_rule(rule)
    repo.put_fresh_source(source)
    return repo, service, site_id, rule, source


def test_freshness_read_marks_old_feed_and_worker_records_checks():
    repo, service, site_id, _rule, source = make_service()

    rows = service.check_freshness(site_id, now=NOW)
    assert rows[0].state == "stale"
    assert rows[0].last_received_at == NOW - timedelta(seconds=90)
    assert repo.list_fresh_checks(site_id) == []

    service.record_freshness_checks(site_id, now=NOW)
    service.record_freshness_checks(site_id, now=NOW + timedelta(seconds=1))
    checks = repo.list_fresh_checks(site_id)
    assert len(checks) == 2
    assert checks[-1].source_id == source.id
    assert checks[-1].last_measure == source.last_measured_at


def test_freshness_reads_do_not_write_checks_or_emit_alerts():
    repo, _service, site_id, rule, source = make_service()
    service = OperationsService(
        repo, work_summary=WorkSummary(), inventory_summary=StockSummary(), robot_summary=RobotSummary(),
    )

    for offset in range(5):
        now = NOW + timedelta(seconds=offset)
        assert service.check_freshness(site_id, now=now)[0].state == "stale"
        service.dashboard(site_id, now=now, floor_id=None, day=None, shift_id=None)

    assert repo.list_alerts(site_id) == []
    assert repo.list_signals(site_id) == []
    assert repo.list_fresh_checks(site_id) == []


def test_recording_same_stale_event_five_times_emits_one_signal():
    repo, service, site_id, _rule, source = make_service()

    for offset in range(5):
        service.record_freshness_checks(site_id, now=NOW + timedelta(seconds=offset))

    [alert] = repo.list_alerts(site_id)
    assert alert.count == 1
    assert len(repo.list_signals(site_id)) == 1
    assert len(repo.list_fresh_checks(site_id)) == 5
    assert repo.list_signals(site_id)[0].event_key == f"freshness:{source.id}:{source.last_received_at.isoformat()}"


@pytest.mark.parametrize("rule_state", ["disabled", "deleted"])
def test_freshness_remains_readable_when_its_alert_rule_is_disabled_or_deleted(rule_state):
    repo, service, site_id, rule, _source = make_service()
    if rule_state == "disabled":
        repo.put_rule(replace(rule, enabled=False))
    else:
        repo.remove_rule_for_test(site_id, rule.id)

    rows = service.check_freshness(site_id, now=NOW)

    assert rows[0].state == "stale"
    assert rows[0].alert_suppressed is True
    assert rows[0].alert_suppression_reason

    service.record_freshness_checks(site_id, now=NOW)
    [check] = repo.list_fresh_checks(site_id)
    assert check.alert_suppressed is True
    assert check.suppression_reason
    assert repo.list_alerts(site_id) == []


def test_freshness_uses_period_plus_grace_as_the_stale_deadline():
    site_id = uuid4()
    repo = InMemoryOperationsRepository()
    source = FreshnessSource(
        uuid4(), site_id, "robot-feed", "Robot feed", period_s=60, grace_s=30,
        alert_rule_id=None, last_received_at=NOW - timedelta(seconds=90),
    )
    repo.put_fresh_source(source)
    service = OperationsService(repo)

    assert service.check_freshness(site_id, now=NOW)[0].state == "fresh"
    assert service.check_freshness(site_id, now=NOW + timedelta(microseconds=1))[0].state == "stale"


def test_receive_source_data_rejects_timestamps_beyond_configured_future_tolerance():
    repo, _service, site_id, _rule, source = make_service()
    service = OperationsService(repo, future_time_tolerance=timedelta(seconds=10))

    with pytest.raises(ValueError, match="tương lai"):
        service.receive_source_data(
            site_id, source.id, measured_at=NOW + timedelta(seconds=11),
            received_at=NOW + timedelta(seconds=11), now=NOW,
        )

    accepted = service.receive_source_data(
        site_id, source.id, measured_at=NOW + timedelta(seconds=10),
        received_at=NOW + timedelta(seconds=10), now=NOW,
    )
    assert accepted.last_received_at == NOW + timedelta(seconds=10)


def test_missing_feed_is_recorded_without_claiming_robot_state():
    repo = InMemoryOperationsRepository()
    service = OperationsService(repo)
    site_id = uuid4()
    source = FreshnessSource(uuid4(), site_id, "file", "Import file", 60, 0, None)
    repo.put_fresh_source(source)

    [freshness] = service.check_freshness(site_id, now=NOW)

    assert freshness.state == "missing"
    assert freshness.last_received_at is None
    assert repo.list_fresh_checks(site_id) == []
    service.record_freshness_checks(site_id, now=NOW)
    [check] = repo.list_fresh_checks(site_id)
    assert check.result == "missing"
    assert check.last_measure is None


def test_late_measurement_does_not_replace_newer_received_record():
    repo, service, site_id, _rule, source = make_service()
    received = NOW + timedelta(seconds=5)
    service.receive_source_data(
        site_id, source.id, measured_at=received, received_at=received,
    )
    kept = service.receive_source_data(
        site_id, source.id, measured_at=NOW, received_at=received + timedelta(seconds=1),
    )

    assert kept.last_measured_at == received
    assert kept.last_received_at == received


def test_repeated_signal_is_deduplicated_by_event_key_and_open_alert_fingerprint():
    repo, service, site_id, rule, _source = make_service()
    first = service.publish_signal(
        site_id, rule.id, event_key="event-1", fingerprint="same-fault", summary="Feed disconnected", at=NOW,
    )
    same_event = service.publish_signal(
        site_id, rule.id, event_key="event-1", fingerprint="same-fault", summary="duplicate", at=NOW,
    )
    second = service.publish_signal(
        site_id, rule.id, event_key="event-2", fingerprint="same-fault", summary="Feed still disconnected",
        at=NOW + timedelta(seconds=4),
    )

    assert same_event.id == first.id
    assert second.id == first.id
    assert second.count == 2
    assert second.ack_due == NOW + timedelta(seconds=30)
    assert len(repo.list_signals(site_id)) == 2
    assert len(repo.list_alerts(site_id)) == 1
    assert repo.list_receipts(site_id, first.id) == [(next(iter(rule.recipients)), "pending")]


def test_enabled_alert_rule_requires_at_least_one_recipient():
    from app.modules.operations.domain import OperationsRuleError

    with pytest.raises(OperationsRuleError, match="người nhận"):
        AlertRule(uuid4(), uuid4(), "no-recipient", "fault", "high", 30, frozenset())

    disabled = AlertRule(uuid4(), uuid4(), "disabled", "fault", "high", 30, frozenset(), enabled=False)
    assert disabled.enabled is False
    with pytest.raises(OperationsRuleError, match="người nhận"):
        replace(disabled, enabled=True)


def test_acknowledgement_requires_recipient_and_preserves_ack_deadline():
    _repo, service, site_id, rule, _source = make_service()
    alert = service.publish_signal(
        site_id, rule.id, event_key="event-ack", fingerprint="ack-fault", summary="Needs acknowledgement", at=NOW,
    )
    stranger = uuid4()
    recipient = next(iter(rule.recipients))

    with pytest.raises(ValueError, match="người nhận"):
        service.acknowledge_alert(site_id, alert.id, stranger, now=NOW + timedelta(seconds=10))

    acknowledged = service.acknowledge_alert(site_id, alert.id, recipient, now=NOW + timedelta(seconds=10))
    assert acknowledged.state == "acknowledged"
    assert acknowledged.owner_id == recipient
    assert acknowledged.ack_due == NOW + timedelta(seconds=30)


def test_signal_from_another_site_is_not_visible():
    repo, service, site_id, rule, _source = make_service()
    service.publish_signal(
        site_id, rule.id, event_key="event-site", fingerprint="site-fault", summary="Local", at=NOW,
    )

    assert repo.list_alerts(uuid4()) == []


def test_incident_handler_cannot_confirm_or_close_own_incident():
    repo, _service, site_id, _rule, _source = make_service()
    service = OperationsService(repo, incident_assignees=EligibleAssignee())
    handler, reviewer = uuid4(), uuid4()
    incident = service.create_incident(
        site_id, code="INC-1", kind="cleaning", assignee_id=handler,
        due_at=NOW + timedelta(hours=1), created_at=NOW,
    )
    service.record_incident_action(
        site_id, incident.id, actor_id=handler, action="resolved", note="Đã xử lý tại chỗ", at=NOW,
    )

    with pytest.raises(ValueError, match="người xử lý"):
        service.confirm_incident(site_id, incident.id, confirmer_id=handler, at=NOW)
    with pytest.raises(ValueError, match="người xử lý"):
        service.close_incident(site_id, incident.id, actor_id=handler, at=NOW)

    confirmed = service.confirm_incident(site_id, incident.id, confirmer_id=reviewer, at=NOW)
    closed = service.close_incident(site_id, incident.id, actor_id=uuid4(), at=NOW)
    assert confirmed.confirmed_by_id == reviewer
    assert closed.state == "closed"


def test_resolved_action_cannot_reopen_a_confirmed_incident():
    repo, _service, site_id, _rule, _source = make_service()
    service = OperationsService(repo, incident_assignees=EligibleAssignee())
    handler, reviewer = uuid4(), uuid4()
    incident = service.create_incident(
        site_id, code="INC-REOPEN", kind="cleaning", assignee_id=handler,
        due_at=NOW + timedelta(hours=1), created_at=NOW,
    )
    service.record_incident_action(
        site_id, incident.id, actor_id=handler, action="resolved", note="Done", at=NOW,
    )
    service.confirm_incident(site_id, incident.id, confirmer_id=reviewer, at=NOW)

    with pytest.raises(ValueError, match="trạng thái assigned"):
        service.record_incident_action(
            site_id, incident.id, actor_id=handler, action="resolved", note="Again", at=NOW,
        )

    assert service._incident(site_id, incident.id).state == "confirmed"
    assert len(repo.list_incident_actions(site_id, incident.id)) == 1


def test_confirm_incident_is_rejected_when_kind_does_not_require_confirmation():
    _repo, _service, site_id, _rule, _source = make_service()
    service = OperationsService(_repo, incident_assignees=EligibleAssignee())
    handler = uuid4()
    incident = service.create_incident(
        site_id, code="INC-NO-CONFIRM", kind="device", assignee_id=handler,
        due_at=NOW + timedelta(hours=1), created_at=NOW,
    )
    service.record_incident_action(
        site_id, incident.id, actor_id=handler, action="resolved", note="Done", at=NOW,
    )

    with pytest.raises(ValueError, match="không yêu cầu xác nhận"):
        service.confirm_incident(site_id, incident.id, confirmer_id=uuid4(), at=NOW)


def test_incident_requiring_review_cannot_close_before_an_independent_confirmation():
    repo, _service, site_id, _rule, _source = make_service()
    service = OperationsService(repo, incident_assignees=EligibleAssignee())
    handler = uuid4()
    incident = service.create_incident(
        site_id, code="INC-2", kind="hygiene", assignee_id=handler,
        due_at=NOW + timedelta(hours=1), created_at=NOW,
    )

    with pytest.raises(ValueError, match="chưa được xác nhận"):
        service.close_incident(site_id, incident.id, actor_id=uuid4(), at=NOW)


class EligibleAssignee:
    def is_eligible_assignee(self, site_id, user_id, *, kind):
        return True


def test_incident_kind_is_normalized_and_confirmation_is_derived_from_catalog():
    _repo, _service, site_id, _rule, _source = make_service()
    service = OperationsService(_repo, incident_assignees=EligibleAssignee())

    incident = service.create_incident(
        site_id, code="INC-KIND", kind="CLEANING", assignee_id=uuid4(),
        due_at=NOW + timedelta(hours=1), created_at=NOW,
    )

    assert incident.kind == "cleaning"
    assert incident.requires_confirmation is True

    with pytest.raises(ValueError, match="loại sự cố"):
        service.create_incident(
            site_id, code="INC-UNKNOWN", kind="client-defined", assignee_id=uuid4(),
            due_at=NOW + timedelta(hours=1), created_at=NOW,
        )


def test_incident_creation_fails_closed_without_assignee_service():
    _repo, service, site_id, _rule, _source = make_service()
    with pytest.raises(RuntimeError, match="xác minh người được giao"):
        service.create_incident(
            site_id, code="INC-3", kind="device", assignee_id=uuid4(),
            due_at=NOW + timedelta(hours=1), created_at=NOW,
        )


class WorkSummary:
    def summarize(self, site_id, *, floor_id, day, shift_id, now):
        return {"due": 8, "unassigned": 2, "overdue": 1, "closed": 5}


class StockSummary:
    def count_low_stock(self, site_id):
        return 3


class RobotSummary:
    def count_faulty_robots(self, site_id, *, floor_id):
        return 1


def test_dashboard_combines_alert_freshness_work_and_inventory_snapshot():
    repo, _service, site_id, _rule, _source = make_service()
    service = OperationsService(
        repo, work_summary=WorkSummary(), inventory_summary=StockSummary(), robot_summary=RobotSummary(),
    )
    service.record_freshness_checks(site_id, now=NOW)
    snapshot = service.dashboard(site_id, now=NOW, floor_id=None, day=None, shift_id=None)

    assert snapshot.open_alerts == 1
    assert snapshot.stale_sources == 1
    assert snapshot.low_stock == 3
    assert snapshot.faulty_robots == 1
    assert snapshot.tickets == {"due": 8, "unassigned": 2, "overdue": 1, "closed": 5}


def test_dashboard_fails_closed_when_required_owner_service_is_missing():
    _repo, service, site_id, _rule, _source = make_service()
    from app.modules.operations.service import OperationsDependencyUnavailable

    with pytest.raises(OperationsDependencyUnavailable):
        service.dashboard(site_id, now=NOW, floor_id=None, day=None, shift_id=None)


class LocationProvider:
    def __init__(self, position, binding, assignment, shift, employee=None, robot=None, placement=None):
        self.position = position
        self.binding = binding
        self.assignment = assignment
        self.shift = shift
        self.employee = employee
        self.robot = robot
        self.placement = placement

    def get_position(self, site_id, employee_id, *, now):
        return self.position

    def list_bindings(self, site_id):
        return [self.binding] if self.binding else []

    def list_assignments(self, site_id):
        return [self.assignment] if self.assignment else []

    def list_shifts(self, site_id):
        return [self.shift] if self.shift else []

    def list_employees(self, org_id):
        return [self.employee] if self.employee else []

    def list_robots(self, site_id):
        return [self.robot] if self.robot else []

    def list_placements(self, site_id):
        return [self.placement] if self.placement else []

    def robot_availability(self, site_id, robot_id):
        from types import SimpleNamespace
        return SimpleNamespace(robot_id=robot_id, state="ready", available=True, blocked_reason=None)


class FloorMapProvider:
    def __init__(self, floor_map):
        self.floor_map = floor_map

    def get_floor_map(self, site_id, floor_id, *, at):
        return self.floor_map


def test_employee_location_returns_only_coarse_position_during_active_binding_assignment_and_shift():
    from app.modules.resources.domain import Assignment, Binding, Employee, Position, Shift
    from app.modules.resources.domain import BindingState

    site_id, org_id, employee_id, user_id = uuid4(), uuid4(), uuid4(), uuid4()
    floor_id, zone_id, shift_id, binding_id = uuid4(), uuid4(), uuid4(), uuid4()
    shift = Shift(shift_id, site_id, NOW - timedelta(hours=1), NOW + timedelta(hours=1))
    binding = Binding(binding_id, site_id, uuid4(), employee_id, shift_id,
                      NOW - timedelta(hours=1), NOW + timedelta(hours=1), uuid4(), BindingState.ACTIVE)
    assignment = Assignment(uuid4(), site_id, uuid4(), employee_id, None, shift_id,
                            NOW - timedelta(minutes=20), NOW + timedelta(minutes=20), None, None, user_id)
    position = Position(uuid4(), site_id, binding_id, employee_id, uuid4(), floor_id, zone_id, None,
                        False, "floor", NOW, NOW, NOW + timedelta(minutes=2))
    provider = LocationProvider(position, binding, assignment, shift)
    service = OperationsService(InMemoryOperationsRepository(), resources=provider)

    location = service.employee_location(site_id, employee_id, now=NOW)

    assert location is not None
    assert location.floor_id == floor_id
    assert location.zone_id is None
    assert not hasattr(location, "x")
    assert not hasattr(location, "y")


def test_employee_location_hides_expired_position_and_position_outside_active_assignment():
    from app.modules.resources.domain import Assignment, Binding, Position, Shift, BindingState

    site_id, employee_id, shift_id, binding_id = uuid4(), uuid4(), uuid4(), uuid4()
    shift = Shift(shift_id, site_id, NOW - timedelta(hours=1), NOW + timedelta(hours=1))
    binding = Binding(binding_id, site_id, uuid4(), employee_id, shift_id,
                      NOW - timedelta(hours=1), NOW + timedelta(hours=1), uuid4(), BindingState.ACTIVE)
    expired = Position(uuid4(), site_id, binding_id, employee_id, uuid4(), uuid4(), uuid4(), uuid4(),
                       True, "zone", NOW - timedelta(minutes=10), NOW - timedelta(minutes=10), NOW)
    provider = LocationProvider(expired, binding, None, shift)
    service = OperationsService(InMemoryOperationsRepository(), resources=provider)

    assert service.employee_location(site_id, employee_id, now=NOW) is None


def test_employee_location_hides_position_without_current_assignment_or_shift():
    from app.modules.resources.domain import Assignment, Binding, Position, Shift, BindingState

    site_id, employee_id, shift_id, binding_id = uuid4(), uuid4(), uuid4(), uuid4()
    shift = Shift(shift_id, site_id, NOW - timedelta(hours=2), NOW)
    binding = Binding(binding_id, site_id, uuid4(), employee_id, shift_id,
                      NOW - timedelta(hours=1), NOW + timedelta(hours=1), uuid4(), BindingState.ACTIVE)
    assignment = Assignment(uuid4(), site_id, uuid4(), employee_id, None, shift_id,
                            NOW - timedelta(minutes=20), NOW + timedelta(minutes=20), None, None, uuid4())
    position = Position(uuid4(), site_id, binding_id, employee_id, uuid4(), uuid4(), uuid4(), uuid4(),
                        True, "zone", NOW, NOW, NOW + timedelta(minutes=2))
    provider = LocationProvider(position, binding, assignment, shift)
    service = OperationsService(InMemoryOperationsRepository(), resources=provider)

    assert service.employee_location(site_id, employee_id, now=NOW) is None


def test_uncalibrated_floor_map_returns_only_floor_and_zones_without_polygons():
    from app.modules.operations.domain import FloorMapSource, ZoneMapSource

    site_id, floor_id = uuid4(), uuid4()
    zone = ZoneMapSource(uuid4(), "Zone A", "active", ((0.0, 0.0), (5.0, 0.0), (5.0, 5.0)))
    floor_map = FloorMapSource(site_id, floor_id, 3, False, (zone,))
    service = OperationsService(InMemoryOperationsRepository(), maps=FloorMapProvider(floor_map))

    result = service.floor_map(site_id, floor_id, at=NOW)

    assert result.calibrated is False
    assert result.zones[0].zone_id == zone.zone_id
    assert result.zones[0].polygon is None


def test_robot_detail_uses_service_summary_and_site_placement():
    from app.modules.resources.domain import Placement, Robot

    site_id, robot_id = uuid4(), uuid4()
    robot = Robot(robot_id, uuid4(), "serial-1", "robot-1", "ready")
    placement = Placement(uuid4(), site_id, robot_id, "R-01", "vendor-1", NOW - timedelta(days=1))
    service = OperationsService(
        InMemoryOperationsRepository(), resources=LocationProvider(None, None, None, None, robot=robot, placement=placement),
    )

    detail = service.robot_detail(site_id, robot_id)

    assert detail.robot_id == robot_id
    assert detail.local_code == "R-01"
    assert detail.available is True


class ReportProvider:
    def __init__(self):
        self.as_of = None

    def build_report(self, site_id, *, from_day, to_day, as_of, scope):
        self.as_of = as_of
        return (
            {"completed": 8, "first_pass_rate": None, "=HYPERLINK(\"x\")": 1},
            {"completed": 6, "first_pass_rate": None, "=HYPERLINK(\"x\")": 0},
            {"completed": "tickets", "first_pass_rate": "%", "=HYPERLINK(\"x\")": "count"},
        )


def test_report_job_stores_period_and_scope_and_computes_comparison_without_fake_ratio():
    from datetime import date

    provider = ReportProvider()
    service = OperationsService(InMemoryOperationsRepository(), report_data=provider)
    site_id, user_id, floor_id = uuid4(), uuid4(), uuid4()
    job = service.create_report(
        site_id, user_id, from_day=date(2026, 12, 1), to_day=date(2026, 12, 31), as_of=NOW,
        scope=("floor", floor_id),
    )

    assert job.scope_kind == "floor"
    assert job.scope_id == floor_id
    assert job.differences["completed"] == 2
    assert job.differences["first_pass_rate"] is None
    assert job.units["completed"] == "tickets"
    assert provider.as_of == NOW


def test_report_fails_closed_when_provider_returns_incomplete_comparison_or_units():
    from datetime import date

    class IncompleteReport:
        def build_report(self, site_id, *, from_day, to_day, as_of, scope):
            return ({"completed": 8}, {}, {})

    service = OperationsService(InMemoryOperationsRepository(), report_data=IncompleteReport())
    with pytest.raises(RuntimeError, match="trả thiếu chỉ tiêu"):
        service.create_report(
            uuid4(), uuid4(), from_day=date(2026, 12, 1), to_day=date(2026, 12, 31), as_of=NOW,
        )


def test_report_csv_export_neutralizes_formula_cells_and_records_export():
    from datetime import date

    repo = InMemoryOperationsRepository()
    service = OperationsService(repo, report_data=ReportProvider())
    site_id, user_id = uuid4(), uuid4()
    job = service.create_report(
        site_id, user_id, from_day=date(2026, 12, 1), to_day=date(2026, 12, 31), as_of=NOW,
    )

    export = service.export_report(site_id, job.id, user_id, at=NOW)

    assert "'=HYPERLINK" in export.content
    assert "—" in export.content
    assert "tickets" in export.content
    assert len(repo.list_report_exports(site_id, job.id)) == 1


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("\tabc", "'\tabc"),
        ("\r=1", "'\r=1"),
        (" =1", " =1"),
        ("=1+1", "'=1+1"),
        (-3, "-3"),
        ("@x", "'@x"),
        ("\u00a0=1", "'\u00a0=1"),
        ("\x00+1", "'\x00+1"),
    ],
)
def test_csv_safe_only_escapes_dangerous_leading_text(value, expected):
    assert OperationsService._csv_safe(value) == expected


def test_report_export_fails_closed_when_report_provider_is_missing():
    from datetime import date

    service = OperationsService(InMemoryOperationsRepository())
    with pytest.raises(RuntimeError, match="nguồn số liệu báo cáo"):
        service.create_report(
            uuid4(), uuid4(), from_day=date(2026, 12, 1), to_day=date(2026, 12, 31), as_of=NOW,
        )


class PartialWorkSummary:
    def __init__(self, missing_site):
        self.missing_site = missing_site

    def summarize(self, site_id, *, floor_id, day, shift_id, now):
        if site_id == self.missing_site:
            from app.modules.operations.service import OperationsDependencyUnavailable
            raise OperationsDependencyUnavailable("source unavailable")
        return {"due": 4, "unassigned": 1, "overdue": 0, "closed": 2}


def test_multisite_overview_keeps_site_row_when_a_source_is_missing():
    repo = InMemoryOperationsRepository()
    site_a, site_b = uuid4(), uuid4()
    repo.put_fresh_source(FreshnessSource(uuid4(), site_a, "a-feed", "A feed", 60, 0, None,
                                          NOW - timedelta(seconds=5), NOW - timedelta(seconds=5)))
    service = OperationsService(
        repo, work_summary=PartialWorkSummary(site_b), inventory_summary=StockSummary(),
        robot_summary=RobotSummary(),
    )

    rows = service.multisite_overview((site_a, site_b), now=NOW)

    assert [row.site_id for row in rows] == [site_a, site_b]
    assert rows[0].due == 4
    assert rows[1].due is None
    assert "orders" in rows[1].missing_sources
    assert "freshness" in rows[1].missing_sources


def test_multisite_does_not_swallow_unexpected_source_errors():
    class BrokenWorkSummary:
        def summarize(self, site_id, *, floor_id, day, shift_id, now):
            raise ValueError("unexpected source bug")

    service = OperationsService(
        InMemoryOperationsRepository(), work_summary=BrokenWorkSummary(),
        inventory_summary=StockSummary(), robot_summary=RobotSummary(),
    )

    with pytest.raises(ValueError, match="unexpected source bug"):
        service.multisite_overview((uuid4(),), now=NOW)

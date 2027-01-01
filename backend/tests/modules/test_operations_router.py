from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.modules.admin.domain import Grant, Role
from app.modules.operations.domain import AlertRule
from app.modules.operations.repository import InMemoryOperationsRepository
from app.modules.operations.router import (
    OperationsAccessContext,
    create_incident,
    get_access_context,
    get_dashboard,
    get_multisite_overview,
    get_employee_location,
    get_floor_map,
    get_report_export_content,
    create_report,
    export_report,
    get_robot_detail,
    get_operations_service,
    list_alerts,
)
from app.modules.operations.service import OperationsDependencyUnavailable, OperationsNotFoundError, OperationsService
from app.modules.operations.schemas import ReportCreate


NOW = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)
pytestmark = pytest.mark.usefixtures("operations_repository_contract")


def make_context(role: Role, permission: str | None = None) -> OperationsAccessContext:
    user_id, site_id = uuid4(), uuid4()
    grant = Grant(
        user_id, site_id, role, NOW - timedelta(days=1), None, "active", 1,
        scopes=frozenset({("site", None)}),
        explicit=frozenset({permission}) if permission else frozenset(),
    )
    return OperationsAccessContext(user_id, site_id, [grant], NOW)


def test_router_fails_closed_without_auth_context_or_repository():
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    with pytest.raises(HTTPException) as missing_context:
        get_access_context(request)
    assert missing_context.value.status_code == 503

    with pytest.raises(HTTPException) as missing_service:
        get_operations_service(request)
    assert missing_service.value.status_code == 503


def test_router_uses_server_context_and_scopes_results_to_server_site():
    context = make_context(Role.GS)
    repo = InMemoryOperationsRepository()
    service = OperationsService(repo)
    rule = AlertRule(uuid4(), context.site_id, "robot", "robot", "high", 30, frozenset({context.user_id}))
    repo.put_rule(rule)
    service.publish_signal(
        context.site_id, rule.id, event_key="e1", fingerprint="fault", summary="local fault", at=NOW,
    )

    rows = list_alerts(context=context, service=service)

    assert len(rows) == 1
    assert rows[0].site_id == context.site_id
    # Request headers are not arguments to the handler; only the server-resolved context controls scope.
    assert repo.list_alerts(uuid4()) == []


def test_router_checks_is_allowed_grant_before_reading_site_data():
    context = make_context(Role.TK)
    with pytest.raises(HTTPException) as denied:
        list_alerts(context=context, service=OperationsService(InMemoryOperationsRepository()))
    assert denied.value.status_code == 403


def test_context_dependency_returns_only_configured_server_provider_result():
    context = make_context(Role.GS)
    request = SimpleNamespace(app=SimpleNamespace(
        state=SimpleNamespace(operations_access_context_provider=lambda _request: context),
    ))
    assert get_access_context(request) is context


def test_dashboard_route_returns_503_if_owner_service_protocols_are_unavailable():
    context = make_context(Role.GS)
    with pytest.raises(HTTPException) as unavailable:
        get_dashboard(
            floor_id=None, day=None, shift_id=None, context=context,
            service=OperationsService(InMemoryOperationsRepository()),
        )
    assert unavailable.value.status_code == 503


def test_robot_detail_permission_is_evaluated_against_requested_robot_resource():
    base = make_context(Role.GS)
    robot_id = uuid4()
    grant = replace(base.grants[0], scopes=frozenset({("robot", robot_id)}))
    context = replace(base, grants=[grant])
    service = OperationsService(InMemoryOperationsRepository())

    with pytest.raises(HTTPException) as denied:
        get_robot_detail(uuid4(), context=context, service=service)
    assert denied.value.status_code == 403

    with pytest.raises(HTTPException) as unavailable:
        get_robot_detail(robot_id, context=context, service=service)
    assert unavailable.value.status_code == 503


def test_zone_scoped_grant_gets_only_its_zone_from_floor_map():
    from app.modules.operations.domain import FloorMapSource, ZoneMapSource

    class Maps:
        def get_floor_map(self, site_id, floor_id, *, at):
            return FloorMapSource(site_id, floor_id, 1, False, (
                ZoneMapSource(zone_a, "A", "active", ((0.0, 0.0),)),
                ZoneMapSource(zone_b, "B", "active", ((1.0, 1.0),)),
            ))

    base = make_context(Role.GS)
    floor_id, zone_a, zone_b = uuid4(), uuid4(), uuid4()
    grant = replace(base.grants[0], scopes=frozenset({("zone", zone_a)}))
    context = replace(base, grants=[grant])
    service = OperationsService(InMemoryOperationsRepository(), maps=Maps())

    result = get_floor_map(floor_id, context=context, service=service)

    assert [zone.zone_id for zone in result.zones] == [zone_a]
    assert result.zones[0].polygon is None


class ReportData:
    def build_report(self, site_id, *, from_day, to_day, as_of, scope):
        return ({"closed": 4}, {"closed": 3}, {"closed": "tickets"})


def test_report_create_checks_resource_scope_and_export_needs_dedicated_permission():
    base = make_context(Role.GS)
    floor_id = uuid4()
    grant = replace(base.grants[0], scopes=frozenset({("floor", floor_id)}))
    context = replace(base, grants=[grant])
    service = OperationsService(InMemoryOperationsRepository(), report_data=ReportData())
    body = ReportCreate(
        from_day=date(2026, 12, 1), to_day=date(2026, 12, 31), scope_kind="floor", scope_id=floor_id,
    )

    report = create_report(body, context=context, service=service)

    assert report.scope_kind == "floor"
    with pytest.raises(HTTPException) as denied:
        export_report(report.id, context=context, service=service)
    assert denied.value.status_code == 403


def test_multisite_overview_is_intersection_of_session_and_server_grants():
    from app.modules.operations.domain import FreshnessSource

    base = make_context(Role.QL)
    site_a, site_b, site_c = base.site_id, uuid4(), uuid4()
    grant_b = Grant(
        base.user_id, site_b, Role.QL, NOW - timedelta(days=1), None, "active", 1,
        scopes=frozenset({("site", None)}),
    )
    context = replace(base, grants=[base.grants[0], grant_b],
                      session_site_ids=frozenset({site_a, site_b, site_c}))

    class Work:
        def summarize(self, site_id, *, floor_id, day, shift_id, now):
            if site_id == site_b:
                    raise OperationsDependencyUnavailable("site source offline")
            return {"due": 2}

    class Inventory:
        def count_low_stock(self, site_id): return 0

    class Robots:
        def count_faulty_robots(self, site_id, *, floor_id): return 0

    repo = InMemoryOperationsRepository()
    repo.put_fresh_source(FreshnessSource(
        uuid4(), site_a, "feed-a", "A", 60, 0, None, NOW - timedelta(seconds=5), NOW - timedelta(seconds=5),
    ))
    service = OperationsService(repo, work_summary=Work(), inventory_summary=Inventory(), robot_summary=Robots())

    overview = get_multisite_overview(context=context, service=service)

    by_site = {row.site_id: row for row in overview.sites}
    assert set(by_site) == {site_a, site_b}
    assert by_site[site_b].due is None
    assert "orders" in by_site[site_b].missing_sources
    assert overview.assigned_site_count == 2
    assert overview.complete_site_count == 1
    assert overview.coverage_ratio == 0.5
    assert overview.totals["due"] == 2
    assert overview.coverage_by_metric["due"] == 1
    assert overview.coverage_by_metric["faulty_robots"] == 2


def test_multisite_overview_does_not_add_current_site_outside_server_session():
    base = make_context(Role.QL)
    site_a, site_b = base.site_id, uuid4()
    grant_b = Grant(
        base.user_id, site_b, Role.QL, NOW - timedelta(days=1), None, "active", 1,
        scopes=frozenset({("site", None)}),
    )
    context = replace(base, grants=[base.grants[0], grant_b], session_site_ids=frozenset({site_b}))

    class Work:
        def summarize(self, site_id, *, floor_id, day, shift_id, now):
            return {"due": 0}

    class Inventory:
        def count_low_stock(self, site_id): return 0

    class Robots:
        def count_faulty_robots(self, site_id, *, floor_id): return 0

    service = OperationsService(
        InMemoryOperationsRepository(), work_summary=Work(), inventory_summary=Inventory(),
        robot_summary=Robots(),
    )

    overview = get_multisite_overview(context=context, service=service)

    assert [row.site_id for row in overview.sites] == [site_b]
    assert overview.assigned_site_count == 1


def test_field_reporter_sees_only_alerts_addressed_to_their_user():
    context = make_context(Role.VH)
    repo = InMemoryOperationsRepository()
    service = OperationsService(repo)
    own_rule = AlertRule(uuid4(), context.site_id, "own", "fault", "high", 30, frozenset({context.user_id}))
    other_rule = AlertRule(uuid4(), context.site_id, "other", "fault", "high", 30, frozenset({uuid4()}))
    repo.put_rule(own_rule)
    repo.put_rule(other_rule)
    service.publish_signal(
        context.site_id, own_rule.id, event_key="vh-own", fingerprint="own", summary="assigned", at=NOW,
    )
    service.publish_signal(
        context.site_id, other_rule.id, event_key="vh-other", fingerprint="other", summary="not assigned", at=NOW,
    )

    rows = list_alerts(context=context, service=service)

    assert [row.fingerprint for row in rows] == ["own"]


def test_field_reporter_cannot_read_site_dashboard():
    context = make_context(Role.VH)
    with pytest.raises(HTTPException) as denied:
        get_dashboard(floor_id=None, day=None, shift_id=None,
                      context=context, service=OperationsService(InMemoryOperationsRepository()))
    assert denied.value.status_code == 403


def test_incident_kind_schema_normalizes_case_and_rejects_unknown_values():
    from pydantic import ValidationError

    from app.modules.operations.schemas import IncidentCreate

    body = IncidentCreate.model_validate({
        "code": "INC-CASE", "kind": "CLEANING", "assignee_id": str(uuid4()),
        "due_at": (NOW + timedelta(hours=1)).isoformat(),
    })
    assert body.kind.value == "cleaning"

    with pytest.raises(ValidationError):
        IncidentCreate.model_validate({
            "code": "INC-UNKNOWN", "kind": "made-up", "assignee_id": str(uuid4()),
            "due_at": (NOW + timedelta(hours=1)).isoformat(),
        })


def test_incident_route_derives_confirmation_from_normalized_kind():
    context = make_context(Role.QL)

    class Assignees:
        def is_eligible_assignee(self, site_id, user_id, *, kind):
            return True

    service = OperationsService(InMemoryOperationsRepository(), incident_assignees=Assignees())
    from app.modules.operations.schemas import IncidentCreate
    body = IncidentCreate(
        code="INC-ROUTE", kind="CLEANING", assignee_id=uuid4(), due_at=NOW + timedelta(hours=1),
    )

    incident = create_incident(body, context=context, service=service)

    assert incident.kind == "cleaning"
    assert incident.requires_confirmation is True


def test_alert_list_marks_acknowledgement_deadlines_that_have_passed():
    context = make_context(Role.GS)
    repo = InMemoryOperationsRepository()
    rule = AlertRule(uuid4(), context.site_id, "late", "fault", "high", 30, frozenset({context.user_id}))
    repo.put_rule(rule)
    service = OperationsService(repo)
    service.publish_signal(
        context.site_id, rule.id, event_key="late-event", fingerprint="late", summary="Late ack",
        at=context.now - timedelta(minutes=1),
    )

    [alert] = list_alerts(context=context, service=service)

    assert alert.ack_overdue is True


def test_employee_location_checks_permission_before_query_and_hides_missing_for_scoped_user():
    context = make_context(Role.TK)

    class MustNotLookup:
        def employee_location(self, site_id, employee_id, *, now):
            raise AssertionError("location lookup ran before access check")

    with pytest.raises(HTTPException) as denied:
        get_employee_location(uuid4(), context=context, service=MustNotLookup())

    assert denied.value.status_code == 403


def test_employee_location_returns_403_for_an_out_of_scope_floor():
    base = make_context(Role.GS)
    allowed_floor, hidden_floor, employee_id = uuid4(), uuid4(), uuid4()
    grant = replace(base.grants[0], scopes=frozenset({("floor", allowed_floor)}))
    context = replace(base, grants=[grant])

    class LocationService:
        def employee_location(self, site_id, employee_id, *, now):
            from app.modules.operations.domain import StaffLocation
            return StaffLocation(site_id, employee_id, hidden_floor, None, now, now + timedelta(minutes=1))

    with pytest.raises(HTTPException) as denied:
        get_employee_location(employee_id, context=context, service=LocationService())

    assert denied.value.status_code == 403


def test_site_wide_location_viewer_gets_404_for_employee_without_visible_location():
    context = make_context(Role.GS)

    class NoLocation:
        def employee_location(self, site_id, employee_id, *, now):
            return None

    with pytest.raises(HTTPException) as missing:
        get_employee_location(uuid4(), context=context, service=NoLocation())

    assert missing.value.status_code == 404


def test_report_export_denial_happens_before_report_or_export_lookup():
    context = make_context(Role.GS)

    class MustNotLookup:
        lookups = 0

        def get_report(self, site_id, report_id):
            self.lookups += 1
            raise AssertionError("report lookup ran before export permission check")

        def get_report_export(self, site_id, export_id):
            self.lookups += 1
            raise AssertionError("export lookup ran before export permission check")

    service = MustNotLookup()
    with pytest.raises(HTTPException) as report_denied:
        export_report(uuid4(), context=context, service=service)
    assert report_denied.value.status_code == 403
    with pytest.raises(HTTPException) as export_denied:
        get_report_export_content(uuid4(), context=context, service=service)
    assert export_denied.value.status_code == 403
    assert service.lookups == 0


def test_authorized_site_wide_export_gets_404_for_missing_report_or_file():
    # 03.export_report là quyền có điều kiện: vai trò QL cộng dòng cho phép tường minh trong grant.
    context = make_context(Role.QL, "03.export_report")

    class MissingReports:
        def get_report(self, site_id, report_id):
            raise OperationsNotFoundError("missing report")

        def get_report_export(self, site_id, export_id):
            raise OperationsNotFoundError("missing export")

    service = MissingReports()
    with pytest.raises(HTTPException) as missing_report:
        export_report(uuid4(), context=context, service=service)
    with pytest.raises(HTTPException) as missing_file:
        get_report_export_content(uuid4(), context=context, service=service)

    assert missing_report.value.status_code == 404
    assert missing_file.value.status_code == 404

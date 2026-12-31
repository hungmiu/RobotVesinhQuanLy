from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app.modules.operations.domain import AlertRule, FreshnessSource
from app.modules.operations.repository import InMemoryOperationsRepository
from app.modules.operations.service import OperationsService


NOW = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)


def make_service():
    repo = InMemoryOperationsRepository()
    service = OperationsService(repo)
    site_id = uuid4()
    rule = AlertRule(uuid4(), site_id, "source-stale", "connection", "high", 30, frozenset({uuid4()}))
    source = FreshnessSource(
        uuid4(), site_id, "robot-feed", "Robot feed", 60, rule.id,
        last_measured_at=NOW - timedelta(seconds=90),
        last_received_at=NOW - timedelta(seconds=90),
    )
    repo.put_rule(rule)
    repo.put_fresh_source(source)
    return repo, service, site_id, rule, source


def test_freshness_marks_old_feed_and_records_each_missing_check():
    repo, service, site_id, _rule, source = make_service()

    rows = service.check_freshness(site_id, now=NOW)
    assert rows[0].state == "stale"
    assert rows[0].last_received_at == NOW - timedelta(seconds=90)
    assert len(repo.list_fresh_checks(site_id)) == 1

    # A later check is a separate audit record even when the feed is still absent/stale.
    service.check_freshness(site_id, now=NOW + timedelta(seconds=1))
    checks = repo.list_fresh_checks(site_id)
    assert len(checks) == 2
    assert checks[-1].source_id == source.id
    assert checks[-1].last_measure == source.last_measured_at


def test_missing_feed_is_recorded_without_claiming_robot_state():
    repo = InMemoryOperationsRepository()
    service = OperationsService(repo)
    site_id = uuid4()
    source = FreshnessSource(uuid4(), site_id, "file", "Import file", 60, None)
    repo.put_fresh_source(source)

    [freshness] = service.check_freshness(site_id, now=NOW)

    assert freshness.state == "missing"
    assert freshness.last_received_at is None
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
        due_at=NOW + timedelta(hours=1), created_at=NOW, requires_confirmation=True,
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


def test_incident_requiring_review_cannot_close_before_an_independent_confirmation():
    repo, _service, site_id, _rule, _source = make_service()
    service = OperationsService(repo, incident_assignees=EligibleAssignee())
    handler = uuid4()
    incident = service.create_incident(
        site_id, code="INC-2", kind="device", assignee_id=handler,
        due_at=NOW + timedelta(hours=1), created_at=NOW, requires_confirmation=True,
    )

    with pytest.raises(ValueError, match="chưa được xác nhận"):
        service.close_incident(site_id, incident.id, actor_id=uuid4(), at=NOW)


class EligibleAssignee:
    def is_eligible_assignee(self, site_id, user_id, *, kind):
        return True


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

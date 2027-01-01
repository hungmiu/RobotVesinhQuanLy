from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from threading import Barrier
from time import sleep
from uuid import uuid4

import pytest

from app.modules.operations.domain import (
    AlertRule, FreshnessCheck, FreshnessSource, IncidentAction, ReportExport, Signal,
)
from app.modules.operations.service import OperationsConflictError, OperationsService


NOW = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)
pytestmark = pytest.mark.usefixtures("operations_repository_contract")


class ReportProvider:
    def build_report(self, site_id, *, from_day, to_day, as_of, scope):
        return ({"completed": 8, "first_pass_rate": 0.75}, {"completed": 6, "first_pass_rate": 0.5},
                {"completed": "orders", "first_pass_rate": "%"})


class EligibleAssignee:
    def is_eligible_assignee(self, site_id, user_id, *, kind):
        return True

    def is_valid_target(self, site_id, *, alert_id=None, order_id=None, placement_id=None):
        return True


def seeded_records(repository):
    site_a, site_b = uuid4(), uuid4()
    user_a, user_b = uuid4(), uuid4()
    rule = AlertRule(uuid4(), site_a, f"R-{uuid4().hex}", "connection", "high", 60,
                     frozenset({user_a, user_b}))
    source = FreshnessSource(uuid4(), site_a, f"S-{uuid4().hex}", "Feed", 60, 10, rule.id,
                             NOW - timedelta(seconds=5), NOW - timedelta(seconds=4))
    repository.put_rule(rule)
    repository.put_fresh_source(source)
    check = FreshnessCheck(uuid4(), site_a, source.id, NOW, source.last_measured_at, "fresh")
    repository.add_fresh_check(check)
    service = OperationsService(repository, incident_assignees=EligibleAssignee(), report_data=ReportProvider())
    alert = service.publish_signal(site_a, rule.id, event_key=f"E-{uuid4().hex}", fingerprint="fingerprint-a",
                                   summary="source signal", at=NOW, source_id=source.id)
    [signal] = repository.list_signals(site_a)
    receipt = repository.get_receipt(site_a, alert.id, user_a)
    incident = service.create_incident(
        site_a, code=f"I-{uuid4().hex}", kind="device", assignee_id=user_a,
        due_at=NOW + timedelta(hours=1), created_at=NOW, alert_id=alert.id,
    )
    action = service.record_incident_action(site_a, incident.id, actor_id=user_a,
                                            action="started", note="started", at=NOW)
    report = service.create_report(site_a, user_a, from_day=date(2026, 12, 1), to_day=date(2026, 12, 31),
                                   as_of=NOW, scope=("floor", uuid4()))
    export = service.export_report(site_a, report.id, user_a, at=NOW)
    return locals()


def test_every_site_facing_read_hides_site_a_ids_from_site_b(operations_repository_contract):
    _backend, repository = operations_repository_contract
    d = seeded_records(repository)
    site_a, site_b = d["site_a"], d["site_b"]

    assert repository.list_fresh_sources(site_b) == []
    assert repository.get_fresh_source(site_b, d["source"].id) is None
    assert repository.get_fresh_source_for_update(site_b, d["source"].id) is None
    assert repository.list_fresh_checks(site_b) == []
    assert repository.get_rule(site_b, d["rule"].id) is None
    assert repository.find_signal_by_event_key(site_b, d["signal"].event_key) is None
    assert repository.find_open_alert(site_b, d["rule"].id, "fingerprint-a") is None
    assert repository.find_open_alert_for_update(site_b, d["rule"].id, "fingerprint-a") is None
    assert repository.get_alert(site_b, d["alert"].id) is None
    assert repository.get_alert_for_update(site_b, d["alert"].id) is None
    assert repository.list_alerts(site_b) == []
    assert repository.list_signals(site_b) == []
    assert repository.get_receipt(site_b, d["alert"].id, d["user_a"]) is None
    assert repository.list_receipts(site_b, d["alert"].id) == []
    assert repository.get_incident(site_b, d["incident"].id) is None
    assert repository.get_incident_for_update(site_b, d["incident"].id) is None
    assert repository.list_incidents(site_b) == []
    assert repository.list_incident_actions(site_b, d["incident"].id) == []
    assert repository.get_report(site_b, d["report"].id) is None
    assert repository.list_reports(site_b) == []
    assert repository.list_report_exports(site_b, d["report"].id) == []
    assert repository.get_report_export(site_b, d["export"].id) is None

    changed = (
        lambda: repository.put_fresh_source(replace(d["source"], site_id=site_b)),
        lambda: repository.put_rule(replace(d["rule"], site_id=site_b)),
        lambda: repository.put_alert(replace(d["alert"], site_id=site_b)),
        lambda: repository.put_signal(replace(d["signal"], site_id=site_b)),
        lambda: repository.put_receipt(replace(d["receipt"], site_id=site_b)),
        lambda: repository.put_incident(replace(d["incident"], site_id=site_b)),
        lambda: repository.add_fresh_check(replace(
            FreshnessCheck(uuid4(), site_b, d["source"].id, NOW, None, "fresh"), id=uuid4(),
        )),
        lambda: repository.add_incident_action(replace(d["action"], site_id=site_b)),
        lambda: repository.put_report(replace(d["report"], site_id=site_b)),
        lambda: repository.add_report_export(site_b, replace(d["export"], id=uuid4())),
    )
    for write in changed:
        with pytest.raises(ValueError):
            write()

    assert repository.get_alert(site_a, d["alert"].id) == d["alert"]
    assert repository.get_incident(site_a, d["incident"].id) == d["incident"]
    assert repository.get_report(site_a, d["report"].id) == d["report"]


def test_repository_lists_follow_insertion_order_in_both_adapters(operations_repository_contract):
    _backend, repository = operations_repository_contract
    d = seeded_records(repository)
    service = OperationsService(repository, incident_assignees=EligibleAssignee(), report_data=ReportProvider())
    source2 = FreshnessSource(uuid4(), d["site_a"], f"S-{uuid4().hex}", "Feed 2", 60, 10, d["rule"].id)
    repository.put_fresh_source(source2)
    check2 = FreshnessCheck(uuid4(), d["site_a"], source2.id, NOW - timedelta(days=1), None, "missing")
    repository.add_fresh_check(check2)
    later_inserted_older_alert = service.publish_signal(
        d["site_a"], d["rule"].id, event_key=f"E-{uuid4().hex}", fingerprint="fingerprint-b",
        summary="second signal", at=NOW - timedelta(hours=1), source_id=d["source"].id,
    )
    [first_alert, second_alert] = repository.list_alerts(d["site_a"])
    assert first_alert.id == d["alert"].id
    assert second_alert.id == later_inserted_older_alert.id
    [first_signal, second_signal] = repository.list_signals(d["site_a"])
    assert first_signal.id == d["signal"].id
    assert second_signal.alert_id == later_inserted_older_alert.id
    assert [row.id for row in repository.list_fresh_sources(d["site_a"])] == [d["source"].id, source2.id]
    assert [row.id for row in repository.list_fresh_checks(d["site_a"])] == [d["check"].id, check2.id]
    incident2 = service.create_incident(
        d["site_a"], code=f"I-{uuid4().hex}", kind="device", assignee_id=d["user_a"],
        due_at=NOW + timedelta(hours=1), created_at=NOW,
    )
    action2 = service.record_incident_action(
        d["site_a"], d["incident"].id, actor_id=d["user_a"], action="started", note="older timestamp",
        at=NOW - timedelta(days=1),
    )
    report2 = service.create_report(d["site_a"], d["user_a"], from_day=date(2026, 11, 1),
                                    to_day=date(2026, 11, 30), as_of=NOW - timedelta(days=1))
    export2 = service.export_report(d["site_a"], d["report"].id, d["user_a"], at=NOW - timedelta(days=1))
    assert [row.id for row in repository.list_incidents(d["site_a"])] == [d["incident"].id, incident2.id]
    assert [row.id for row in repository.list_incident_actions(d["site_a"], d["incident"].id)] == [
        d["action"].id, action2.id,
    ]
    assert [row[0] for row in repository.list_receipts(d["site_a"], d["alert"].id)] == sorted(
        d["rule"].recipients, key=str,
    )
    assert [row.id for row in repository.list_reports(d["site_a"])] == [d["report"].id, report2.id]
    assert [row.id for row in repository.list_report_exports(d["site_a"], d["report"].id)] == [
        d["export"].id, export2.id,
    ]


def test_unique_and_foreign_key_errors_are_business_errors_and_savepoints_continue(operations_repository_contract):
    _backend, repository = operations_repository_contract
    d = seeded_records(repository)
    duplicate = AlertRule(uuid4(), d["site_a"], d["rule"].code, "connection", "high", 60,
                          frozenset({d["user_a"]}))
    with repository.transaction():
        with pytest.raises(ValueError) as unique_error:
            repository.put_rule(duplicate)
        assert "operations.rules" not in str(unique_error.value)
        accepted = AlertRule(uuid4(), d["site_a"], f"R-{uuid4().hex}", "connection", "high", 60,
                             frozenset({d["user_a"]}))
        repository.put_rule(accepted)
        assert repository.get_rule(d["site_a"], accepted.id) == accepted

    with pytest.raises(ValueError) as foreign_error:
        repository.add_incident_action(IncidentAction(
            uuid4(), d["site_a"], uuid4(), d["user_a"], NOW, "note", "missing incident",
        ))
    assert "ops.actions" not in str(foreign_error.value)


def test_transaction_rolls_back_earlier_writes_after_a_later_foreign_key_failure(operations_repository_contract):
    _backend, repository = operations_repository_contract
    d = seeded_records(repository)
    alert = replace(d["alert"], id=uuid4(), fingerprint="rollback-alert", count=1, state="open",
                    owner_id=None, first_at=NOW, last_at=NOW)
    with pytest.raises(ValueError):
        with repository.transaction():
            repository.put_alert(alert)
            repository.put_signal(Signal(uuid4(), d["site_a"], alert.id, f"rollback-{uuid4().hex}", NOW,
                                         uuid4(), "invalid source"))
    assert repository.get_alert(d["site_a"], alert.id) is None


def test_concurrent_same_signal_key_returns_one_alert_and_one_signal(operations_repository_contract):
    backend, repository = operations_repository_contract
    if not backend.is_postgres:
        pytest.skip("PostgreSQL concurrency contract")
    d = seeded_records(repository)
    service = OperationsService(repository)
    barrier = Barrier(2)

    def publish():
        barrier.wait()
        return service.publish_signal(
            d["site_a"], d["rule"].id, event_key="same-event-key", fingerprint="same-fingerprint",
            summary="same event", at=NOW, source_id=d["source"].id,
        )

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as workers:
        first, second = list(workers.map(lambda _index: publish(), range(2)))
    assert first.id == second.id
    assert len([row for row in repository.list_signals(d["site_a"]) if row.event_key == "same-event-key"]) == 1
    assert len([row for row in repository.list_alerts(d["site_a"]) if row.fingerprint == "same-fingerprint"]) == 1


def test_concurrent_acknowledgements_lock_the_alert_row(operations_repository_contract):
    backend, repository = operations_repository_contract
    if not backend.is_postgres:
        pytest.skip("PostgreSQL concurrency contract")
    d = seeded_records(repository)
    service = OperationsService(repository)
    barrier = Barrier(2)
    original = repository.get_alert_for_update

    def synchronized_get(site_id, alert_id):
        barrier.wait()
        result = original(site_id, alert_id)
        sleep(0.05)
        return result

    repository.get_alert_for_update = synchronized_get

    def acknowledge(user_id):
        try:
            return service.acknowledge_alert(d["site_a"], d["alert"].id, user_id, now=NOW)
        except OperationsConflictError:
            return None

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as workers:
        outcomes = list(workers.map(acknowledge, (d["user_a"], d["user_b"])))
    assert sum(result is not None for result in outcomes) == 1
    assert repository.get_alert(d["site_a"], d["alert"].id).state == "acknowledged"


def test_concurrent_incident_resolutions_lock_status_changes(operations_repository_contract):
    backend, repository = operations_repository_contract
    if not backend.is_postgres:
        pytest.skip("PostgreSQL concurrency contract")
    d = seeded_records(repository)
    service = OperationsService(repository, incident_assignees=EligibleAssignee())
    incident = service.create_incident(
        d["site_a"], code=f"RACE-{uuid4().hex}", kind="device", assignee_id=d["user_a"],
        due_at=NOW + timedelta(hours=1), created_at=NOW,
    )
    barrier = Barrier(2)
    original = repository.get_incident_for_update

    def synchronized_get(site_id, incident_id):
        barrier.wait()
        result = original(site_id, incident_id)
        sleep(0.05)
        return result

    repository.get_incident_for_update = synchronized_get

    def resolve():
        try:
            return service.record_incident_action(
                d["site_a"], incident.id, actor_id=d["user_a"], action="resolved", note="done", at=NOW,
            )
        except OperationsConflictError:
            return None

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as workers:
        outcomes = list(workers.map(lambda _index: resolve(), range(2)))
    assert sum(result is not None for result in outcomes) == 1
    assert len(repository.list_incident_actions(d["site_a"], incident.id)) == 1
    assert repository.get_incident(d["site_a"], incident.id).state == "resolved"


def test_two_exports_for_one_report_commit_independently(operations_repository_contract):
    backend, repository = operations_repository_contract
    if not backend.is_postgres:
        pytest.skip("PostgreSQL concurrency contract")
    d = seeded_records(repository)
    service = OperationsService(repository, report_data=ReportProvider())
    barrier = Barrier(2)

    def export():
        barrier.wait()
        return service.export_report(d["site_a"], d["report"].id, d["user_a"], at=NOW)

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as workers:
        first, second = list(workers.map(lambda _index: export(), range(2)))
    assert first.id != second.id
    assert len(repository.list_report_exports(d["site_a"], d["report"].id)) == 3

import base64
from datetime import datetime, timedelta, timezone
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.modules.admin.domain import Grant, Role
from app.modules.field.domain import Checkpoint, FieldAccessContext, FieldAssignment, OfflineOperation, StoredFile
from app.modules.field.repository import InMemoryFieldRepository
from app.modules.field.router import sync_offline_operations
from app.modules.field.schemas import OfflineOperationCreate, OfflineSyncCreate
from app.modules.field.service import FieldService


NOW = datetime(2026, 12, 31, 9, tzinfo=timezone.utc)
JPEG = b"\xff\xd8\xffoffline-photo\xff\xd9"

pytestmark = pytest.mark.usefixtures("field_repo_backend")


class FakeWorkProvider:
    def __init__(self, assignments):
        self.assignments = {(row.site_id, row.id): row for row in assignments}
        self.responses = []

    def list_assignments(self, site_id):
        return [row for (owner_site, _), row in self.assignments.items() if owner_site == site_id]

    def get_assignment(self, site_id, assignment_id):
        return self.assignments.get((site_id, assignment_id))

    def respond_assignment(self, site_id, assignment_id, *, actor_id, decision, reason, expected_ver, at):
        row = self.assignments.get((site_id, assignment_id))
        if row is None or row.ver != expected_ver or row.state != "assigned":
            raise ValueError("provider rejected stale assignment version")
        updated = FieldAssignment(
            **{**row.__dict__, "state": decision, "response_note": reason, "ver": row.ver + 1}
        )
        self.assignments[(site_id, assignment_id)] = updated
        self.responses.append((assignment_id, actor_id, decision, at))
        return updated


class FakeFileStore:
    def __init__(self):
        self.saved = []

    def put_file(self, site_id, org_id, *, purpose, content, mime, digest, size_bytes, idempotency_key):
        self.saved.append((content, idempotency_key))
        return StoredFile(uuid4(), mime, size_bytes, digest)


def setup_offline():
    site_id, zone_id = uuid4(), uuid4()
    user_id, device_id = uuid4(), uuid4()
    assignment = FieldAssignment(
        id=uuid4(), site_id=site_id, order_id=uuid4(), zone_id=zone_id, ver=3,
        owner_employee_id=uuid4(), owner_user_id=user_id, state="assigned",
    )
    assignments = [
        assignment,
        FieldAssignment(
            id=uuid4(), site_id=site_id, order_id=uuid4(), zone_id=zone_id, ver=2,
            owner_employee_id=uuid4(), owner_user_id=uuid4(), team_user_ids=frozenset({user_id}), state="assigned",
        ),
        FieldAssignment(
            id=uuid4(), site_id=site_id, order_id=uuid4(), zone_id=zone_id, ver=7,
            owner_employee_id=uuid4(), owner_user_id=uuid4(), state="assigned",
        ),
    ]
    repo, work = InMemoryFieldRepository(), FakeWorkProvider(assignments)
    context = FieldAccessContext(
        user_id, site_id,
        [Grant(
            user_id, site_id, Role.VS, NOW - timedelta(hours=1), NOW + timedelta(hours=1), "active", 1,
            scopes=frozenset({("zone", zone_id)}),
        )],
        NOW, frozenset({site_id}), device_id=device_id,
        org_id=uuid4(),
    )
    return repo, work, FieldService(repo, work=work), context, assignment, device_id


def operation(assignment_id, *, kind="checkin", payload=None, base_ver=3, happened_at=NOW, op_id=None):
    return OfflineOperation(
        op_id=op_id or uuid4(), assignment_id=assignment_id, base_ver=base_ver,
        kind=kind, payload=payload or {"checkpoint_code": "QR-1"}, happened_at=happened_at,
    )


def test_offline_package_contains_only_current_users_personal_or_team_assignments():
    _, _, service, context, assignment, _ = setup_offline()

    package = service.offline_package(context)

    assert package.site_id == context.site_id
    assert package.user_id == context.user_id
    assert package.client_id == context.device_id
    assert package.generated_at == NOW
    assert {row.id for row in package.assignments} == {
        assignment.id, service.work.list_assignments(context.site_id)[1].id,
    }


def test_offline_receive_is_idempotent_when_same_client_operation_is_replayed():
    _, work, service, context, assignment, device_id = setup_offline()
    service.offline_package(context)
    request = operation(assignment.id, kind="accept")

    first = service.sync_operation(context, client_id=device_id, operation=request)
    retry = service.sync_operation(context, client_id=device_id, operation=request)

    assert first.state == "accepted"
    assert retry.state == "accepted"
    assert retry.replayed is True
    assert retry.result == first.result
    assert retry.code == first.code
    assert len(work.responses) == 1
    assert work.get_assignment(context.site_id, assignment.id).ver == 4


def test_offline_sync_returns_conflict_for_version_change_without_overwriting():
    _, work, service, context, assignment, device_id = setup_offline()
    service.offline_package(context)
    request = operation(assignment.id, kind="accept", base_ver=2)

    result = service.sync_operation(context, client_id=device_id, operation=request)

    assert result.state == "conflict"
    assert result.current_ver == 3
    assert len(work.responses) == 0
    assert work.get_assignment(context.site_id, assignment.id).state == "assigned"


def test_offline_replay_rechecks_current_grant_before_returning_old_receipt():
    repo, work, service, context, assignment, device_id = setup_offline()
    service.offline_package(context)
    request = operation(assignment.id, kind="accept")
    first = service.sync_operation(context, client_id=device_id, operation=request)
    other_grant = Grant(
        context.user_id, context.site_id, Role.GS,
        NOW - timedelta(hours=1), NOW + timedelta(hours=1), "active", 2,
        scopes=frozenset({("zone", assignment.zone_id)}),
    )
    revoked_context = replace(context, grants=[replace(context.grants[0], state="revoked"), other_grant])

    result = service.sync_operation(revoked_context, client_id=device_id, operation=request)

    receipt = repo.find_sync_receipt((context.site_id, context.user_id, device_id, request.op_id))
    assert receipt is not None
    assert first.state == "accepted"
    assert result.state == "rejected"
    assert result.code == "access_revoked"
    assert result.result is None
    assert result.replayed is False
    assert receipt.state == "accepted"
    assert work.responses == [(assignment.id, context.user_id, "accepted", NOW)]


def test_reassigned_assignment_is_rejected_without_blocking_another_batch_assignment():
    repo, work, service, context, assignment_a, device_id = setup_offline()
    assignment_b = service.work.list_assignments(context.site_id)[1]
    service.offline_package(context)
    reassigned_a = FieldAssignment(**{
        **assignment_a.__dict__, "owner_user_id": uuid4(), "ver": assignment_a.ver + 1,
    })
    work.assignments[(context.site_id, assignment_a.id)] = reassigned_a
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
        field_access_context_provider=lambda _request: context,
    )))
    body = OfflineSyncCreate(client_id=device_id, operations=[
        OfflineOperationCreate(
            op_id=uuid4(), assignment_id=assignment_a.id, base_ver=assignment_a.ver,
            kind="accept", happened_at=NOW,
        ),
        OfflineOperationCreate(
            op_id=uuid4(), assignment_id=assignment_b.id, base_ver=assignment_b.ver,
            kind="accept", happened_at=NOW,
        ),
    ])

    response = sync_offline_operations(body, request, service)

    assert [result.state for result in response.results] == ["rejected", "accepted"]
    assert response.results[0].code == "assignment_reassigned"
    assert response.results[1].code is None
    assert work.get_assignment(context.site_id, assignment_b.id).state == "accepted"


def test_offline_sync_rejects_older_measured_time_and_retains_first_result():
    repo, work, service, context, assignment, device_id = setup_offline()
    accepted_assignment = FieldAssignment(**{**assignment.__dict__, "state": "accepted"})
    work.assignments[(context.site_id, assignment.id)] = accepted_assignment
    checkpoint = Checkpoint(
        uuid4(), context.site_id, assignment.zone_id, "QR-1", NOW - timedelta(days=1),
        NOW + timedelta(days=1), "active",
    )
    repo.put_checkpoint(checkpoint)
    service.offline_package(context)
    later = operation(assignment.id, happened_at=NOW)
    earlier = operation(assignment.id, happened_at=NOW - timedelta(minutes=1))

    first = service.sync_operation(context, client_id=device_id, operation=later)
    second = service.sync_operation(context, client_id=device_id, operation=earlier)

    assert first.state == "accepted"
    assert second.state == "rejected"
    assert "predates" in second.reason
    assert len(repo.list_checkins(context.site_id, assignment.id)) == 1


def test_offline_checkin_rejects_time_before_download_and_far_future_but_accepts_valid_time():
    repo, work, service, context, assignment, device_id = setup_offline()
    accepted = FieldAssignment(**{**assignment.__dict__, "state": "accepted"})
    work.assignments[(context.site_id, assignment.id)] = accepted
    repo.put_checkpoint(Checkpoint(
        uuid4(), context.site_id, assignment.zone_id, "QR-TIME", NOW - timedelta(minutes=1),
        NOW + timedelta(minutes=1), "active",
    ))
    service.offline_package(context)
    stale = service.sync_operation(context, client_id=device_id, operation=operation(
        assignment.id, happened_at=NOW - timedelta(seconds=1), payload={"checkpoint_code": "QR-TIME"},
    ))
    future = service.sync_operation(context, client_id=device_id, operation=operation(
        assignment.id, happened_at=NOW + timedelta(minutes=6), payload={"checkpoint_code": "QR-TIME"},
    ))
    valid = service.sync_operation(context, client_id=device_id, operation=operation(
        assignment.id, happened_at=NOW, payload={"checkpoint_code": "QR-TIME"},
    ))

    assert stale.state == "rejected"
    assert "download" in (stale.reason or "")
    assert future.state == "rejected"
    assert "future" in (future.reason or "")
    assert valid.state == "accepted"
    assert repo.list_checkins(context.site_id, assignment.id)[0].at == NOW
    assert repo.list_checkins(context.site_id, assignment.id)[0].received_at == NOW


def test_refreshing_offline_package_does_not_move_first_download_time_forward():
    repo, work, service, context, assignment, device_id = setup_offline()
    work.assignments[(context.site_id, assignment.id)] = FieldAssignment(**{**assignment.__dict__, "state": "accepted"})
    repo.put_checkpoint(Checkpoint(
        uuid4(), context.site_id, assignment.zone_id, "QR-REFRESH", NOW,
        NOW + timedelta(hours=12), "active",
    ))
    service.offline_package(context)
    refreshed_context = replace(
        context,
        now=NOW + timedelta(hours=10),
        grants=[replace(context.grants[0], valid_to=NOW + timedelta(hours=20))],
    )

    service.offline_package(refreshed_context)
    result = service.sync_operation(refreshed_context, client_id=device_id, operation=operation(
        assignment.id, happened_at=NOW + timedelta(hours=4), payload={"checkpoint_code": "QR-REFRESH"},
    ))

    assert result.state == "accepted", result.reason
    assert repo.get_downloaded_assignment_at(context.site_id, context.user_id, device_id, assignment.id) == NOW
    assert repo.get_last_downloaded_assignment_at(
        context.site_id, context.user_id, device_id, assignment.id,
    ) == NOW + timedelta(hours=10)
    assert repo.list_checkins(context.site_id, assignment.id)[0].at == NOW + timedelta(hours=4)


def test_refresh_between_download_and_operation_does_not_expire_older_operation():
    repo, work, service, context, assignment, device_id = setup_offline()
    work.assignments[(context.site_id, assignment.id)] = FieldAssignment(**{**assignment.__dict__, "state": "accepted"})
    repo.put_checkpoint(Checkpoint(
        uuid4(), context.site_id, assignment.zone_id, "QR-BETWEEN-DOWNLOADS", NOW - timedelta(days=1),
        NOW + timedelta(days=2), "active",
    ))
    service.offline_package(context)
    refresh_context = replace(
        context, now=NOW + timedelta(hours=5),
        grants=[replace(context.grants[0], valid_to=NOW + timedelta(hours=10))],
    )
    service.offline_package(refresh_context)
    sync_context = replace(
        context, now=NOW + timedelta(hours=6),
        grants=[replace(context.grants[0], valid_to=NOW + timedelta(hours=10))],
    )

    result = service.sync_operation(sync_context, client_id=device_id, operation=operation(
        assignment.id, happened_at=NOW + timedelta(hours=2), payload={"checkpoint_code": "QR-BETWEEN-DOWNLOADS"},
    ))

    assert result.state == "accepted", result.reason
    assert repo.get_downloaded_assignment_at(context.site_id, context.user_id, device_id, assignment.id) == NOW
    assert repo.get_last_downloaded_assignment_at(
        context.site_id, context.user_id, device_id, assignment.id,
    ) == NOW + timedelta(hours=5)


def test_refresh_after_three_days_allows_operation_since_latest_download():
    repo, work, service, context, assignment, device_id = setup_offline()
    work.assignments[(context.site_id, assignment.id)] = FieldAssignment(**{**assignment.__dict__, "state": "accepted"})
    repo.put_checkpoint(Checkpoint(
        uuid4(), context.site_id, assignment.zone_id, "QR-RECENT-DOWNLOAD", NOW - timedelta(days=1),
        NOW + timedelta(days=4), "active",
    ))
    service.offline_package(context)
    refresh_context = replace(
        context, now=NOW + timedelta(hours=72),
        grants=[replace(context.grants[0], valid_to=NOW + timedelta(hours=80))],
    )
    service.offline_package(refresh_context)
    sync_context = replace(
        context, now=NOW + timedelta(hours=74),
        grants=[replace(context.grants[0], valid_to=NOW + timedelta(hours=80))],
    )

    result = service.sync_operation(sync_context, client_id=device_id, operation=operation(
        assignment.id, happened_at=NOW + timedelta(hours=73), payload={"checkpoint_code": "QR-RECENT-DOWNLOAD"},
    ))

    assert result.state == "accepted", result.reason


def test_operation_after_age_limit_without_refresh_is_expired():
    _, _, service, context, assignment, device_id = setup_offline()
    service.offline_package(context)
    sync_context = replace(
        context, now=NOW + timedelta(hours=25),
        grants=[replace(context.grants[0], valid_to=NOW + timedelta(hours=30))],
    )

    result = service.sync_operation(sync_context, client_id=device_id, operation=operation(
        assignment.id, happened_at=NOW + timedelta(hours=25),
    ))

    assert result.state == "rejected"
    assert result.reason == "offline package has expired"


def test_operation_before_first_download_is_rejected_as_predating_package():
    _, _, service, context, assignment, device_id = setup_offline()
    service.offline_package(context)

    result = service.sync_operation(context, client_id=device_id, operation=operation(
        assignment.id, happened_at=NOW - timedelta(minutes=1),
    ))

    assert result.state == "rejected"
    assert result.reason == "operation time predates the downloaded package"


def test_offline_operation_within_age_limit_is_accepted_when_sync_happens_later():
    repo, work, service, context, assignment, device_id = setup_offline()
    work.assignments[(context.site_id, assignment.id)] = FieldAssignment(**{**assignment.__dict__, "state": "accepted"})
    repo.put_checkpoint(Checkpoint(
        uuid4(), context.site_id, assignment.zone_id, "QR-LATE-SYNC", NOW,
        NOW + timedelta(days=2), "active",
    ))
    service.offline_package(context)
    operation_time = NOW + timedelta(hours=2)
    sync_context = replace(
        context,
        now=NOW + timedelta(hours=25),
        grants=[replace(context.grants[0], valid_to=NOW + timedelta(hours=30))],
    )

    result = service.sync_operation(sync_context, client_id=device_id, operation=operation(
        assignment.id, happened_at=operation_time, payload={"checkpoint_code": "QR-LATE-SYNC"},
    ))

    assert result.state == "accepted", result.reason
    assert repo.list_checkins(context.site_id, assignment.id)[0].received_at == sync_context.now


def test_offline_checkin_does_not_use_far_future_time_to_make_qr_valid():
    repo, work, service, context, assignment, device_id = setup_offline()
    accepted = FieldAssignment(**{**assignment.__dict__, "state": "accepted"})
    work.assignments[(context.site_id, assignment.id)] = accepted
    repo.put_checkpoint(Checkpoint(
        uuid4(), context.site_id, assignment.zone_id, "QR-FUTURE", NOW + timedelta(days=1),
        NOW + timedelta(days=2), "active",
    ))
    service.offline_package(context)

    result = service.sync_operation(context, client_id=device_id, operation=operation(
        assignment.id, happened_at=NOW + timedelta(days=1, minutes=1),
        payload={"checkpoint_code": "QR-FUTURE"},
    ))

    assert result.state == "rejected"
    assert result.reason and "future" in result.reason
    assert repo.list_checkins(context.site_id, assignment.id) == []


def test_offline_package_expired_after_configured_maximum_age_is_rejected():
    _, _, service, context, assignment, device_id = setup_offline()
    old_context = replace(
        context,
        now=NOW - timedelta(days=2),
        grants=[replace(context.grants[0], valid_from=NOW - timedelta(days=3))],
    )
    service.offline_package(old_context)

    result = service.sync_operation(context, client_id=device_id, operation=operation(
        assignment.id, happened_at=NOW,
    ))

    assert result.state == "rejected"
    assert result.reason == "offline package has expired"


def test_same_operation_id_is_independent_for_two_users_in_one_site():
    _, work, service, context_a, assignment, device_a = setup_offline()
    user_b, shared_op_id = uuid4(), uuid4()
    assignment = FieldAssignment(**{**assignment.__dict__, "team_user_ids": frozenset({user_b})})
    work.assignments[(context_a.site_id, assignment.id)] = assignment
    context_b = replace(
        context_a,
        user_id=user_b,
        device_id=device_a,
        grants=[replace(context_a.grants[0], user_id=user_b)],
    )
    service.offline_package(context_a)
    service.offline_package(context_b)
    shared_request = operation(assignment.id, kind="accept", op_id=shared_op_id)
    first = service.sync_operation(context_a, client_id=device_a, operation=shared_request)
    second = service.sync_operation(context_b, client_id=device_a, operation=operation(
        assignment.id, kind="accept", op_id=shared_op_id,
    ))
    replay_a = service.sync_operation(context_a, client_id=device_a, operation=operation(
        assignment.id, kind="accept", op_id=shared_op_id,
    ))
    replay_b = service.sync_operation(context_b, client_id=device_a, operation=operation(
        assignment.id, kind="accept", op_id=shared_op_id,
    ))

    assert first.state == "accepted" and replay_a.replayed is True
    assert second.state == "conflict" and second.replayed is False
    assert replay_b.state == "conflict" and replay_b.replayed is True
    assert service.repository.find_sync_receipt((context_a.site_id, context_a.user_id, device_a, shared_op_id)) is not None
    assert service.repository.find_sync_receipt((context_a.site_id, user_b, device_a, shared_op_id)) is not None


def test_checkin_timestamp_does_not_reject_earlier_evidence_from_same_package():
    repo, work, service, context, assignment, device_id = setup_offline()
    accepted = FieldAssignment(**{**assignment.__dict__, "state": "accepted"})
    work.assignments[(context.site_id, assignment.id)] = accepted
    repo.put_checkpoint(Checkpoint(
        uuid4(), context.site_id, assignment.zone_id, "QR-ORDER", NOW - timedelta(minutes=1),
        NOW + timedelta(minutes=5), "active",
    ))
    store = FakeFileStore()
    service = FieldService(repo, work=work, file_store=store)
    service.offline_package(context)
    later_checkin = operation(
        assignment.id, happened_at=NOW + timedelta(minutes=1), payload={"checkpoint_code": "QR-ORDER"},
    )
    earlier_evidence = operation(
        assignment.id, kind="evidence", happened_at=NOW,
        payload={
            "content_base64": base64.b64encode(JPEG).decode("ascii"),
            "content_type": "image/jpeg", "evidence_kind": "after",
        },
    )

    checkin_result = service.sync_operation(context, client_id=device_id, operation=later_checkin)
    evidence_result = service.sync_operation(context, client_id=device_id, operation=earlier_evidence)

    assert checkin_result.state == "accepted"
    assert evidence_result.state == "accepted"


def test_teammates_have_independent_operation_time_ordering():
    repo, work, service, context, assignment, device_id = setup_offline()
    teammate_id = uuid4()
    context = replace(context, user_id=assignment.owner_user_id)
    team_assignment = FieldAssignment(**{**assignment.__dict__, "team_user_ids": frozenset({teammate_id}), "state": "accepted"})
    work.assignments[(context.site_id, assignment.id)] = team_assignment
    teammate_context = replace(
        context, user_id=teammate_id,
        grants=[replace(context.grants[0], user_id=teammate_id)],
        now=NOW,
    )
    repo.put_checkpoint(Checkpoint(
        uuid4(), context.site_id, assignment.zone_id, "QR-ACTOR-1", NOW - timedelta(minutes=1),
        NOW + timedelta(minutes=6), "active",
    ))
    repo.put_checkpoint(Checkpoint(
        uuid4(), context.site_id, assignment.zone_id, "QR-ACTOR-2", NOW - timedelta(minutes=1),
        NOW + timedelta(minutes=6), "active",
    ))
    service.offline_package(context)
    service.offline_package(teammate_context)

    teammate_result = service.sync_operation(teammate_context, client_id=device_id, operation=operation(
        assignment.id, happened_at=NOW + timedelta(minutes=5), payload={"checkpoint_code": "QR-ACTOR-1"},
    ))
    owner_result = service.sync_operation(context, client_id=device_id, operation=operation(
        assignment.id, happened_at=NOW, payload={"checkpoint_code": "QR-ACTOR-2"},
    ))

    assert teammate_result.state == "accepted"
    assert owner_result.state == "accepted", owner_result.reason


def test_device_cannot_sync_an_assignment_that_was_not_in_its_downloaded_scope():
    _, work, service, context, assignment, device_id = setup_offline()
    service.offline_package(context)
    other = work.list_assignments(context.site_id)[2]

    result = service.sync_operation(context, client_id=device_id, operation=operation(other.id, kind="accept", base_ver=7))

    assert result.state == "rejected"
    assert work.get_assignment(context.site_id, other.id).state == "assigned"


def test_server_reloads_access_context_for_each_operation_in_a_batch():
    _, work, service, context, assignment, device_id = setup_offline()
    service.offline_package(context)
    team_assignment = work.list_assignments(context.site_id)[1]
    revoked = replace(context, grants=[replace(context.grants[0], state="revoked")])
    contexts = iter([context, revoked])
    request = SimpleNamespace(app=SimpleNamespace(
        state=SimpleNamespace(field_access_context_provider=lambda _request: next(contexts)),
    ))
    body = OfflineSyncCreate(
        client_id=device_id,
        operations=[
            OfflineOperationCreate(
                op_id=uuid4(), assignment_id=assignment.id, base_ver=3, kind="accept", payload={}, happened_at=NOW,
            ),
            OfflineOperationCreate(
                op_id=uuid4(), assignment_id=team_assignment.id, base_ver=2, kind="accept", payload={}, happened_at=NOW,
            ),
        ],
    )

    response = sync_offline_operations(body, request, service)

    assert [row.state for row in response.results] == ["accepted", "rejected"]
    assert work.get_assignment(context.site_id, team_assignment.id).state == "assigned"


def test_sync_package_rejects_more_than_eight_evidence_operations():
    with pytest.raises(ValueError, match="evidence"):
        OfflineSyncCreate(
            client_id=uuid4(),
            operations=[OfflineOperationCreate(
                op_id=uuid4(), assignment_id=uuid4(), base_ver=1, kind="evidence", payload={}, happened_at=NOW,
            ) for _ in range(9)],
        )


def test_offline_evidence_uses_operation_idempotency_key_and_does_not_duplicate_file_or_record():
    repo, work, _, context, assignment, device_id = setup_offline()
    work.assignments[(context.site_id, assignment.id)] = FieldAssignment(**{**assignment.__dict__, "state": "accepted"})
    store = FakeFileStore()
    service = FieldService(repo, work=work, file_store=store)
    service.offline_package(context)
    encoded = base64.b64encode(JPEG).decode("ascii")
    request = operation(
        assignment.id, kind="evidence",
        payload={"content_base64": encoded, "content_type": "image/jpeg", "evidence_kind": "after"},
    )

    first = service.sync_operation(context, client_id=device_id, operation=request)
    retry = service.sync_operation(context, client_id=device_id, operation=request)

    assert first.state == "accepted"
    assert retry.replayed is True
    assert store.saved == [(JPEG, request.op_id)]
    assert len(repo.list_evidence(context.site_id, assignment.id)) == 1

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app.modules.admin.domain import Grant, Role
from app.modules.field.domain import Checkpoint, FieldAccessContext, FieldAssignment
from app.modules.field.repository import InMemoryFieldRepository
from app.modules.field.service import FieldConflictError, FieldForbiddenError, FieldService


NOW = datetime(2026, 12, 31, 9, tzinfo=timezone.utc)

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
        row = self.get_assignment(site_id, assignment_id)
        if row.ver != expected_ver:
            raise FieldConflictError("assignment version changed")
        if row.state != "assigned":
            raise FieldConflictError("assignment is no longer waiting for response")
        updated = FieldAssignment(
            **{**row.__dict__, "ver": row.ver + 1, "state": decision, "response_note": reason}
        )
        self.assignments[(site_id, assignment_id)] = updated
        self.responses.append((actor_id, decision, reason, at))
        return updated


def make_context(user_id, site_id, zone_id, *, device_id=None, role=Role.VS):
    grant = Grant(
        user_id=user_id,
        site_id=site_id,
        role=role,
        valid_from=NOW - timedelta(hours=1),
        valid_to=NOW + timedelta(hours=1),
        state="active",
        policy_ver=1,
        scopes=frozenset({("zone", zone_id)}),
    )
    return FieldAccessContext(
        user_id=user_id,
        site_id=site_id,
        grants=[grant],
        now=NOW,
        session_site_ids=frozenset({site_id}),
        device_id=device_id,
    )


@pytest.fixture
def field_fixture():
    site_id, other_site = uuid4(), uuid4()
    zone_id, other_zone = uuid4(), uuid4()
    actor, team_member, outsider = uuid4(), uuid4(), uuid4()
    employee_id = uuid4()
    assignment = FieldAssignment(
        id=uuid4(), site_id=site_id, order_id=uuid4(), zone_id=zone_id, ver=4,
        owner_employee_id=employee_id, owner_user_id=actor, team_user_ids=frozenset({team_member}),
        state="assigned", due_at=NOW + timedelta(hours=2),
    )
    other_assignment = FieldAssignment(
        id=uuid4(), site_id=site_id, order_id=uuid4(), zone_id=other_zone, ver=2,
        owner_employee_id=uuid4(), owner_user_id=uuid4(), team_user_ids=frozenset(), state="assigned",
    )
    repo = InMemoryFieldRepository()
    work = FakeWorkProvider([assignment, other_assignment])
    service = FieldService(repo, work=work)
    return {
        "site": site_id, "other_site": other_site, "zone": zone_id, "other_zone": other_zone,
        "actor": actor, "team_member": team_member, "outsider": outsider, "employee": employee_id,
        "assignment": assignment, "other_assignment": other_assignment, "repo": repo,
        "work": work, "service": service,
    }


def test_mobile_worker_lists_only_personal_and_team_assignments(field_fixture):
    f = field_fixture
    own_context = make_context(f["actor"], f["site"], f["zone"])
    team_context = make_context(f["team_member"], f["site"], f["zone"])
    outsider_context = make_context(f["outsider"], f["site"], f["other_zone"])

    assert [row.id for row in f["service"].list_assignments(own_context)] == [f["assignment"].id]
    assert [row.id for row in f["service"].list_assignments(team_context)] == [f["assignment"].id]
    assert f["service"].list_assignments(outsider_context) == []


def test_accepts_only_current_owner_or_team_member_and_checks_assignment_version(field_fixture):
    f = field_fixture
    context = make_context(f["actor"], f["site"], f["zone"])
    accepted = f["service"].respond_to_assignment(
        context, f["assignment"].id, decision="accepted", expected_ver=4,
    )

    assert accepted.state == "accepted"
    assert accepted.ver == 5
    assert f["work"].responses[0][0] == f["actor"]

    with pytest.raises(FieldForbiddenError):
        f["service"].respond_to_assignment(
            make_context(f["outsider"], f["site"], f["other_zone"]),
            f["other_assignment"].id, decision="accepted", expected_ver=2,
        )


def test_rejection_requires_reason_and_does_not_cancel_assignment(field_fixture):
    f = field_fixture
    context = make_context(f["actor"], f["site"], f["zone"])
    with pytest.raises(ValueError):
        f["service"].respond_to_assignment(context, f["assignment"].id, decision="rejected", expected_ver=4)

    rejected = f["service"].respond_to_assignment(
        context, f["assignment"].id, decision="rejected", reason="thiếu dụng cụ", expected_ver=4,
    )
    assert rejected.state == "rejected"
    assert rejected.response_note == "thiếu dụng cụ"
    assert rejected.id == f["assignment"].id


def test_checkin_requires_accepted_assignment_matching_qr_site_and_zone(field_fixture):
    f = field_fixture
    device_id = uuid4()
    context = make_context(f["actor"], f["site"], f["zone"], device_id=device_id)
    assigned = FieldAssignment(**{**f["assignment"].__dict__, "state": "accepted"})
    f["work"].assignments[(f["site"], assigned.id)] = assigned
    matching = Checkpoint(
        id=uuid4(), site_id=f["site"], zone_id=f["zone"], code="QR-A", valid_from=NOW - timedelta(days=1),
        valid_to=NOW + timedelta(days=1), state="active",
    )
    wrong_zone = Checkpoint(
        id=uuid4(), site_id=f["site"], zone_id=f["other_zone"], code="QR-B", valid_from=NOW - timedelta(days=1),
        valid_to=NOW + timedelta(days=1), state="active",
    )
    f["repo"].put_checkpoint(matching)
    f["repo"].put_checkpoint(wrong_zone)

    with pytest.raises(FieldForbiddenError):
        f["service"].check_in(context, assigned.id, checkpoint_code="QR-B")
    checkin = f["service"].check_in(context, assigned.id, checkpoint_code="QR-A")

    assert checkin.assignment_id == assigned.id
    assert checkin.checkpoint_id == matching.id
    assert checkin.device_id == device_id
    assert checkin.at == NOW


def test_checkin_distinguishes_wrong_zone_qr_from_missing_zone_access(field_fixture):
    f = field_fixture
    context = make_context(f["actor"], f["site"], f["zone"], device_id=uuid4())
    assigned = FieldAssignment(**{**f["assignment"].__dict__, "state": "accepted"})
    f["work"].assignments[(f["site"], assigned.id)] = assigned
    f["repo"].put_checkpoint(Checkpoint(
        id=uuid4(), site_id=f["site"], zone_id=f["other_zone"], code="QR-WRONG",
        valid_from=NOW - timedelta(days=1), valid_to=NOW + timedelta(days=1), state="active",
    ))

    with pytest.raises(FieldForbiddenError) as wrong_zone:
        f["service"].check_in(context, assigned.id, checkpoint_code="QR-WRONG")
    revoked_context = make_context(f["actor"], f["site"], f["other_zone"], device_id=context.device_id)
    with pytest.raises(FieldForbiddenError) as revoked:
        f["service"].check_in(revoked_context, assigned.id, checkpoint_code="QR-WRONG")

    assert wrong_zone.value.code == "qr_wrong_zone"
    assert revoked.value.code == "forbidden"


def test_checkin_fails_closed_without_verified_device_in_access_context(field_fixture):
    f = field_fixture
    assigned = FieldAssignment(**{**f["assignment"].__dict__, "state": "accepted"})
    f["work"].assignments[(f["site"], assigned.id)] = assigned
    checkpoint = Checkpoint(
        id=uuid4(), site_id=f["site"], zone_id=f["zone"], code="QR-A", valid_from=NOW - timedelta(days=1),
        valid_to=NOW + timedelta(days=1), state="active",
    )
    f["repo"].put_checkpoint(checkpoint)

    with pytest.raises(Exception, match="device"):
        f["service"].check_in(make_context(f["actor"], f["site"], f["zone"]), assigned.id, checkpoint_code="QR-A")


def test_direct_checkin_always_uses_server_time_and_records_server_receipt(field_fixture):
    f = field_fixture
    context = make_context(f["actor"], f["site"], f["zone"], device_id=uuid4())
    assigned = FieldAssignment(**{**f["assignment"].__dict__, "state": "accepted"})
    f["work"].assignments[(f["site"], assigned.id)] = assigned
    f["repo"].put_checkpoint(Checkpoint(
        id=uuid4(), site_id=f["site"], zone_id=f["zone"], code="QR-SERVER-TIME",
        valid_from=NOW - timedelta(minutes=1), valid_to=NOW + timedelta(minutes=1), state="active",
    ))

    checkin = f["service"].check_in(context, assigned.id, checkpoint_code="QR-SERVER-TIME")

    assert checkin.at == NOW
    assert checkin.received_at == NOW


def test_checkin_is_idempotent_for_assignment_and_checkpoint(field_fixture):
    f = field_fixture
    context = make_context(f["actor"], f["site"], f["zone"], device_id=uuid4())
    assigned = FieldAssignment(**{**f["assignment"].__dict__, "state": "accepted"})
    f["work"].assignments[(f["site"], assigned.id)] = assigned
    checkpoint = Checkpoint(
        id=uuid4(), site_id=f["site"], zone_id=f["zone"], code="QR-IDEMPOTENT",
        valid_from=NOW - timedelta(minutes=1), valid_to=NOW + timedelta(minutes=1), state="active",
    )
    f["repo"].put_checkpoint(checkpoint)

    first = f["service"].check_in(context, assigned.id, checkpoint_code=checkpoint.code)
    retry = f["service"].check_in(context, assigned.id, checkpoint_code=checkpoint.code)

    assert retry.id == first.id
    assert retry.received_at == first.received_at
    assert len(f["repo"].list_checkins(f["site"], assigned.id)) == 1


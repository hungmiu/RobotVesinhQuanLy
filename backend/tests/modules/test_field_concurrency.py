from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from threading import Barrier, Event, Lock
from uuid import uuid4

from app.modules.admin.domain import Grant, Role
from app.modules.field.domain import (
    Checkpoint,
    FieldAccessContext,
    FieldAssignment,
    FieldEvidence,
    OfflineOperation,
    StoredFile,
)
from app.modules.field.service import FieldConflictError, FieldService


NOW = datetime(2026, 12, 31, 9, tzinfo=timezone.utc)
JPEG = b"\xff\xd8\xff\xe0field-concurrent\xff\xd9"


def make_context(site_id, zone_id, user_id, device_id):
    grant = Grant(
        user_id=user_id, site_id=site_id, role=Role.VS,
        valid_from=NOW - timedelta(hours=1), valid_to=NOW + timedelta(days=2),
        state="active", policy_ver=1, scopes=frozenset({("zone", zone_id)}),
    )
    return FieldAccessContext(user_id, site_id, [grant], NOW, frozenset({site_id}),
                              org_id=uuid4(), device_id=device_id)


class ConcurrentWork:
    def __init__(self, assignment):
        self.assignment = assignment
        self.lock = Lock()
        self.responded = []

    def list_assignments(self, site_id):
        return [self.assignment] if site_id == self.assignment.site_id else []

    def get_assignment(self, site_id, assignment_id):
        if (site_id, assignment_id) != (self.assignment.site_id, self.assignment.id):
            return None
        return self.assignment

    def respond_assignment(self, site_id, assignment_id, *, actor_id, decision, reason, expected_ver, at):
        with self.lock:
            if self.assignment.ver != expected_ver or self.assignment.state != "assigned":
                raise FieldConflictError("assignment version changed")
            self.assignment = FieldAssignment(
                **{**self.assignment.__dict__, "ver": self.assignment.ver + 1,
                   "state": decision, "response_note": reason},
            )
            self.responded.append((actor_id, decision, at))
            return self.assignment


class IdempotentFileStore:
    def __init__(self):
        self.lock = Lock()
        self.files = {}
        self.calls = 0

    def put_file(self, site_id, org_id, *, purpose, content, mime, digest, size_bytes, idempotency_key):
        with self.lock:
            self.calls += 1
            return self.files.setdefault(
                (site_id, idempotency_key), StoredFile(uuid4(), mime, size_bytes, digest),
            )


def make_service(repo):
    site_id, zone_id, user_id, device_id = (uuid4() for _ in range(4))
    assignment = FieldAssignment(
        uuid4(), site_id, uuid4(), zone_id, 1, uuid4(), user_id, state="assigned",
    )
    work = ConcurrentWork(assignment)
    service = FieldService(repo, work=work, file_store=IdempotentFileStore())
    return service, work, assignment, make_context(site_id, zone_id, user_id, device_id)


def run_pair(fn):
    barrier = Barrier(2)

    def synchronized():
        barrier.wait(timeout=5)
        return fn()

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(synchronized)
        second = executor.submit(synchronized)
        return first.result(timeout=10), second.result(timeout=10)


def test_two_simultaneous_same_device_same_operation_return_the_stored_receipt(field_repo_backend):
    backend, repo = field_repo_backend
    service, work, assignment, context = make_service(repo)
    service.offline_package(context)
    operation = OfflineOperation(uuid4(), assignment.id, assignment.ver, "accept", {}, NOW)
    second_operation_reached_work = Event()
    arrival_lock = Lock()
    arrivals = 0
    respond = work.respond_assignment

    def coordinated_respond(*args, **kwargs):
        nonlocal arrivals
        with arrival_lock:
            arrivals += 1
            call_number = arrivals
        if call_number == 1:
            # With the receipt lock held, the competing request cannot reach the
            # work provider; without it, the second request releases this wait.
            second_operation_reached_work.wait(timeout=0.75)
        else:
            second_operation_reached_work.set()
        return respond(*args, **kwargs)

    work.respond_assignment = coordinated_respond
    if backend.is_postgres:
        repository = repo._repository
        original_lock = repository._lock

        def delayed_receipt_lock(conn, key):
            original_lock(conn, key)
            if key[0] == "field-sync":
                conn.execute("select pg_sleep(0.25)")

        # The SQL delay forces two sessions to overlap before reading the receipt;
        # the production advisory lock must keep the second read behind the first.
        repository._lock = delayed_receipt_lock

    first, second = run_pair(lambda: service.sync_operation(context, client_id=context.device_id, operation=operation))

    assert first.state == second.state == "accepted"
    assert first.result == second.result
    assert {first.replayed, second.replayed} == {False, True}
    assert len(work.responded) == 1


def test_two_simultaneous_checkins_at_one_checkpoint_return_the_original_row(field_repo_backend):
    _, repo = field_repo_backend
    service, _, assignment, context = make_service(repo)
    assignment = FieldAssignment(**{**assignment.__dict__, "state": "accepted"})
    service.work.assignment = assignment
    checkpoint = Checkpoint(uuid4(), context.site_id, assignment.zone_id, "QR-RACE",
                            NOW - timedelta(minutes=1), NOW + timedelta(minutes=10), "active")
    repo.put_checkpoint(checkpoint)

    first, second = run_pair(lambda: service.check_in(context, assignment.id, checkpoint_code=checkpoint.code))

    assert first.id == second.id
    assert len(repo.list_checkins(context.site_id, assignment.id)) == 1


def test_two_simultaneous_evidence_uploads_with_same_key_return_one_row(field_repo_backend):
    backend, repo = field_repo_backend
    service, _, assignment, context = make_service(repo)
    assignment = FieldAssignment(**{**assignment.__dict__, "state": "accepted"})
    service.work.assignment = assignment
    key = uuid4()
    if backend.is_postgres:
        # Keep fixture-owned foreign-key inserts outside the race. The overlap
        # under test is the idempotent evidence insert itself.
        backend.ensure_assignment(context.site_id, assignment.id, context.user_id)
        backend.ensure_zone(context.site_id, assignment.zone_id)
        stored = service.file_store.put_file(
            context.site_id, context.org_id, purpose="mobile_evidence", content=JPEG,
            mime="image/jpeg", digest=sha256(JPEG).hexdigest(), size_bytes=len(JPEG), idempotency_key=key,
        )
        backend.ensure_file(FieldEvidence(
            uuid4(), context.site_id, assignment.id, assignment.zone_id, stored.id, "after", NOW,
            context.user_id, stored.digest, stored.size_bytes, stored.mime, key,
        ))
        service.file_store.calls = 0

    first, second = run_pair(lambda: service.submit_evidence(
        context, assignment.id, content=JPEG, content_type="image/jpeg", kind="after",
        captured_at=NOW, idempotency_key=key,
    ))

    assert first.id == second.id
    assert len(repo.list_evidence(context.site_id, assignment.id)) == 1
    assert service.file_store.calls in {1, 2}


def test_two_devices_replaying_one_assignment_command_apply_it_once(field_repo_backend):
    _, repo = field_repo_backend
    service, work, assignment, context_a = make_service(repo)
    context_b = FieldAccessContext(
        context_a.user_id, context_a.site_id, context_a.grants, context_a.now,
        context_a.session_site_ids, org_id=context_a.org_id, device_id=uuid4(),
    )
    service.offline_package(context_a)
    service.offline_package(context_b)
    shared_op_id = uuid4()

    def replay(context):
        operation = OfflineOperation(shared_op_id, assignment.id, assignment.ver, "accept", {}, NOW)
        return service.sync_operation(context, client_id=context.device_id, operation=operation)

    barrier = Barrier(2)

    def synchronized(context):
        barrier.wait(timeout=5)
        return replay(context)

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(synchronized, context) for context in (context_a, context_b)]
        first, second = (future.result(timeout=10) for future in futures)

    assert {first.state, second.state} == {"accepted", "conflict"}
    assert len(work.responded) == 1

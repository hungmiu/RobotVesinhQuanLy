from datetime import datetime, timedelta, timezone
from hashlib import sha256
from inspect import getsource, iscoroutinefunction
from uuid import uuid4

import pytest

from app.modules.admin.domain import Grant, Role
from app.modules.field.domain import (
    FieldAccessContext, FieldAssignment, FieldInspection, InspectionOutcome, StoredFile,
)
from app.modules.field import router as field_router
from app.modules.field.repository import InMemoryFieldRepository
from app.modules.field.service import FieldDependencyUnavailable, FieldForbiddenError, FieldService


NOW = datetime(2026, 12, 31, 9, tzinfo=timezone.utc)
JPEG = b"\xff\xd8\xff\xe0field-photo\xff\xd9"

pytestmark = pytest.mark.usefixtures("field_repo_backend")


def make_context(user_id, site_id, zone_id, *, role=Role.VS):
    grant = Grant(
        user_id=user_id, site_id=site_id, role=role,
        valid_from=NOW - timedelta(hours=1), valid_to=NOW + timedelta(hours=1),
        state="active", policy_ver=1, scopes=frozenset({("zone", zone_id)}),
    )
    return FieldAccessContext(user_id, site_id, [grant], NOW, frozenset({site_id}), org_id=uuid4())


class FakeFileStore:
    def __init__(self):
        self.saved = []

    def put_file(self, site_id, org_id, *, purpose, content, mime, digest, size_bytes, idempotency_key):
        self.saved.append((site_id, org_id, purpose, content, mime, digest, size_bytes, idempotency_key))
        return StoredFile(uuid4(), mime, size_bytes, digest)


class FakeWorkProvider:
    def __init__(self, assignments):
        self.assignments = {(row.site_id, row.id): row for row in assignments}
        self.inspections = {}
        self.inspection_ready = True

    def list_assignments(self, site_id):
        return [row for (owner_site, _), row in self.assignments.items() if owner_site == site_id]

    def get_assignment(self, site_id, assignment_id):
        return self.assignments.get((site_id, assignment_id))

    def respond_assignment(self, *args, **kwargs):
        raise AssertionError("not part of these tests")

    def was_performer(self, site_id, order_id, user_id):
        return any(
            row.site_id == site_id and row.order_id == order_id
            and (row.owner_user_id == user_id or user_id in row.team_user_ids)
            for row in self.assignments.values()
        )

    def list_inspections(self, site_id, order_id):
        return list(self.inspections.get((site_id, order_id), []))

    def is_ready_for_inspection(self, site_id, order_id):
        return self.inspection_ready

    def record_inspection(self, site_id, assignment_id, *, inspector_id, verdict, checklist, at):
        assignment = self.assignments[(site_id, assignment_id)]
        rows = self.inspections.setdefault((site_id, assignment.order_id), [])
        record = FieldInspection(
            id=uuid4(), site_id=site_id, order_id=assignment.order_id, attempt=len(rows) + 1,
            inspector_id=inspector_id, verdict=verdict, checklist=dict(checklist), at=at,
        )
        rows.append(record)
        return record


def setup_field(*, reviewer_is_worker=False, file_store=None, max_image_bytes=10_000_000):
    site_id, zone_id = uuid4(), uuid4()
    worker_id = uuid4()
    employee_id = uuid4()
    order_id = uuid4()
    assignment = FieldAssignment(
        id=uuid4(), site_id=site_id, order_id=order_id, zone_id=zone_id, ver=3,
        owner_employee_id=employee_id, owner_user_id=worker_id, state="accepted",
    )
    reviewer_id = worker_id if reviewer_is_worker else uuid4()
    service = FieldService(
        InMemoryFieldRepository(), work=FakeWorkProvider([assignment]), file_store=file_store,
        max_image_bytes=max_image_bytes,
    )
    return service, assignment, make_context(worker_id, site_id, zone_id), make_context(reviewer_id, site_id, zone_id, role=Role.GS)


def test_photo_upload_derives_hash_size_and_mime_from_bytes_and_attaches_to_assignment():
    store = FakeFileStore()
    service, assignment, worker, _ = setup_field(file_store=store)
    key = uuid4()

    evidence = service.submit_evidence(
        worker, assignment.id, content=JPEG, content_type="image/jpeg", kind="after", captured_at=NOW,
        idempotency_key=key,
    )

    assert evidence.assignment_id == assignment.id
    assert evidence.zone_id == assignment.zone_id
    assert evidence.uploaded_by_id == worker.user_id
    assert evidence.digest == sha256(JPEG).hexdigest()
    assert evidence.size_bytes == len(JPEG)
    assert evidence.mime == "image/jpeg"
    assert store.saved[0][3] == JPEG

    retry = service.submit_evidence(
        worker, assignment.id, content=JPEG, content_type="image/jpeg", kind="after", captured_at=NOW,
        idempotency_key=key,
    )
    assert retry.id == evidence.id
    assert len(store.saved) == 1


def test_evidence_service_method_is_synchronous_for_threadpool_dispatch():
    assert iscoroutinefunction(FieldService.submit_evidence) is False
    assert "run_in_threadpool" in getsource(field_router.submit_evidence)


@pytest.mark.parametrize(
    ("content", "content_type"),
    [(b"not an image", "image/jpeg"), (JPEG, "image/png"), (JPEG, "application/pdf")],
)
def test_photo_upload_rejects_unsupported_or_mismatched_content_before_storage(content, content_type):
    store = FakeFileStore()
    service, assignment, worker, _ = setup_field(file_store=store)

    with pytest.raises(ValueError):
        service.submit_evidence(
            worker, assignment.id, content=content, content_type=content_type, kind="after", captured_at=NOW,
            idempotency_key=uuid4(),
        )
    assert store.saved == []


def test_photo_upload_enforces_size_and_fails_closed_when_file_store_is_missing():
    store = FakeFileStore()
    service, assignment, worker, _ = setup_field(file_store=store, max_image_bytes=8)
    with pytest.raises(ValueError, match="dung lượng"):
        service.submit_evidence(
            worker, assignment.id, content=JPEG, content_type="image/jpeg", kind="after", captured_at=NOW,
            idempotency_key=uuid4(),
        )
    assert store.saved == []

    service, assignment, worker, _ = setup_field()
    with pytest.raises(FieldDependencyUnavailable, match="file"):
        service.submit_evidence(
            worker, assignment.id, content=JPEG, content_type="image/jpeg", kind="after", captured_at=NOW,
            idempotency_key=uuid4(),
        )


def test_inspector_cannot_approve_own_work_even_when_employee_and_user_ids_differ():
    service, assignment, _, worker_context = setup_field(reviewer_is_worker=True)
    assert assignment.owner_employee_id != worker_context.user_id

    with pytest.raises(FieldForbiddenError, match="tự kiểm") as error:
        service.inspect_assignment(worker_context, assignment.id, verdict="passed", checklist={"floor": True})

    assert error.value.code == "forbidden"


def test_inspection_revisions_keep_first_result_separate():
    service, assignment, _, reviewer = setup_field()

    first = service.inspect_assignment(reviewer, assignment.id, verdict="failed", checklist={"floor": False})
    second = service.inspect_assignment(reviewer, assignment.id, verdict="passed", checklist={"floor": True})

    assert isinstance(first, InspectionOutcome)
    assert first.inspection.attempt == 1
    assert first.first_inspection.verdict == "failed"
    assert second.inspection.attempt == 2
    assert second.inspection.verdict == "passed"
    assert second.first_inspection.attempt == 1
    assert second.first_inspection.verdict == "failed"


def test_inspection_is_blocked_until_required_evidence_is_ready():
    service, assignment, _, reviewer = setup_field()
    service.work.inspection_ready = False

    with pytest.raises(ValueError, match="chưa đồng bộ"):
        service.inspect_assignment(reviewer, assignment.id, verdict="passed", checklist={"floor": True})

    assert service.work.list_inspections(assignment.site_id, assignment.order_id) == []


def test_inspection_is_blocked_while_assigned_work_is_not_finished():
    service, assignment, _, reviewer = setup_field()
    service.work.inspection_ready = False

    with pytest.raises(ValueError, match="chưa đồng bộ"):
        service.inspect_assignment(reviewer, assignment.id, verdict="passed", checklist={"floor": True})

    assert service.work.list_inspections(assignment.site_id, assignment.order_id) == []


def test_reusing_photo_idempotency_key_for_different_content_is_conflict():
    store = FakeFileStore()
    service, assignment, worker, _ = setup_field(file_store=store)
    key = uuid4()
    service.submit_evidence(
        worker, assignment.id, content=JPEG, content_type="image/jpeg", kind="after", captured_at=NOW,
        idempotency_key=key,
    )

    with pytest.raises(ValueError, match="idempotency"):
        service.submit_evidence(
            worker, assignment.id, content=JPEG[:-2] + b"changed\xff\xd9", content_type="image/jpeg", kind="after",
            captured_at=NOW, idempotency_key=key,
        )
    assert len(store.saved) == 1


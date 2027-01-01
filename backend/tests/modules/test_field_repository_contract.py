from datetime import datetime, timedelta, timezone
from hashlib import sha256
from uuid import uuid4

import pytest

from app.modules.field.domain import Checkpoint, FieldCheckin, FieldEvidence, FieldInspection, SyncReceipt
from app.modules.field.service import FieldConflictError, FieldRuleError


NOW = datetime(2026, 12, 31, 9, tzinfo=timezone.utc)


@pytest.fixture
def scoped_field_rows(field_repo_backend):
    backend, repo = field_repo_backend
    site_a, site_b = uuid4(), uuid4()
    actor, device, assignment_id, checkpoint_id, order_id = (uuid4() for _ in range(5))
    backend.ensure_site(site_a)
    backend.ensure_site(site_b)
    checkpoint = Checkpoint(checkpoint_id, site_a, uuid4(), f"QR-{uuid4().hex}",
                            NOW - timedelta(hours=1), NOW + timedelta(hours=1), "active")
    repo.put_checkpoint(checkpoint)
    checkin = FieldCheckin(uuid4(), site_a, assignment_id, checkpoint_id, actor, device,
                           "qr", NOW, NOW)
    repo.put_checkin(checkin)
    evidence = FieldEvidence(
        uuid4(), site_a, assignment_id, uuid4(), uuid4(), "after", NOW, actor,
        sha256(b"field-evidence").hexdigest(), 14, "image/jpeg", uuid4(),
    )
    repo.put_evidence(evidence)
    inspection = FieldInspection(uuid4(), site_a, order_id, 1, actor, "passed", {"surface": True}, NOW)
    repo.put_inspection(inspection)
    receipt = SyncReceipt(
        site_a, actor, device, uuid4(), assignment_id, 1, "checkin", sha256(b"body").hexdigest(),
        NOW, NOW, "accepted", {"result": {"ok": True}},
    )
    key = (site_a, actor, device, receipt.op_id)
    repo.put_sync_receipt(key, receipt)
    repo.put_downloaded_assignment(site_a, actor, device, assignment_id, 1, NOW)
    repo.set_last_happened_at(site_a, assignment_id, actor, "checkin", NOW)
    return locals()


@pytest.mark.parametrize(
    "method_name",
    [
        "get_checkpoint_by_code", "find_checkin", "list_checkins", "find_evidence_idempotent",
        "list_evidence", "list_inspections", "find_sync_receipt", "last_happened_at",
        "get_downloaded_assignment", "get_downloaded_assignment_at", "get_last_downloaded_assignment_at",
    ],
)
def test_every_field_read_hides_site_a_rows_from_site_b(method_name, scoped_field_rows):
    d = scoped_field_rows
    calls = {
        "get_checkpoint_by_code": lambda: d["repo"].get_checkpoint_by_code(d["site_b"], d["checkpoint"].code),
        "find_checkin": lambda: d["repo"].find_checkin(d["site_b"], d["assignment_id"], d["checkpoint_id"]),
        "list_checkins": lambda: d["repo"].list_checkins(d["site_b"], d["assignment_id"]),
        "find_evidence_idempotent": lambda: d["repo"].find_evidence_idempotent(
            d["site_b"], d["actor"], d["evidence"].idempotency_key,
        ),
        "list_evidence": lambda: d["repo"].list_evidence(d["site_b"], d["assignment_id"]),
        "list_inspections": lambda: d["repo"].list_inspections(d["site_b"], d["order_id"]),
        "find_sync_receipt": lambda: d["repo"].find_sync_receipt(
            (d["site_b"], d["actor"], d["device"], d["receipt"].op_id),
        ),
        "last_happened_at": lambda: d["repo"].last_happened_at(
            d["site_b"], d["assignment_id"], d["actor"], "checkin",
        ),
        "get_downloaded_assignment": lambda: d["repo"].get_downloaded_assignment(
            d["site_b"], d["actor"], d["device"], d["assignment_id"],
        ),
        "get_downloaded_assignment_at": lambda: d["repo"].get_downloaded_assignment_at(
            d["site_b"], d["actor"], d["device"], d["assignment_id"],
        ),
        "get_last_downloaded_assignment_at": lambda: d["repo"].get_last_downloaded_assignment_at(
            d["site_b"], d["actor"], d["device"], d["assignment_id"],
        ),
    }
    result = calls[method_name]()
    assert result == [] if method_name.startswith("list_") else result is None


@pytest.mark.parametrize("method_name", ["put_checkpoint", "put_checkin", "put_evidence", "put_inspection"])
def test_domain_id_cannot_be_moved_to_another_site(method_name, scoped_field_rows):
    from dataclasses import replace

    d = scoped_field_rows
    row = {
        "put_checkpoint": d["checkpoint"],
        "put_checkin": d["checkin"],
        "put_evidence": d["evidence"],
        "put_inspection": d["inspection"],
    }[method_name]
    with pytest.raises((ValueError, FieldConflictError, FieldRuleError)):
        getattr(d["repo"], method_name)(replace(row, site_id=d["site_b"]))


def test_receipt_scope_cannot_disagree_with_its_site_or_actor(scoped_field_rows):
    d = scoped_field_rows
    with pytest.raises((ValueError, FieldRuleError)):
        d["repo"].put_sync_receipt((d["site_b"], d["actor"], d["device"], d["receipt"].op_id), d["receipt"])


@pytest.mark.parametrize(
    "method_name",
    ["put_checkin", "put_evidence", "put_inspection", "put_sync_receipt",
     "put_downloaded_assignment", "set_last_happened_at"],
)
def test_every_assignment_write_rejects_an_id_owned_by_another_site(method_name, scoped_field_rows):
    d = scoped_field_rows
    foreign_op_id = uuid4()
    operations = {
        "put_checkin": lambda: d["repo"].put_checkin(
            FieldCheckin(uuid4(), d["site_b"], d["assignment_id"], d["checkpoint_id"], d["actor"],
                         d["device"], "qr", NOW, NOW),
        ),
        "put_evidence": lambda: d["repo"].put_evidence(
            FieldEvidence(uuid4(), d["site_b"], d["assignment_id"], d["evidence"].zone_id, uuid4(),
                          "after", NOW, d["actor"], sha256(b"other-site").hexdigest(), 10,
                          "image/jpeg", uuid4()),
        ),
        "put_inspection": lambda: d["repo"].put_inspection(
            FieldInspection(uuid4(), d["site_b"], d["order_id"], 2, d["actor"], "passed", {}, NOW),
        ),
        "put_sync_receipt": lambda: d["repo"].put_sync_receipt(
            (d["site_b"], d["actor"], d["device"], foreign_op_id),
            SyncReceipt(d["site_b"], d["actor"], d["device"], foreign_op_id, d["assignment_id"], 1,
                        "checkin", sha256(b"other-site").hexdigest(), NOW, NOW, "accepted", {}),
        ),
        "put_downloaded_assignment": lambda: d["repo"].put_downloaded_assignment(
            d["site_b"], d["actor"], d["device"], d["assignment_id"], 1, NOW,
        ),
        "set_last_happened_at": lambda: d["repo"].set_last_happened_at(
            d["site_b"], d["assignment_id"], d["actor"], "checkin", NOW,
        ),
    }
    with pytest.raises((ValueError, FieldRuleError)):
        operations[method_name]()


def test_checkpoint_upsert_cannot_change_its_zone(scoped_field_rows):
    from dataclasses import replace

    d = scoped_field_rows
    with pytest.raises((FieldConflictError, FieldRuleError)):
        d["repo"].put_checkpoint(replace(d["checkpoint"], zone_id=uuid4()))


def test_write_savepoint_allows_caller_to_continue_after_a_business_error(scoped_field_rows):
    d = scoped_field_rows
    duplicate_code = Checkpoint(
        uuid4(), d["site_a"], d["checkpoint"].zone_id, d["checkpoint"].code,
        NOW - timedelta(minutes=1), NOW + timedelta(minutes=1), "active",
    )
    later = Checkpoint(
        uuid4(), d["site_a"], d["checkpoint"].zone_id, f"QR-{uuid4().hex}",
        NOW - timedelta(minutes=1), NOW + timedelta(minutes=1), "active",
    )
    with d["repo"].transaction():
        with pytest.raises((ValueError, FieldConflictError, FieldRuleError)):
            d["repo"].put_checkpoint(duplicate_code)
        d["repo"].put_checkpoint(later)
    assert d["repo"].get_checkpoint_by_code(d["site_a"], later.code) == later


def test_field_lists_keep_insert_order_and_inspection_attempt_order(scoped_field_rows):
    d = scoped_field_rows
    second_checkpoint = Checkpoint(uuid4(), d["site_a"], d["checkpoint"].zone_id, f"QR-{uuid4().hex}",
                                   NOW - timedelta(minutes=1), NOW + timedelta(minutes=1), "active")
    d["repo"].put_checkpoint(second_checkpoint)
    second_checkin = FieldCheckin(uuid4(), d["site_a"], d["assignment_id"], second_checkpoint.id,
                                  d["actor"], d["device"], "qr", NOW, NOW)
    d["repo"].put_checkin(second_checkin)
    second_evidence = FieldEvidence(
        uuid4(), d["site_a"], d["assignment_id"], d["evidence"].zone_id, uuid4(), "before", NOW,
        d["actor"], sha256(b"before-evidence").hexdigest(), 15, "image/jpeg", uuid4(),
    )
    d["repo"].put_evidence(second_evidence)
    second_inspection = FieldInspection(uuid4(), d["site_a"], d["order_id"], 2, d["actor"],
                                        "failed", {"surface": False}, NOW)
    d["repo"].put_inspection(second_inspection)

    assert d["repo"].list_checkins(d["site_a"], d["assignment_id"]) == [d["checkin"], second_checkin]
    assert d["repo"].list_evidence(d["site_a"], d["assignment_id"]) == [d["evidence"], second_evidence]
    assert d["repo"].list_inspections(d["site_a"], d["order_id"]) == [d["inspection"], second_inspection]


def test_failed_repository_transaction_restores_all_repository_rows(field_repo_backend):
    _, repo = field_repo_backend
    site_id, actor, assignment_id, device_id = (uuid4() for _ in range(4))
    receipt = SyncReceipt(site_id, actor, device_id, uuid4(), assignment_id, 1, "accept",
                          sha256(b"body").hexdigest(), NOW, NOW, "accepted", {})
    with pytest.raises(RuntimeError, match="rollback sentinel"):
        with repo.transaction():
            repo.put_sync_receipt((site_id, actor, device_id, receipt.op_id), receipt)
            repo.put_downloaded_assignment(site_id, actor, device_id, assignment_id, 1, NOW)
            raise RuntimeError("rollback sentinel")
    assert repo.find_sync_receipt((site_id, actor, device_id, receipt.op_id)) is None
    assert repo.get_downloaded_assignment(site_id, actor, device_id, assignment_id) is None

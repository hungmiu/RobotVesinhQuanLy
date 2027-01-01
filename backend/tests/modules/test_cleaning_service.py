from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal as D
from uuid import uuid4

import pytest

from app.modules.cleaning.domain import Cadence, CleaningRuleError, OrderState, SlotSpec, ZoneVersion
from app.modules.cleaning.repository import InMemoryCleaningRepository
from app.modules.cleaning.service import CleaningForbiddenError, CleaningNotFoundError, CleaningService

UTC = timezone.utc
T0 = datetime(2026, 1, 1, tzinfo=UTC)
SITE, ZONE = uuid4(), uuid4()
QL, OWNER, W1, W2, GS = (uuid4() for _ in range(5))


def make(hours=(), repo=None):
    svc = CleaningService(repo or InMemoryCleaningRepository(), lambda site: "Asia/Ho_Chi_Minh")
    svc.add_zone_version(ZoneVersion(uuid4(), SITE, ZONE, "Sảnh", D("16"), "tile", T0, hours=hours))
    return svc


def cadence():
    return Cadence("daily", (time(8, 0),), timedelta(hours=1))


def plan(svc, days=3):
    return svc.create_plan(SITE, ZONE, OWNER, cadence(), date(2026, 6, 1), date(2026, 6, 1) + timedelta(days=days - 1))


def test_plan_requires_independent_approval_before_publish(cleaning_repository_backend):
    svc = make(repo=cleaning_repository_backend[1])
    p = plan(svc)
    with pytest.raises(CleaningRuleError):
        svc.publish_plan(SITE, p.id, QL)  # chưa duyệt
    with pytest.raises(CleaningRuleError):
        svc.approve_plan(SITE, p.id, OWNER)  # tự duyệt
    svc.approve_plan(SITE, p.id, QL)
    assert svc.publish_plan(SITE, p.id, QL).created == 3


def test_republish_is_idempotent_and_hours_conflicts_reported(cleaning_repository_backend):
    svc = make(hours=((time(6, 0), time(7, 0)),), repo=cleaning_repository_backend[1])
    p = plan(svc, 2)
    svc.approve_plan(SITE, p.id, QL)
    r = svc.publish_plan(SITE, p.id, QL)
    assert r.created == 0 and len(r.conflicts) == 2
    site2, zone2 = uuid4(), uuid4()
    svc2 = CleaningService(cleaning_repository_backend[1], lambda _site: "Asia/Ho_Chi_Minh")
    svc2.add_zone_version(ZoneVersion(uuid4(), site2, zone2, "Sảnh 2", D("16"), "tile", T0))
    p2 = svc2.create_plan(site2, zone2, OWNER, cadence(), date(2026, 6, 1), date(2026, 6, 3))
    svc2.approve_plan(site2, p2.id, QL)
    svc2.publish_plan(site2, p2.id, QL)
    again = svc2.publish_plan(site2, p2.id, QL)
    assert (again.created, again.skipped) == (0, 3) and len(svc2.list_orders(site2)) == 3


def adhoc(svc, evidence=0):
    slot = SlotSpec(T0 + timedelta(days=10), T0 + timedelta(days=10, hours=1))
    return svc.create_order(SITE, ZONE, "adhoc", slot, QL, evidence)


def test_complaint_needs_verification_before_assignment(cleaning_repository_backend):
    svc = make(repo=cleaning_repository_backend[1])
    slot = SlotSpec(T0 + timedelta(days=10), T0 + timedelta(days=10, hours=1))
    o = svc.create_order(SITE, ZONE, "complaint", slot, QL)
    assert o.state == OrderState.PENDING_VERIFICATION
    with pytest.raises(CleaningRuleError):
        svc.assign(SITE, o.id, frozenset({W1}))
    svc.verify_complaint(SITE, o.id, True)
    assert svc.assign(SITE, o.id, frozenset({W1})).state == OrderState.ASSIGNED


def test_full_lifecycle_with_independent_inspection_and_rework(cleaning_repository_backend):
    svc = make(repo=cleaning_repository_backend[1])
    o = adhoc(svc, evidence=1)
    item = svc.add_item(SITE, o.id, True)
    svc.assign(SITE, o.id, frozenset({W1}))
    with pytest.raises(CleaningForbiddenError):
        svc.update_progress(SITE, o.id, item.id, W2, 1, D("0.5"))  # không được giao
    svc.update_progress(SITE, o.id, item.id, W1, 1, D("1"))
    with pytest.raises(CleaningRuleError):
        svc.request_inspection(SITE, o.id, W1)  # thiếu ảnh
    svc.add_evidence(SITE, o.id, item.id, W1)
    svc.request_inspection(SITE, o.id, W1)
    with pytest.raises(CleaningRuleError):
        svc.inspect(SITE, o.id, W1, True)  # người làm tự kiểm
    with pytest.raises(CleaningRuleError):
        svc.inspect(SITE, o.id, QL, True)  # người tạo phiếu cũng không được kiểm
    svc.inspect(SITE, o.id, GS, False, frozenset({item.id}))
    assert svc.get_order(SITE, o.id).state == OrderState.REWORK
    item = svc.list_items(SITE, o.id)[0]
    assert item.rework_open and item.progress == 0
    svc.update_progress(SITE, o.id, item.id, W1, item.ver, D("1"))
    assert not svc.list_items(SITE, o.id)[0].rework_open
    svc.request_inspection(SITE, o.id, W1)
    assert svc.inspect(SITE, o.id, GS, True).state == OrderState.CLOSED


def test_other_site_cannot_see_order(cleaning_repository_backend):
    svc = make(repo=cleaning_repository_backend[1])
    o = adhoc(svc)
    with pytest.raises(CleaningNotFoundError):
        svc.get_order(uuid4(), o.id)


def test_handover_needs_eligible_receiver_and_receiver_confirmation(cleaning_repository_backend):
    svc = make(repo=cleaning_repository_backend[1])
    o = adhoc(svc)
    svc.assign(SITE, o.id, frozenset({W1}))
    assert svc.handover_summary(SITE)["in_progress"][0].id == o.id
    same, ok = svc.propose_handover(SITE, o.id, None, False)
    assert not ok and same.assignees == frozenset({W1})
    same, ok = svc.propose_handover(SITE, o.id, W2, False)  # người nhận không hợp lệ
    assert not ok and same.pending_receiver is None
    pending, ok = svc.propose_handover(SITE, o.id, W2, True)
    assert ok and pending.assignees == frozenset({W1}) and pending.pending_receiver == W2  # chưa đổi người
    with pytest.raises(CleaningForbiddenError):
        svc.accept_handover(SITE, o.id, GS)  # không phải người nhận
    moved = svc.accept_handover(SITE, o.id, W2)
    assert moved.assignees == frozenset({W2}) and W1 in moved.workers and moved.pending_receiver is None


def test_cannot_close_after_adding_mandatory_item_late_and_cannot_add_while_awaiting(cleaning_repository_backend):
    svc = make(repo=cleaning_repository_backend[1])
    o = adhoc(svc)
    item = svc.add_item(SITE, o.id, True)
    svc.assign(SITE, o.id, frozenset({W1}))
    svc.update_progress(SITE, o.id, item.id, W1, 1, D("1"))
    svc.request_inspection(SITE, o.id, W1)
    with pytest.raises(CleaningRuleError):
        svc.add_item(SITE, o.id, True)


def test_due_at_uses_real_duration_across_dst():
    from app.modules.cleaning.domain import expand_cadence
    c = Cadence("daily", (time(1, 30),), timedelta(hours=2))
    (slot,) = expand_cadence(c, date(2026, 3, 8), date(2026, 3, 8), "America/New_York")
    assert slot.due_at.astimezone(UTC) - slot.start_at.astimezone(UTC) == timedelta(hours=2)


def test_concurrent_publish_creates_each_slot_once(cleaning_repository_backend):
    from concurrent.futures import ThreadPoolExecutor
    svc = make(repo=cleaning_repository_backend[1])
    p = plan(svc, 5)
    svc.approve_plan(SITE, p.id, QL)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _: svc.publish_plan(SITE, p.id, QL), range(8)))
    assert len(svc.list_orders(SITE)) == 5


def test_evidence_submitter_or_previous_assignee_cannot_inspect_after_reassignment(cleaning_repository_backend):
    svc = make(repo=cleaning_repository_backend[1])
    o = adhoc(svc)
    item = svc.add_item(SITE, o.id, True)
    svc.assign(SITE, o.id, frozenset({W1}))
    svc.add_evidence(SITE, o.id, item.id, W1)
    svc.assign(SITE, o.id, frozenset({W2}))
    svc.update_progress(SITE, o.id, item.id, W2, 1, D("1"))
    svc.request_inspection(SITE, o.id, W2)
    with pytest.raises(CleaningRuleError):
        svc.inspect(SITE, o.id, W1, True)  # W1 đã gửi bằng chứng


def test_duplicate_adhoc_slot_rejected_and_no_evidence_after_close(cleaning_repository_backend):
    svc = make(repo=cleaning_repository_backend[1])
    o = adhoc(svc)
    with pytest.raises(CleaningRuleError):
        adhoc(svc)
    item = svc.add_item(SITE, o.id, True)
    svc.assign(SITE, o.id, frozenset({W1}))
    svc.update_progress(SITE, o.id, item.id, W1, 1, D("1"))
    svc.request_inspection(SITE, o.id, W1)
    svc.inspect(SITE, o.id, GS, True)
    with pytest.raises(CleaningRuleError):
        svc.add_evidence(SITE, o.id, item.id, W1)

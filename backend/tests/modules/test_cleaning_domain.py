from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal as D
from uuid import uuid4

import pytest

from app.modules.cleaning.domain import (
    Cadence, CleaningRuleError, Item, OrderState, SlotSpec, ZoneVersion, add_zone_version, apply_progress,
    can_request_inspection, check_independent_inspection, decide_handover, expand_cadence, handover_group,
    initial_order_state, order_progress, transition, validate_polygon, version_at, within_allowed_hours,
)

UTC = timezone.utc
T0 = datetime(2026, 1, 1, tzinfo=UTC)
SQUARE = tuple((D(x), D(y)) for x, y in ((0, 0), (4, 0), (4, 4), (0, 4)))


def zv(valid_from=T0, valid_to=None, **kw):
    base = dict(id=uuid4(), site_id=uuid4(), zone_id=uuid4(), name="Sảnh", area_m2=D("16"), surface="tile",
                valid_from=valid_from, valid_to=valid_to)
    return ZoneVersion(**{**base, **kw})


def test_polygon_valid_square_and_invalid_shapes():
    validate_polygon(SQUARE)
    bowtie = tuple((D(x), D(y)) for x, y in ((0, 0), (4, 4), (4, 0), (0, 4)))
    for bad in (SQUARE[:2], bowtie, tuple((D(x), D(0)) for x in range(3))):
        with pytest.raises(CleaningRuleError):
            validate_polygon(bad)


def test_zone_version_rejects_non_positive_area_and_bad_validity():
    with pytest.raises(CleaningRuleError):
        zv(area_m2=D("0"))
    with pytest.raises(CleaningRuleError):
        zv(valid_to=T0)


def test_cleaning_decimals_match_numeric_18_4():
    with pytest.raises(CleaningRuleError, match=r"numeric\(18,4\)"):
        zv(area_m2=D("1.00001"))
    with pytest.raises(CleaningRuleError, match=r"numeric\(18,4\)"):
        Item(uuid4(), uuid4(), True, D("0.00001"))
    with pytest.raises(CleaningRuleError, match="tiến độ hoặc số ảnh"):
        Item(uuid4(), uuid4(), True, D("1.0001"))


def test_new_zone_version_closes_open_one_and_no_overlap():
    v1 = zv()
    v2 = zv(valid_from=T0 + timedelta(days=30), zone_id=v1.zone_id)
    out = add_zone_version([v1], v2)
    assert out[0].valid_to == v2.valid_from and out[1].valid_to is None
    assert version_at(out, T0 + timedelta(days=10)).id == v1.id
    assert version_at(out, T0 + timedelta(days=31)).id == v2.id
    with pytest.raises(CleaningRuleError):  # bản mới không được bắt đầu trước bản đang mở
        add_zone_version([v1], zv(valid_from=T0 - timedelta(days=1)))


def test_overlapping_closed_versions_rejected():
    closed = zv(valid_to=T0 + timedelta(days=10))
    with pytest.raises(CleaningRuleError):
        add_zone_version([closed], zv(valid_from=T0 + timedelta(days=5), valid_to=T0 + timedelta(days=20)))


def test_expand_daily_uses_site_timezone_not_utc():
    c = Cadence("daily", (time(23, 30),), timedelta(minutes=30))
    slots = expand_cadence(c, date(2026, 6, 1), date(2026, 6, 2), "Asia/Ho_Chi_Minh")
    assert len(slots) == 2
    # 23:30 giờ địa phương (UTC+7) = 16:30 UTC cùng ngày
    assert slots[0].start_at.astimezone(UTC) == datetime(2026, 6, 1, 16, 30, tzinfo=UTC)


def test_expand_weekly_and_exclusions():
    c = Cadence("weekly", (time(6, 0),), timedelta(hours=1), weekdays=(0, 2))  # thứ hai, thứ tư
    days = [s.start_at.date() for s in expand_cadence(c, date(2026, 6, 1), date(2026, 6, 14), "UTC")]
    assert days == [date(2026, 6, 1), date(2026, 6, 3), date(2026, 6, 8), date(2026, 6, 10)]
    ex = frozenset({date(2026, 6, 3)})
    days2 = [s.start_at.date() for s in expand_cadence(c, date(2026, 6, 1), date(2026, 6, 14), "UTC", ex)]
    assert date(2026, 6, 3) not in days2 and len(days2) == 3


def test_expand_skips_nonexistent_local_time_on_dst_gap():
    c = Cadence("daily", (time(2, 30),), timedelta(minutes=30))
    # Berlin 2026-03-29 02:30 không tồn tại (chuyển giờ mùa hè)
    slots = expand_cadence(c, date(2026, 3, 28), date(2026, 3, 30), "Europe/Berlin")
    assert [s.start_at.date() for s in slots] == [date(2026, 3, 28), date(2026, 3, 30)]


def test_cadence_validation():
    for kw in (dict(freq="monthly"), dict(times=()), dict(duration=timedelta(0)), dict(freq="weekly")):
        base = dict(freq="daily", times=(time(6, 0),), duration=timedelta(hours=1))
        with pytest.raises(CleaningRuleError):
            Cadence(**{**base, **kw})
    with pytest.raises(CleaningRuleError):
        expand_cadence(Cadence("daily", (time(6),), timedelta(hours=1)), date(2026, 6, 2), date(2026, 6, 1), "UTC")


def test_allowed_hours_use_local_time_and_reject_midnight_crossing():
    v = zv(hours=((time(6, 0), time(18, 0)),))
    tz = "Asia/Ho_Chi_Minh"

    def local(h, m=0, d=1):
        return datetime(2026, 6, d, h, m, tzinfo=timezone(timedelta(hours=7)))

    assert within_allowed_hours(v, SlotSpec(local(7), local(8)), tz)
    assert not within_allowed_hours(v, SlotSpec(local(5), local(6)), tz)
    assert not within_allowed_hours(v, SlotSpec(local(17, 30), local(18, 30)), tz)
    assert not within_allowed_hours(v, SlotSpec(local(17), local(7, d=2)), tz)
    assert within_allowed_hours(zv(), SlotSpec(local(3), local(4)), tz)  # không giới hạn


def test_order_state_machine():
    assert initial_order_state("complaint") == OrderState.PENDING_VERIFICATION
    assert initial_order_state("scheduled") == OrderState.NEW
    with pytest.raises(CleaningRuleError):
        initial_order_state("walkin")
    assert transition(OrderState.PENDING_VERIFICATION, OrderState.NEW) == OrderState.NEW
    for cur, tgt in ((OrderState.NEW, OrderState.CLOSED), (OrderState.IN_PROGRESS, OrderState.CLOSED),
                     (OrderState.CLOSED, OrderState.NEW), (OrderState.PENDING_VERIFICATION, OrderState.ASSIGNED)):
        with pytest.raises(CleaningRuleError):
            transition(cur, tgt)


def item(progress="0", mandatory=True, **kw):
    return Item(uuid4(), uuid4(), mandatory, D(progress), **kw)


def test_progress_from_mandatory_items_only():
    items = [item("1"), item("0.5"), item("0", mandatory=False)]
    assert order_progress(items) == D("0.7500")
    assert order_progress([]) == D(0)
    assert order_progress([item("0.2", mandatory=False)]) == D("0.2000")


def test_apply_progress_is_versioned_and_monotonic():
    it = item("0.2")
    up = apply_progress(it, 1, D("0.6"))
    assert up.ver == 2 and up.progress == D("0.6")
    with pytest.raises(CleaningRuleError):
        apply_progress(it, 5, D("0.6"))  # sai phiên bản
    with pytest.raises(CleaningRuleError):
        apply_progress(up, 2, D("0.3"))  # giảm
    with pytest.raises(CleaningRuleError):
        apply_progress(up, 2, D("1.2"))


def test_inspection_requires_complete_evidence_and_no_open_rework():
    done = [item("1", evidence_count=2)]
    can_request_inspection(done, 2)
    with pytest.raises(CleaningRuleError):
        can_request_inspection(done, 3)  # thiếu ảnh
    with pytest.raises(CleaningRuleError):
        can_request_inspection([item("0.9", evidence_count=5)], 1)  # chưa xong
    with pytest.raises(CleaningRuleError):
        can_request_inspection([item("1", evidence_count=5, rework_open=True)], 1)
    with pytest.raises(CleaningRuleError):
        can_request_inspection([], 0)
    can_request_inspection([item("1", evidence_count=1), item("0", mandatory=False)], 1)  # phần tùy chọn bỏ qua


def test_inspector_must_be_independent_of_workers():
    worker, other = uuid4(), uuid4()
    check_independent_inspection(other, frozenset({worker}))
    with pytest.raises(CleaningRuleError):
        check_independent_inspection(worker, frozenset({worker}))


def test_handover_groups_and_decisions():
    assert handover_group(OrderState.NEW, False) == "unassigned"
    assert handover_group(OrderState.ASSIGNED, True) == "in_progress"
    assert handover_group(OrderState.REWORK, True) == "in_progress"
    assert handover_group(OrderState.AWAITING_INSPECTION, True) == "awaiting_inspection"
    for s in (OrderState.CLOSED, OrderState.CANCELLED, OrderState.PENDING_VERIFICATION):
        assert handover_group(s, True) is None
    member = uuid4()
    assert decide_handover(member, frozenset({member})).accepted
    for receiver in (None, uuid4()):
        d = decide_handover(receiver, frozenset({member}))
        assert not d.accepted and d.keeps_previous_owner and d.notify_manager

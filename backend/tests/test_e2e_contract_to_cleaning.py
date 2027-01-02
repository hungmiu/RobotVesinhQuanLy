"""Kịch bản liên phân hệ: hợp đồng (P05) -> lịch -> phiếu vệ sinh (P01) -> kiểm tra độc lập -> đối soát -> chốt kỳ."""
from dataclasses import replace
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal as D
from uuid import uuid4

import pytest

from app.adapters.contracts_cleaning import CleaningOrderResultProvider, CleaningSlotPublisher, CleaningZoneVersionProvider
from app.modules.cleaning.domain import Cadence, CleaningRuleError, OrderState, ZoneVersion
from app.modules.cleaning.repository import InMemoryCleaningRepository
from app.modules.cleaning.service import CleaningService
from app.modules.contracts.domain import (ContractsDependencyUnavailable, ContractsNotFoundError, ContractsRuleError,
                                          SettlementState)
from app.modules.contracts.repository import InMemoryContractsRepository
from app.modules.contracts.service import ContractsService

UTC = timezone.utc
T0 = datetime(2026, 1, 1, tzinfo=UTC)
NOW = datetime(2026, 4, 1, tzinfo=UTC)
SITE, ZONE, ORG = uuid4(), uuid4(), uuid4()
SYSTEM, HD, PD, WORKER, GS, KH, CC = (uuid4() for _ in range(7))


def build(cleaning_repo=None):
    cleaning = CleaningService(cleaning_repo or InMemoryCleaningRepository(), lambda site: "UTC")
    version = ZoneVersion(uuid4(), SITE, ZONE, "Sảnh", D("16"), "tile", T0)
    cleaning.add_zone_version(version)
    repo = InMemoryContractsRepository()
    box: dict = {}

    def zone_version_of(site, occurrence):
        return box["svc"].get_obligation(site, occurrence.obligation_id).zone_version_id

    def qty_of(site, occurrence_id):
        return repo.get_occurrence(site, occurrence_id).qty

    contracts = ContractsService(
        repo, site_timezone=lambda site: "UTC", zone_version_provider=CleaningZoneVersionProvider(cleaning),
        slot_publisher=CleaningSlotPublisher(cleaning, zone_version_of, SYSTEM),
        order_result_provider=CleaningOrderResultProvider(cleaning, qty_of))
    box["svc"] = contracts
    customer = contracts.create_customer(org_id=ORG, code="ACME", name="Acme")
    contract = contracts.create_contract(org_id=ORG, customer_id=customer.id, code="C1", start=date(2026, 1, 1),
                                         end=date(2026, 12, 31), site_ids=frozenset({SITE}))
    term = contracts.add_term(site_id=SITE, contract_id=contract.id, file_id=uuid4(), valid_from=T0,
                              valid_to=datetime(2027, 1, 1, tzinfo=UTC), maker_id=HD)
    contracts.approve_term(site_id=SITE, contract_id=contract.id, term_id=term.id, approver_id=PD)
    ob = contracts.create_obligation(
        site_id=SITE, term_id=term.id, zone_version_id=version.id, service_id=uuid4(), code="LAU", unit="luot",
        qty=D("1"), cadence=Cadence("daily", (time(8, 0),), timedelta(hours=1)), criteria={}, maker_id=HD)
    contracts.approve_obligation(site_id=SITE, obligation_id=ob.id, reviewer_id=PD)
    return cleaning, contracts, contract, version


def close_order(cleaning, order_id):
    item = cleaning.add_item(SITE, order_id, True)
    cleaning.assign(SITE, order_id, frozenset({WORKER}))
    cleaning.update_progress(SITE, order_id, item.id, WORKER, 1, D("1"))
    cleaning.request_inspection(SITE, order_id, WORKER)
    return cleaning.inspect(SITE, order_id, GS, True)


def test_full_flow_contract_schedule_orders_settlement_and_confirmation(cleaning_repository_backend):
    cleaning, contracts, contract, _version = build(cleaning_repository_backend[1])
    contracts.create_occurrences(site_id=SITE, contract_id=contract.id, first_day=date(2026, 3, 1),
                                 last_day=date(2026, 3, 3), now=NOW)
    orders = cleaning.list_orders(SITE)
    assert len(orders) == 3 and all(o.state == OrderState.NEW and o.occurrence_id for o in orders)
    # chạy lại không nhân đôi phiếu
    contracts.create_occurrences(site_id=SITE, contract_id=contract.id, first_day=date(2026, 3, 1),
                                 last_day=date(2026, 3, 3), now=NOW)
    assert len(cleaning.list_orders(SITE)) == 3

    close_order(cleaning, orders[0].id)  # đạt
    close_order(cleaning, orders[1].id)  # đạt
    cleaning.repo.put_order(SITE, replace(cleaning.get_order(SITE, orders[2].id), state=OrderState.CANCELLED))

    view = contracts.create_settlement(site_id=SITE, contract_id=contract.id, period_start=date(2026, 3, 1),
                                       period_end=date(2026, 3, 3), maker_id=HD)
    lines = {ln.occurrence_id: ln for ln in view.lines}
    assert len(lines) == 3 and sum(ln.due_qty for ln in lines.values()) == D("3")
    assert sorted(ln.accepted_qty for ln in lines.values()) == [D("0"), D("1"), D("1")]
    cancelled_line = lines[orders[2].occurrence_id]
    assert cancelled_line.due_qty == D("1") and cancelled_line.accepted_qty == D("0")  # hủy phiếu không giảm định mức

    contracts.update_settlement_lines(site_id=SITE, settlement_id=view.settlement.id,
                                      updates=[(cancelled_line.occurrence_id, D("0"), "phiếu bị hủy, chưa làm bù")],
                                      edited_by_id=HD)
    contracts.submit_settlement(site_id=SITE, settlement_id=view.settlement.id, submitted_by_id=HD)
    with pytest.raises(ContractsRuleError):
        contracts.confirm_settlement(site_id=SITE, settlement_id=view.settlement.id, side="customer",
                                     actor_id=HD, decision="confirm", now=NOW)  # người trình không tự xác nhận
    contracts.confirm_settlement(site_id=SITE, settlement_id=view.settlement.id, side="customer", actor_id=KH,
                                 decision="confirm", now=NOW)
    done = contracts.confirm_settlement(site_id=SITE, settlement_id=view.settlement.id, side="provider",
                                        actor_id=CC, decision="confirm", now=NOW)
    assert done.settlement.state == SettlementState.CONFIRMED


def test_contract_obligation_rejects_foreign_site_zone_version(cleaning_repository_backend):
    cleaning, contracts, contract, _version = build(cleaning_repository_backend[1])
    other_site = uuid4()
    foreign_version = ZoneVersion(uuid4(), other_site, uuid4(), "Khác", D("10"), "tile", T0)
    cleaning.add_zone_version(foreign_version)
    term = contracts.list_terms(SITE, contract.id)[0]

    with pytest.raises(ContractsNotFoundError, match="phiên bản vùng tại cơ sở"):
        contracts.create_obligation(
            site_id=SITE, term_id=term.id, zone_version_id=foreign_version.id, service_id=uuid4(), code="FOREIGN",
            unit="m2", qty=D("1"), cadence=Cadence("daily", (time(8, 0),), timedelta(hours=1)),
            criteria={}, maker_id=HD,
        )


def test_worker_cannot_inspect_contract_order_and_unclosed_orders_count_nothing(cleaning_repository_backend):
    cleaning, contracts, contract, _version = build(cleaning_repository_backend[1])
    contracts.create_occurrences(site_id=SITE, contract_id=contract.id, first_day=date(2026, 3, 1),
                                 last_day=date(2026, 3, 1), now=NOW)
    (order,) = cleaning.list_orders(SITE)
    item = cleaning.add_item(SITE, order.id, True)
    cleaning.assign(SITE, order.id, frozenset({WORKER}))
    cleaning.update_progress(SITE, order.id, item.id, WORKER, 1, D("1"))
    cleaning.request_inspection(SITE, order.id, WORKER)
    with pytest.raises(CleaningRuleError):
        cleaning.inspect(SITE, order.id, WORKER, True)  # người làm tự kiểm tra bị chặn
    view = contracts.create_settlement(site_id=SITE, contract_id=contract.id, period_start=date(2026, 3, 1),
                                       period_end=date(2026, 3, 1), maker_id=HD)
    assert view.lines[0].due_qty == D("1") and view.lines[0].accepted_qty == D("0")  # chưa đóng thì chưa tính


def test_closed_order_result_carries_the_independent_inspection_id(cleaning_repository_backend):
    cleaning, contracts, contract, _version = build(cleaning_repository_backend[1])
    contracts.create_occurrences(site_id=SITE, contract_id=contract.id, first_day=date(2026, 3, 1),
                                 last_day=date(2026, 3, 1), now=NOW)
    (order,) = cleaning.list_orders(SITE)
    closed = close_order(cleaning, order.id)
    assert closed.inspection_id is not None and closed.inspected_by == GS
    view = contracts.create_settlement(site_id=SITE, contract_id=contract.id, period_start=date(2026, 3, 1),
                                       period_end=date(2026, 3, 1), maker_id=HD)
    assert view.lines[0].basis["accepted_inspection_id"] == str(closed.inspection_id)


def test_publish_failure_midway_leaves_no_orphan_orders_and_rerun_creates_each_once(cleaning_repository_backend):
    cleaning, contracts, contract, _version = build(cleaning_repository_backend[1])
    real = cleaning.ensure_order_for_occurrence
    calls = {"n": 0}

    def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("cleaning store down")
        return real(*args, **kwargs)

    cleaning.ensure_order_for_occurrence = flaky
    with pytest.raises(Exception):
        contracts.create_occurrences(site_id=SITE, contract_id=contract.id, first_day=date(2026, 3, 1),
                                     last_day=date(2026, 3, 3), now=NOW)
    assert cleaning.list_orders(SITE) == []  # phiếu đã tạo trước đó được hoàn tác, không mồ côi
    cleaning.ensure_order_for_occurrence = real
    contracts.create_occurrences(site_id=SITE, contract_id=contract.id, first_day=date(2026, 3, 1),
                                 last_day=date(2026, 3, 3), now=NOW)
    assert len(cleaning.list_orders(SITE)) == 3


def test_started_order_is_never_discarded_and_foreign_site_occurrence_is_a_clean_error(cleaning_repository_backend):
    cleaning, contracts, contract, version = build(cleaning_repository_backend[1])
    contracts.create_occurrences(site_id=SITE, contract_id=contract.id, first_day=date(2026, 3, 1),
                                 last_day=date(2026, 3, 1), now=NOW)
    (order,) = cleaning.list_orders(SITE)
    cleaning.assign(SITE, order.id, frozenset({WORKER}))
    assert cleaning.discard_unstarted_occurrence_order(SITE, order.id) is False
    from app.modules.cleaning.domain import SlotSpec

    other_site = uuid4()
    foreign_version = ZoneVersion(uuid4(), other_site, uuid4(), "Khác", D("10"), "tile", T0)
    cleaning.add_zone_version(foreign_version)
    with pytest.raises(CleaningRuleError):
        cleaning.ensure_order_for_occurrence(other_site, foreign_version.id, order.occurrence_id,
                                             SlotSpec(T0 + timedelta(days=90), T0 + timedelta(days=90, hours=1)), SYSTEM)


def test_concurrent_publish_of_same_occurrence_creates_exactly_one_order(cleaning_repository_backend):
    from concurrent.futures import ThreadPoolExecutor

    from app.modules.cleaning.domain import SlotSpec

    cleaning, _contracts, _contract, version = build(cleaning_repository_backend[1])
    occurrence = uuid4()
    slot = SlotSpec(datetime(2026, 3, 1, 8, tzinfo=UTC), datetime(2026, 3, 1, 9, tzinfo=UTC))
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: cleaning.ensure_order_for_occurrence(SITE, version.id, occurrence, slot, SYSTEM),
                                range(16)))
    assert len(cleaning.list_orders(SITE)) == 1 and sum(1 for _o, new in results if new) == 1


def test_publisher_refuses_zone_version_not_at_site_and_rolls_back(cleaning_repository_backend):
    from app.modules.contracts.service import ContractsDependencyUnavailable as Unavailable

    cleaning, contracts, contract, _version = build(cleaning_repository_backend[1])
    # nghĩa vụ trỏ tới phiên bản không thuộc cơ sở (dữ liệu lệch): phải từ chối, không tạo phiếu, không giữ lịch
    contracts.slot_publisher = CleaningSlotPublisher(cleaning, lambda site, occurrence: uuid4(), SYSTEM)
    with pytest.raises(Unavailable):
        contracts.create_occurrences(site_id=SITE, contract_id=contract.id, first_day=date(2026, 3, 1),
                                     last_day=date(2026, 3, 2), now=NOW)
    assert cleaning.list_orders(SITE) == []
    assert contracts.repository.list_occurrences(SITE, contract.id) == []

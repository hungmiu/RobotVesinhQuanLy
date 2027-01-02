"""Application service for cleaning UC 01.01-01.05. Callers pass the already-authenticated actor id."""

from __future__ import annotations

from dataclasses import replace
from contextlib import nullcontext
from datetime import date
from decimal import Decimal
from typing import Callable
from uuid import UUID, uuid4

from .domain import (
    Cadence, CleaningRuleError, Item, Order, OrderState, Plan, PlanState, PublishResult, SlotSpec, ZoneVersion,
    add_zone_version, apply_progress, can_request_inspection, check_independent_inspection, decide_handover,
    expand_cadence, handover_group, initial_order_state, order_progress, transition, version_at,
    within_allowed_hours,
)
from .repository import CleaningRepository


class CleaningNotFoundError(Exception):
    pass


class CleaningForbiddenError(Exception):
    """Actor lacks a data-level right (e.g. not assigned to the order)."""


class CleaningUnavailableError(Exception):
    def __init__(self, message: str = "dịch vụ vệ sinh tạm thời không khả dụng", *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


class CleaningService:
    def __init__(self, repo: CleaningRepository, site_timezone: Callable[[UUID], str]) -> None:
        self.repo = repo
        self.site_timezone = site_timezone

    def _transaction(self):
        transaction = getattr(self.repo, "transaction", None)
        return transaction() if callable(transaction) else nullcontext()

    # ----- 01.01 -----
    def add_zone_version(self, version: ZoneVersion) -> list[ZoneVersion]:
        with self._transaction():
            existing = self.repo.list_zone_versions_for_update(version.site_id, version.zone_id)
            updated = add_zone_version(existing, version)
            self.repo.put_zone_versions(version.site_id, version.zone_id, updated)
            return updated

    def zone_versions(self, site_id: UUID, zone_id: UUID) -> list[ZoneVersion]:
        return self.repo.list_zone_versions(site_id, zone_id)

    # ----- 01.02 -----
    def create_plan(self, site_id: UUID, zone_id: UUID, owner_id: UUID, cadence: Cadence,
                    first_day: date, last_day: date, exclusions: frozenset[date] = frozenset()) -> Plan:
        if last_day < first_day:
            raise CleaningRuleError("kỳ kế hoạch: kết thúc trước bắt đầu")
        if not self.repo.list_zone_versions(site_id, zone_id):
            raise CleaningRuleError("vùng chưa có phiên bản hiệu lực")
        plan = Plan(uuid4(), site_id, zone_id, owner_id, cadence, first_day, last_day, exclusions)
        self.repo.put_plan(site_id, plan)
        return plan

    def _plan(self, site_id: UUID, plan_id: UUID, *, for_update: bool = False) -> Plan:
        getter = self.repo.get_plan_for_update if for_update else self.repo.get_plan
        plan = getter(site_id, plan_id)
        if plan is None:
            raise CleaningNotFoundError("không tìm thấy kế hoạch")
        return plan

    def approve_plan(self, site_id: UUID, plan_id: UUID, approver_id: UUID) -> Plan:
        with self._transaction():
            plan = self._plan(site_id, plan_id, for_update=True)
            if plan.state != PlanState.DRAFT:
                raise CleaningRuleError("chỉ duyệt kế hoạch đang ở trạng thái nháp")
            if approver_id == plan.owner_id:
                raise CleaningRuleError("người lập kế hoạch không được tự duyệt")
            plan = replace(plan, state=PlanState.APPROVED, approver_id=approver_id)
            self.repo.put_plan(site_id, plan)
            return plan

    def publish_plan(self, site_id: UUID, plan_id: UUID, actor_id: UUID) -> PublishResult:
        """Công bố tạo phiếu theo từng slot; công bố lại không tạo trùng; slot vi phạm được báo trong conflicts."""
        with self._transaction():
            plan = self._plan(site_id, plan_id, for_update=True)
            if plan.state not in (PlanState.APPROVED, PlanState.PUBLISHED):
                raise CleaningRuleError("kế hoạch phải được duyệt trước khi công bố")
            try:
                tz = self.site_timezone(site_id)
            except LookupError as exc:  # cơ sở không có múi giờ: không công bố theo múi giờ đoán
                raise CleaningUnavailableError("không xác định được múi giờ của cơ sở") from exc
            versions = self.repo.list_zone_versions(site_id, plan.zone_id)
            result = PublishResult()
            for slot in expand_cadence(plan.cadence, plan.first_day, plan.last_day, tz, plan.exclusions):
                version = version_at(versions, slot.start_at)
                if version is None:
                    result.conflicts.append(f"{slot.start_at.isoformat()}: vùng không có phiên bản hiệu lực")
                    continue
                if not within_allowed_hours(version, slot, tz):
                    result.conflicts.append(f"{slot.start_at.isoformat()}: ngoài khung giờ cho phép")
                    continue
                order = Order(uuid4(), site_id, plan.zone_id, "scheduled", initial_order_state("scheduled"),
                              slot.start_at, slot.due_at, actor_id, plan_id=plan.id)
                if self.repo.insert_order_for_slot(site_id, order):
                    result.created += 1
                else:
                    result.skipped += 1
            self.repo.put_plan(site_id, replace(plan, state=PlanState.PUBLISHED))
            return result

    # ----- 01.03 -----
    def _order(self, site_id: UUID, order_id: UUID) -> Order:
        order = self.repo.get_order(site_id, order_id)
        if order is None:
            raise CleaningNotFoundError("không tìm thấy phiếu")
        return order

    def get_order(self, site_id: UUID, order_id: UUID) -> Order:
        return self._order(site_id, order_id)

    def list_orders(self, site_id: UUID) -> list[Order]:
        return self.repo.list_orders(site_id)

    def create_order(self, site_id: UUID, zone_id: UUID, source: str, slot: SlotSpec, created_by: UUID,
                     required_evidence: int = 0) -> Order:
        if source == "scheduled":
            raise CleaningRuleError("phiếu theo lịch chỉ sinh từ kế hoạch được công bố")
        state = initial_order_state(source)
        if slot.due_at <= slot.start_at or required_evidence < 0:
            raise CleaningRuleError("thời gian hoặc số ảnh yêu cầu không hợp lệ")
        if version_at(self.repo.list_zone_versions(site_id, zone_id), slot.start_at) is None:
            raise CleaningRuleError("vùng không có phiên bản hiệu lực tại thời điểm này")
        order = Order(uuid4(), site_id, zone_id, source, state, slot.start_at, slot.due_at, created_by,
                      required_evidence=required_evidence)
        with self._transaction():
            if not self.repo.insert_order_unplanned(site_id, order):
                raise CleaningRuleError("slot này đã có phiếu")
        return order

    def add_item(self, site_id: UUID, order_id: UUID, mandatory: bool) -> Item:
        with self._transaction():
            order = self.repo.get_order_for_update(site_id, order_id)
            if order is None:
                raise CleaningNotFoundError("không tìm thấy phiếu")
            if order.state not in (OrderState.NEW, OrderState.ASSIGNED, OrderState.IN_PROGRESS, OrderState.REWORK):
                raise CleaningRuleError("chỉ thêm phần việc khi phiếu chưa gửi kiểm tra hoặc đóng")
            item = Item(uuid4(), order_id, mandatory, Decimal(0))
            self.repo.put_item(site_id, item)
        return item

    def list_items(self, site_id: UUID, order_id: UUID) -> list[Item]:
        self._order(site_id, order_id)
        return self.repo.list_items(site_id, order_id)

    def verify_complaint(self, site_id: UUID, order_id: UUID, valid: bool) -> Order:
        with self._transaction():
            order = self.repo.get_order_for_update(site_id, order_id)
            if order is None:
                raise CleaningNotFoundError("không tìm thấy phiếu")
            target = OrderState.NEW if valid else OrderState.CANCELLED
            order = replace(order, state=transition(order.state, target), ver=order.ver + 1)
            self.repo.put_order(site_id, order)
            return order

    def assign(self, site_id: UUID, order_id: UUID, assignees: frozenset[UUID]) -> Order:
        with self._transaction():
            order = self.repo.get_order_for_update(site_id, order_id)
            if order is None:
                raise CleaningNotFoundError("không tìm thấy phiếu")
            if not assignees:
                raise CleaningRuleError("cần ít nhất một người thực hiện")
            state = order.state if order.state == OrderState.ASSIGNED else transition(order.state, OrderState.ASSIGNED)
            order = replace(order, state=state, assignees=assignees, workers=order.workers | order.assignees,
                            pending_receiver=None, ver=order.ver + 1)
            self.repo.put_order(site_id, order)
            return order

    def ensure_order_for_occurrence(self, site_id: UUID, zone_version_id: UUID, occurrence_id: UUID, slot: SlotSpec,
                                    created_by: UUID) -> tuple[Order, bool]:
        """Phiếu sinh từ lịch hợp đồng (UC 05.03 -> 01.02). Idempotent theo occurrence; trả (phiếu, vừa tạo mới)."""
        if slot.due_at <= slot.start_at:
            raise CleaningRuleError("thời gian phiếu không hợp lệ")
        version = self.zone_version(site_id, zone_version_id)
        if version is None:
            raise CleaningNotFoundError("không tìm thấy phiên bản vùng")
        order = Order(uuid4(), site_id, version.zone_id, "scheduled", OrderState.NEW, slot.start_at, slot.due_at,
                      created_by, occurrence_id=occurrence_id)
        if self.repo.insert_order_for_occurrence(site_id, order):
            return order, True
        existing = self.repo.list_orders_for_occurrences(site_id, [occurrence_id])
        if not existing:  # occurrence đã gắn với cơ sở khác: không lộ, không gộp
            raise CleaningRuleError("lần đến hạn này đã được gắn với phiếu ở cơ sở khác")
        return existing[0], False

    def create_order_for_occurrence(self, site_id: UUID, zone_version_id: UUID, occurrence_id: UUID, slot: SlotSpec,
                                    created_by: UUID) -> Order:
        return self.ensure_order_for_occurrence(site_id, zone_version_id, occurrence_id, slot, created_by)[0]

    def discard_unstarted_occurrence_order(self, site_id: UUID, order_id: UUID) -> bool:
        """Bù trừ khi công bố lịch hợp đồng lỗi giữa chừng: chỉ xóa phiếu định kỳ còn NEW, chưa giao, chưa có phần việc."""
        with self._transaction():
            order = self.repo.get_order_for_update(site_id, order_id)
            if (order is None or order.occurrence_id is None or order.state != OrderState.NEW or order.assignees
                    or self.repo.list_items(site_id, order_id)):
                return False
            return self.repo.delete_order(site_id, order_id)

    def zone_version(self, site_id: UUID, zone_version_id: UUID) -> ZoneVersion | None:
        return self.repo.find_zone_version(site_id, zone_version_id)

    def orders_for_occurrences(self, site_id: UUID, occurrence_ids: list[UUID]) -> list[Order]:
        return self.repo.list_orders_for_occurrences(site_id, occurrence_ids)

    # ----- 01.04 -----
    def _item(self, site_id: UUID, order_id: UUID, item_id: UUID) -> Item:
        item = self.repo.get_item_for_update(site_id, order_id, item_id)
        if item is None:
            raise CleaningNotFoundError("không tìm thấy phần việc")
        return item

    def update_progress(self, site_id: UUID, order_id: UUID, item_id: UUID, actor_id: UUID,
                        expected_ver: int, progress: Decimal) -> Item:
        with self._transaction():
            order = self.repo.get_order_for_update(site_id, order_id)
            if order is None:
                raise CleaningNotFoundError("không tìm thấy phiếu")
            if actor_id not in order.assignees:
                raise CleaningForbiddenError("chỉ người được giao mới cập nhật tiến độ phiếu này")
            if order.state not in (OrderState.ASSIGNED, OrderState.IN_PROGRESS, OrderState.REWORK):
                raise CleaningRuleError("phiếu không ở trạng thái cho phép cập nhật")
            item = apply_progress(self._item(site_id, order_id, item_id), expected_ver, progress)
            item = replace(item, rework_open=False) if item.rework_open else item
            self.repo.put_item(site_id, item)
            state = transition(order.state, OrderState.IN_PROGRESS) if order.state != OrderState.IN_PROGRESS else order.state
            self.repo.put_order(site_id, replace(order, state=state, workers=order.workers | {actor_id}, ver=order.ver + 1))
            return item

    def add_evidence(self, site_id: UUID, order_id: UUID, item_id: UUID, actor_id: UUID) -> Item:
        with self._transaction():
            order = self.repo.get_order_for_update(site_id, order_id)
            if order is None:
                raise CleaningNotFoundError("không tìm thấy phiếu")
            if actor_id not in order.assignees:
                raise CleaningForbiddenError("chỉ người được giao mới thêm ảnh bằng chứng")
            if order.state not in (OrderState.ASSIGNED, OrderState.IN_PROGRESS, OrderState.REWORK):
                raise CleaningRuleError("phiếu không ở trạng thái cho phép thêm ảnh bằng chứng")
            item = self._item(site_id, order_id, item_id)
            item = replace(item, evidence_count=item.evidence_count + 1)
            self.repo.put_item(site_id, item)
            self.repo.put_order(site_id, replace(order, workers=order.workers | {actor_id}, ver=order.ver + 1))
            return item

    def progress(self, site_id: UUID, order_id: UUID) -> Decimal:
        self._order(site_id, order_id)
        return order_progress(self.repo.list_items(site_id, order_id))

    def request_inspection(self, site_id: UUID, order_id: UUID, actor_id: UUID) -> Order:
        with self._transaction():
            order = self.repo.get_order_for_update(site_id, order_id)
            if order is None:
                raise CleaningNotFoundError("không tìm thấy phiếu")
            if actor_id not in order.assignees:
                raise CleaningForbiddenError("chỉ người được giao mới đề nghị kiểm tra")
            can_request_inspection(self.repo.list_items(site_id, order_id), order.required_evidence)
            order = replace(order, state=transition(order.state, OrderState.AWAITING_INSPECTION), ver=order.ver + 1)
            self.repo.put_order(site_id, order)
            return order

    def inspect(self, site_id: UUID, order_id: UUID, inspector_id: UUID, accepted: bool,
                rework_item_ids: frozenset[UUID] = frozenset()) -> Order:
        with self._transaction():
            order = self.repo.get_order_for_update(site_id, order_id)
            if order is None:
                raise CleaningNotFoundError("không tìm thấy phiếu")
            check_independent_inspection(inspector_id, order.assignees | order.workers | {order.created_by})
            items = {i.id: i for i in self.repo.list_items(site_id, order_id)}
            if accepted:
                can_request_inspection(list(items.values()), order.required_evidence)
            else:
                if not rework_item_ids:
                    raise CleaningRuleError("cần chỉ ra phần việc phải làm lại")
                if not rework_item_ids <= items.keys():
                    raise CleaningNotFoundError("phần việc làm lại không thuộc phiếu")
            new_state = transition(order.state, OrderState.CLOSED if accepted else OrderState.REWORK)
            for iid in sorted(rework_item_ids if not accepted else (), key=str):
                self.repo.get_item_for_update(site_id, order_id, iid)
                self.repo.put_item(site_id, replace(items[iid], rework_open=True, progress=Decimal(0),
                                                     ver=items[iid].ver + 1))
            order = replace(order, state=new_state, inspection_id=uuid4(), inspected_by=inspector_id, ver=order.ver + 1)
            self.repo.put_order(site_id, order)
            return order

    # ----- 01.05 -----
    def handover_summary(self, site_id: UUID) -> dict[str, list[Order]]:
        groups: dict[str, list[Order]] = {"unassigned": [], "in_progress": [], "awaiting_inspection": []}
        for order in self.repo.list_orders(site_id):
            group = handover_group(order.state, bool(order.assignees))
            if group:
                groups[group].append(order)
        return groups

    def propose_handover(self, site_id: UUID, order_id: UUID, receiver_id: UUID | None,
                         receiver_eligible: bool) -> tuple[Order, bool]:
        """QL đề xuất bàn giao. Trả (phiếu, đã ghi nhận đề xuất). Chỉ khi người nhận xác nhận mới đổi người phụ trách;
        chưa có người nhận hợp lệ thì giữ người cũ (router báo quản lý)."""
        with self._transaction():
            order = self.repo.get_order_for_update(site_id, order_id)
            if order is None:
                raise CleaningNotFoundError("không tìm thấy phiếu")
            if handover_group(order.state, bool(order.assignees)) is None:
                raise CleaningRuleError("phiếu ở trạng thái này không bàn giao")
            members = frozenset({receiver_id}) if receiver_eligible and receiver_id else frozenset()
            if not decide_handover(receiver_id, members).accepted:
                return order, False
            order = replace(order, pending_receiver=receiver_id, ver=order.ver + 1)
            self.repo.put_order(site_id, order)
            return order, True

    def accept_handover(self, site_id: UUID, order_id: UUID, actor_id: UUID) -> Order:
        with self._transaction():
            order = self.repo.get_order_for_update(site_id, order_id)
            if order is None:
                raise CleaningNotFoundError("không tìm thấy phiếu")
            if order.pending_receiver is None or order.pending_receiver != actor_id:
                raise CleaningForbiddenError("không có bàn giao nào chờ bạn xác nhận")
            order = replace(order, assignees=frozenset({actor_id}), workers=order.workers | order.assignees,
                            pending_receiver=None, ver=order.ver + 1)
            self.repo.put_order(site_id, order)
            return order

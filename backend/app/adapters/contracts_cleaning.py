"""Cầu nối P05 (hợp đồng) <-> P01 (vệ sinh): chỉ đi qua service của chủ sở hữu, không chạm kho của nhau.

- CleaningZoneVersionProvider: contracts kiểm tra phiên bản vùng qua cleaning.
- CleaningSlotPublisher: occurrence đã tạo -> phiếu định kỳ (UC 05.03 -> 01.02), idempotent theo occurrence.
- CleaningOrderResultProvider: phiếu đã đóng/đã hủy -> kết quả theo occurrence cho đối soát (UC 05.04).

Giới hạn đã biết: P01 chưa đo khối lượng thực tế từng phiếu, nên phiếu ĐÃ ĐÓNG (đã qua kiểm tra độc lập) được coi là
đạt toàn bộ định mức của occurrence (hợp đồng sẽ chặn trên qty); xem docs/FOLLOWUPS.md.
"""
from collections.abc import Callable, Sequence
from decimal import Decimal
from uuid import UUID

from app.modules.cleaning.domain import OrderState, SlotSpec
from app.modules.cleaning.service import CleaningService
from app.modules.contracts.domain import Occurrence, OccurrenceOrderResult, ZoneVersionRef


class CleaningZoneVersionProvider:
    def __init__(self, cleaning: CleaningService) -> None:
        self._cleaning = cleaning

    def get_zone_version(self, site_id: UUID, zone_version_id: UUID) -> ZoneVersionRef | None:
        version = self._cleaning.zone_version(site_id, zone_version_id)
        if version is None:
            return None
        return ZoneVersionRef(version.id, version.site_id, version.valid_from, version.valid_to)


class CleaningSlotPublisher:
    """zone_version_of: occurrence -> zone_version_id (tra từ nghĩa vụ); system_actor: tài khoản hệ thống tạo phiếu."""

    def __init__(self, cleaning: CleaningService, zone_version_of: Callable[[UUID, Occurrence], UUID],
                 system_actor: UUID) -> None:
        self._cleaning = cleaning
        self._zone_version_of = zone_version_of
        self._actor = system_actor

    def publish(self, *, site_id: UUID, occurrences: Sequence[Occurrence]) -> None:
        created: list[UUID] = []
        try:
            for occurrence in occurrences:
                zone_version_id = self._zone_version_of(site_id, occurrence)
                if self._cleaning.zone_version(site_id, zone_version_id) is None:
                    raise LookupError("zone version not found at site")
                order, is_new = self._cleaning.ensure_order_for_occurrence(
                    site_id, zone_version_id, occurrence.id,
                    SlotSpec(occurrence.slot_at, occurrence.due_at), self._actor)
                if is_new:
                    created.append(order.id)
        except Exception:
            # Tất cả-hoặc-không: hoàn tác các phiếu vừa tạo trong lần công bố này rồi báo lỗi để contracts thu hồi lịch.
            for order_id in created:
                self._cleaning.discard_unstarted_occurrence_order(site_id, order_id)
            raise


class CleaningOrderResultProvider:
    def __init__(self, cleaning: CleaningService, qty_of: Callable[[UUID, UUID], Decimal]) -> None:
        self._cleaning = cleaning
        self._qty_of = qty_of  # (site_id, occurrence_id) -> định mức của occurrence

    def results_for_occurrences(self, *, site_id: UUID, occurrence_ids: Sequence[UUID]) -> list[OccurrenceOrderResult]:
        results: list[OccurrenceOrderResult] = []
        for order in self._cleaning.orders_for_occurrences(site_id, list(occurrence_ids)):
            if order.state == OrderState.CLOSED:
                results.append(OccurrenceOrderResult(order.occurrence_id, order.id, order.inspection_id,
                                                     self._qty_of(site_id, order.occurrence_id), accepted=True))
            elif order.state == OrderState.CANCELLED:
                results.append(OccurrenceOrderResult(order.occurrence_id, order.id, None, Decimal(0),
                                                     accepted=False, cancelled=True))
        return results

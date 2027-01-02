"""Use-case orchestration for contract records, terms and obligations."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Callable, Protocol, Sequence
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from app.modules.cleaning.domain import Cadence, expand_cadence

from .domain import (
    Confirmation, Contract, ContractsDependencyUnavailable, ContractsNotFoundError,
    ContractsRuleError, Customer, Obligation, ObligationState, Occurrence, OccurrenceState,
    OccurrenceOrderResult, SchedulePreview, Settlement, SettlementLine, SettlementState,
    SettlementView, Term, TermState, ZoneVersionRef, validate_contract_dates, validate_obligation,
    validate_term_approval, validate_term_window,
)
from .repository import ContractsRepository


class ZoneVersionProvider(Protocol):
    def get_zone_version(self, site_id: UUID, zone_version_id: UUID) -> ZoneVersionRef | None: ...


class SlotPublisher(Protocol):
    """Publishes checked occurrences to the cleaning owner (UC 01.02)."""

    def publish(self, *, site_id: UUID, occurrences: Sequence[Occurrence]) -> None: ...


class OrderResultProvider(Protocol):
    """Returns order/inspection results keyed by occurrence, never raw robot runs."""

    def results_for_occurrences(
        self, *, site_id: UUID, occurrence_ids: Sequence[UUID],
    ) -> Sequence[OccurrenceOrderResult]: ...


class ContractsService:
    def __init__(
        self,
        repository: ContractsRepository,
        *,
        site_timezone: Callable[[UUID], str] | None = None,
        zone_version_provider: ZoneVersionProvider | None = None,
        slot_publisher: SlotPublisher | None = None,
        order_result_provider: OrderResultProvider | None = None,
    ) -> None:
        self.repository = repository
        self.site_timezone = site_timezone
        self.zone_version_provider = zone_version_provider
        self.slot_publisher = slot_publisher
        self.order_result_provider = order_result_provider

    def create_customer(self, *, org_id: UUID, code: str, name: str) -> Customer:
        code, name = code.strip(), name.strip()
        if not code or not name:
            raise ContractsRuleError("mã và tên khách hàng là bắt buộc")
        with self.repository.atomic():
            if self.repository.get_customer_by_code(org_id, code):
                raise ContractsRuleError("mã khách hàng đã tồn tại trong tổ chức")
            customer = Customer(uuid4(), org_id, code, name)
            self.repository.put_customer(org_id, customer)
            return customer

    def get_customer(self, org_id: UUID, customer_id: UUID) -> Customer:
        customer = self.repository.get_customer(org_id, customer_id)
        if customer is None:
            raise ContractsNotFoundError("không tìm thấy khách hàng")
        return customer

    def list_customers(self, org_id: UUID, *, customer_ids: set[UUID] | None = None) -> list[Customer]:
        customers = self.repository.list_customers(org_id)
        if customer_ids is None:
            return customers
        return [customer for customer in customers if customer.id in customer_ids]

    def create_contract(
        self, *, org_id: UUID, customer_id: UUID, code: str, start: date, end: date, site_ids: frozenset[UUID],
    ) -> Contract:
        code = code.strip()
        validate_contract_dates(start, end)
        if not code or not site_ids:
            raise ContractsRuleError("mã hợp đồng và ít nhất một cơ sở là bắt buộc")
        with self.repository.atomic():
            customer = self.get_customer(org_id, customer_id)
            self.repository.lock_customer(org_id, customer_id)
            if any(self.repository.get_contract_by_code(org_id, site_id, customer_id, code)
                   for site_id in sorted(site_ids, key=str)):
                raise ContractsRuleError("mã hợp đồng đã tồn tại với khách hàng")
            contract = Contract(uuid4(), customer.id, code, start, end, "active", site_ids)
            self.repository.put_contract(org_id, contract)
            return contract

    def get_contract(self, site_id: UUID, contract_id: UUID) -> Contract:
        contract = self.repository.get_contract(site_id, contract_id)
        if contract is None:
            raise ContractsNotFoundError("không tìm thấy hợp đồng")
        return contract

    def list_contracts(self, *, org_id: UUID, site_id: UUID) -> list[Contract]:
        customer_ids = {customer.id for customer in self.repository.list_customers(org_id)}
        return sorted(
            (contract for contract in self.repository.list_contracts(org_id, site_id)
             if contract.customer_id in customer_ids),
            key=lambda contract: contract.code,
        )

    def add_term(
        self, *, site_id: UUID, contract_id: UUID, file_id: UUID, valid_from: datetime,
        valid_to: datetime | None, maker_id: UUID,
    ) -> Term:
        with self.repository.atomic():
            self.repository.lock_contract_terms(site_id, contract_id)
            contract = self.get_contract(site_id, contract_id)
            terms = self.repository.list_terms(site_id, contract_id)
            term = Term(uuid4(), contract_id, max((row.revision for row in terms), default=0) + 1,
                        valid_from, valid_to, file_id, TermState.DRAFT, maker_id)
            validate_term_window(contract, term)
            self.repository.put_term(site_id, term)
            return term

    def approve_term(self, *, site_id: UUID, contract_id: UUID, term_id: UUID, approver_id: UUID) -> Term:
        with self.repository.atomic():
            self.repository.lock_contract_terms(site_id, contract_id)
            contract = self.get_contract(site_id, contract_id)
            term = self.repository.get_term_for_update(site_id, term_id)
            if term is None or term.contract_id != contract_id:
                raise ContractsNotFoundError("không tìm thấy phụ lục của hợp đồng")
            if approver_id == term.maker_id:
                raise ContractsRuleError("người lập phụ lục không được tự duyệt")
            validate_term_window(contract, term)
            validate_term_approval(term, self.repository.list_terms(site_id, contract_id))
            approved = replace(term, state=TermState.APPROVED, approved_by_id=approver_id)
            self.repository.put_term(site_id, approved)
            return approved

    def list_terms(self, site_id: UUID, contract_id: UUID) -> list[Term]:
        self.get_contract(site_id, contract_id)
        return self.repository.list_terms(site_id, contract_id)

    def get_term(self, site_id: UUID, term_id: UUID) -> Term:
        term = self.repository.get_term(site_id, term_id)
        if term is None:
            raise ContractsNotFoundError("không tìm thấy phụ lục")
        return term

    def term_at(self, site_id: UUID, contract_id: UUID, at: datetime) -> Term | None:
        from .domain import term_at

        contract = self.get_contract(site_id, contract_id)
        return term_at(contract, self.repository.list_terms(site_id, contract_id), at)

    def create_obligation(
        self, *, site_id: UUID, term_id: UUID, zone_version_id: UUID, service_id: UUID,
        code: str, unit: str, qty: Decimal, cadence: Cadence, criteria: dict[str, object], maker_id: UUID,
    ) -> Obligation:
        if not qty.is_finite():
            raise ContractsRuleError("định mức nghĩa vụ phải là số hữu hạn")
        term = self.repository.get_term(site_id, term_id)
        if term is None:
            raise ContractsNotFoundError("không tìm thấy phụ lục")
        contract = self.get_contract(site_id, term.contract_id)
        if self.zone_version_provider is None:
            raise ContractsDependencyUnavailable("zone version provider is not configured")
        # A term may be available at several sites, but each site's obligation
        # must resolve its zone version through that site's owner-service scope.
        zone_version = self.zone_version_provider.get_zone_version(site_id, zone_version_id)
        if zone_version is None or zone_version.site_id != site_id:
            raise ContractsNotFoundError("không tìm thấy phiên bản vùng tại cơ sở")
        if site_id not in contract.site_ids:
            raise ContractsNotFoundError("không tìm thấy hợp đồng tại cơ sở")
        obligation = Obligation(
            uuid4(), site_id, term_id, zone_version_id, service_id, code.strip(), unit.strip(),
            qty, cadence, dict(criteria), maker_id,
        )
        validate_obligation(
            obligation, term=term, zone_version=zone_version, contract=contract,
            existing=self.repository.list_obligations(site_id),
        )
        self.repository.put_obligation(site_id, obligation)
        return obligation

    def get_obligation(self, site_id: UUID, obligation_id: UUID) -> Obligation:
        obligation = self.repository.get_obligation(site_id, obligation_id)
        if obligation is None:
            raise ContractsNotFoundError("không tìm thấy nghĩa vụ tại cơ sở")
        return obligation

    def list_obligations(self, site_id: UUID) -> list[Obligation]:
        return self.repository.list_obligations(site_id)

    def approve_obligation(self, *, site_id: UUID, obligation_id: UUID, reviewer_id: UUID) -> Obligation:
        with self.repository.atomic():
            obligation = self.repository.get_obligation_for_update(site_id, obligation_id)
            if obligation is None:
                raise ContractsNotFoundError("không tìm thấy nghĩa vụ tại cơ sở")
            if obligation.state is not ObligationState.DRAFT:
                raise ContractsRuleError("nghĩa vụ đã được quyết định")
            if obligation.maker_id is None or reviewer_id == obligation.maker_id:
                raise ContractsRuleError("người lập không được tự duyệt nghĩa vụ")
            approved = replace(obligation, state=ObligationState.APPROVED, approved_by_id=reviewer_id)
            self.repository.put_obligation(site_id, approved)
            return approved

    def preview_occurrences(
        self, *, site_id: UUID, contract_id: UUID, first_day: date, last_day: date,
        now: datetime,
    ) -> SchedulePreview:
        if last_day < first_day:
            raise ContractsRuleError("kỳ sinh lịch: ngày kết thúc trước ngày bắt đầu")
        if (last_day - first_day).days + 1 > 366:
            raise ContractsRuleError("kỳ sinh lịch không được vượt quá 366 ngày")
        if now.tzinfo is None or now.utcoffset() is None:
            raise ContractsDependencyUnavailable("server time must include timezone information")
        if self.site_timezone is None:
            raise ContractsDependencyUnavailable("site timezone provider is not configured")
        contract = self._contract_at_site(contract_id, site_id)
        try:
            tz_name = self.site_timezone(site_id)
            zone = ZoneInfo(tz_name)
        except Exception as exc:
            raise ContractsDependencyUnavailable("site timezone is invalid or unavailable") from exc
        period_start = datetime.combine(first_day, datetime.min.time(), zone).astimezone(timezone.utc)
        period_end = datetime.combine(last_day + timedelta(days=1), datetime.min.time(), zone).astimezone(timezone.utc)
        terms = self.repository.list_terms(site_id, contract.id)
        eligible = [row for row in self.repository.list_obligations(site_id)
                    if row.state is ObligationState.APPROVED
                    and (term := next((item for item in terms if item.id == row.term_id), None)) is not None
                    and term.state is TermState.APPROVED]
        candidates: list[Occurrence] = []
        for obligation in eligible:
            term = next(item for item in terms if item.id == obligation.term_id)
            for slot in expand_cadence(obligation.cadence, first_day, last_day, tz_name):
                start = slot.start_at.astimezone(timezone.utc)
                due = slot.due_at.astimezone(timezone.utc)
                if start < period_start or start >= period_end:
                    continue
                if start < term.valid_from or (term.valid_to is not None and start >= term.valid_to):
                    continue
                candidates.append(Occurrence(
                    uuid4(), site_id, obligation.id, start, due, obligation.qty, OccurrenceState.PLANNED,
                ))

        old = self.repository.list_occurrences(site_id, contract.id)
        by_key = {(row.obligation_id, row.slot_at): row for row in old}
        created_rows: list[Occurrence] = []
        existing_count = 0
        needs_change_ids: set[UUID] = set()
        conflicts: list[str] = []
        for candidate in candidates:
            current = by_key.get((candidate.obligation_id, candidate.slot_at))
            if current is None:
                created_rows.append(candidate)
            else:
                existing_count += 1
                if current.due_at != candidate.due_at or current.qty != candidate.qty:
                    needs_change_ids.add(current.id)
                    if current.state is not OccurrenceState.PLANNED:
                        conflicts.append(f"occurrence {current.id} đã thay đổi trạng thái")

        # A new approved term can make future planned entries for the same service
        # series obsolete. Keep those entries intact and surface them for an explicit adjustment.
        obligations_by_id = {row.id: row for row in eligible}
        for candidate in candidates:
            current_obligation = obligations_by_id[candidate.obligation_id]
            replacement_slot_times = {
                row.slot_at for row in candidates if row.obligation_id == current_obligation.id
            }
            for prior in eligible:
                if prior.id == current_obligation.id or not (
                    prior.site_id == current_obligation.site_id
                    and prior.zone_version_id == current_obligation.zone_version_id
                    and prior.service_id == current_obligation.service_id
                    and prior.code == current_obligation.code and prior.unit == current_obligation.unit
                ):
                    continue
                for occurrence in old:
                    if occurrence.obligation_id != prior.id or occurrence.slot_at < now:
                        continue
                    if period_start <= occurrence.slot_at < period_end and occurrence.slot_at not in replacement_slot_times:
                        needs_change_ids.add(occurrence.id)

        proposed = created_rows
        for index, left in enumerate(proposed):
            left_obligation = obligations_by_id[left.obligation_id]
            for right in proposed[index + 1:]:
                right_obligation = obligations_by_id[right.obligation_id]
                if (left_obligation.zone_version_id == right_obligation.zone_version_id
                        and left.slot_at < right.due_at and right.slot_at < left.due_at):
                    conflicts.append(f"lịch chồng nhau trong vùng {left_obligation.zone_version_id}")
            for existing_occurrence in old:
                if existing_occurrence.obligation_id == left.obligation_id:
                    continue
                existing_obligation = obligations_by_id.get(existing_occurrence.obligation_id)
                if existing_obligation is None:
                    existing_obligation = self.repository.get_obligation(site_id, existing_occurrence.obligation_id)
                if (existing_obligation is not None
                        and existing_obligation.zone_version_id == left_obligation.zone_version_id
                        and left.slot_at < existing_occurrence.due_at
                        and existing_occurrence.slot_at < left.due_at):
                    conflicts.append(f"lịch chồng với occurrence {existing_occurrence.id}")
        return SchedulePreview(
            created=len(created_rows), existing=existing_count, needs_change=len(needs_change_ids),
            conflicts=tuple(dict.fromkeys(conflicts)), occurrences=tuple(created_rows),
            obsolete_occurrence_ids=tuple(sorted(needs_change_ids, key=str)),
        )

    def create_occurrences(
        self, *, site_id: UUID, contract_id: UUID, first_day: date, last_day: date,
        now: datetime,
    ) -> SchedulePreview:
        if self.slot_publisher is None:
            raise ContractsDependencyUnavailable("slot publisher is not configured")
        with self.repository.atomic():
            preview = self.preview_occurrences(
                site_id=site_id, contract_id=contract_id, first_day=first_day, last_day=last_day, now=now,
            )
            if preview.conflicts:
                raise ContractsRuleError("lịch có xung đột; cần xử lý trước khi xác nhận")
            if any(
                row.state is SettlementState.CONFIRMED
                and row.period_start <= last_day and first_day <= row.period_end
                for row in self.repository.list_settlements(site_id, contract_id)
            ):
                raise ContractsRuleError("không thể sinh thêm occurrence cho kỳ đối soát đã chốt")

            created: list[Occurrence] = []
            for occurrence in preview.occurrences:
                if self.repository.put_occurrence(site_id, occurrence):
                    created.append(occurrence)
            if created:
                try:
                    self.slot_publisher.publish(site_id=site_id, occurrences=created)
                except Exception as exc:
                    for occurrence in created:
                        self.repository.delete_occurrence(site_id, occurrence.id)
                    raise ContractsDependencyUnavailable("slot publisher failed") from exc
            for occurrence_id in preview.obsolete_occurrence_ids:
                current = self.repository.get_occurrence(site_id, occurrence_id)
                if current is not None and current.state is OccurrenceState.PLANNED:
                    self.repository.replace_occurrence(
                        site_id, replace(current, state=OccurrenceState.ADJUSTMENT_REQUIRED),
                    )
            return replace(
                preview, created=len(created), existing=preview.existing + len(preview.occurrences) - len(created),
                occurrences=tuple(created),
            )

    def _contract_at_site(self, contract_id: UUID, site_id: UUID) -> Contract:
        contract = self.get_contract(site_id, contract_id)
        if site_id not in contract.site_ids:
            raise ContractsNotFoundError("không tìm thấy hợp đồng tại cơ sở")
        return contract

    def create_settlement(
        self, *, site_id: UUID, contract_id: UUID, period_start: date, period_end: date,
        maker_id: UUID,
    ) -> SettlementView:
        if period_end < period_start:
            raise ContractsRuleError("kỳ đối soát phải có ngày kết thúc bằng hoặc sau ngày bắt đầu")
        contract = self._contract_at_site(contract_id, site_id)
        if period_start < contract.start or period_end > contract.end:
            raise ContractsRuleError("kỳ đối soát phải nằm trong thời hạn hợp đồng")
        if self.site_timezone is None:
            raise ContractsDependencyUnavailable("site timezone provider is not configured")
        if self.order_result_provider is None:
            raise ContractsDependencyUnavailable("order result provider is not configured")
        try:
            zone = ZoneInfo(self.site_timezone(site_id))
        except Exception as exc:
            raise ContractsDependencyUnavailable("site timezone is invalid or unavailable") from exc
        period_from = datetime.combine(period_start, datetime.min.time(), zone).astimezone(timezone.utc)
        period_to = datetime.combine(period_end + timedelta(days=1), datetime.min.time(), zone).astimezone(timezone.utc)
        with self.repository.atomic():
            self.repository.lock_settlement_contract(site_id, contract.id)
            existing = [row for row in self.repository.list_settlements(site_id, contract.id)
                        if row.state is not SettlementState.SUPERSEDED
                        and row.period_start <= period_end and period_start <= row.period_end]
            if existing:
                raise ContractsRuleError("kỳ đối soát giao với kỳ đã có; dùng mở lại để tạo phiên bản mới")
            occurrences = [row for row in self.repository.list_occurrences(site_id, contract.id)
                           if period_from <= row.slot_at < period_to]
            occurrence_ids = [row.id for row in occurrences]
            try:
                results = self.order_result_provider.results_for_occurrences(
                    site_id=site_id, occurrence_ids=occurrence_ids,
                ) if occurrence_ids else ()
            except Exception as exc:
                raise ContractsDependencyUnavailable("order result provider failed") from exc
            by_occurrence: dict[UUID, list[OccurrenceOrderResult]] = {}
            valid_ids = set(occurrence_ids)
            for result in results:
                if not result.accepted_qty.is_finite():
                    raise ContractsRuleError("kết quả phiếu có khối lượng không hữu hạn")
                if result.occurrence_id in valid_ids:
                    by_occurrence.setdefault(result.occurrence_id, []).append(result)

            settlement = Settlement(
                uuid4(), site_id, contract.id, period_start, period_end, 1,
                SettlementState.DRAFT, maker_id,
            )
            lines: list[SettlementLine] = []
            obligation_by_id = {row.id: row for row in self.repository.list_obligations(site_id)}
            for occurrence in occurrences:
                obligation = obligation_by_id.get(occurrence.obligation_id)
                if obligation is None:
                    raise ContractsRuleError("lần đến hạn không còn nghĩa vụ tham chiếu")
                successful = [item for item in by_occurrence.get(occurrence.id, ())
                              if item.accepted and not item.cancelled]
                if any(item.accepted_qty < 0 for item in successful):
                    raise ContractsRuleError("kết quả phiếu có khối lượng âm")
                accepted = min(occurrence.qty, max((item.accepted_qty for item in successful), default=Decimal("0")))
                selected = max(successful, key=lambda item: item.accepted_qty, default=None)
                basis: dict[str, object] = {
                    "obligation_id": str(obligation.id),
                    "order_ids": sorted({str(item.order_id) for item in by_occurrence.get(occurrence.id, ())}),
                    "inspection_ids": sorted({str(item.inspection_id) for item in by_occurrence.get(occurrence.id, ())
                                               if item.inspection_id is not None}),
                    "accepted_order_id": str(selected.order_id) if selected is not None else None,
                    "accepted_inspection_id": str(selected.inspection_id)
                    if selected and selected.inspection_id else None,
                }
                lines.append(SettlementLine(
                    uuid4(), settlement.id, occurrence.id, occurrence.qty, accepted, obligation.unit, basis,
                    "không có kết quả phiếu đủ điều kiện" if accepted == 0 else None,
                ))
            if not self.repository.put_settlement(site_id, settlement):
                raise ContractsRuleError("kỳ đối soát đã được tạo đồng thời; hãy tải lại dữ liệu")
            self.repository.put_settlement_lines(site_id, settlement.id, lines)
            return SettlementView(settlement, tuple(lines))

    def get_settlement_view(
        self, *, site_id: UUID, settlement_id: UUID, for_update: bool = False,
    ) -> SettlementView:
        getter = self.repository.get_settlement_for_update if for_update else self.repository.get_settlement
        settlement = getter(site_id, settlement_id)
        if settlement is None:
            raise ContractsNotFoundError("không tìm thấy kỳ đối soát tại cơ sở")
        return SettlementView(
            settlement,
            tuple(self.repository.get_settlement_lines(site_id, settlement.id)),
            tuple(self.repository.list_confirmations(site_id, settlement.id)),
        )

    def list_settlement_views(self, *, site_id: UUID, contract_id: UUID | None = None) -> list[SettlementView]:
        return [self.get_settlement_view(site_id=site_id, settlement_id=row.id)
                for row in self.repository.list_settlements(site_id, contract_id)]

    def update_settlement_lines(
        self, *, site_id: UUID, settlement_id: UUID,
        updates: Sequence[tuple[UUID, Decimal, str | None]],
        edited_by_id: UUID,
    ) -> SettlementView:
        with self.repository.atomic():
            view = self.get_settlement_view(site_id=site_id, settlement_id=settlement_id, for_update=True)
            settlement = view.settlement
            if settlement.state is not SettlementState.DRAFT:
                raise ContractsRuleError("bản đối soát đã khóa, không thể sửa trực tiếp")
            if len({row[0] for row in updates}) != len(updates):
                raise ContractsRuleError("mỗi occurrence chỉ được cập nhật một lần")
            by_occurrence = {line.occurrence_id: line for line in view.lines}
            revised: list[SettlementLine] = []
            for occurrence_id, accepted_qty, reason in updates:
                line = by_occurrence.get(occurrence_id)
                if line is None:
                    raise ContractsRuleError("dòng cập nhật không thuộc kỳ đối soát")
                if not accepted_qty.is_finite():
                    raise ContractsRuleError("khối lượng được chấp nhận phải là số hữu hạn")
                if accepted_qty < 0 or accepted_qty > line.due_qty:
                    raise ContractsRuleError("khối lượng được chấp nhận phải trong 0..đến hạn")
                clean_reason = reason.strip() if reason and reason.strip() else None
                if accepted_qty < line.due_qty and clean_reason is None:
                    raise ContractsRuleError("khối lượng thấp hơn mức đến hạn phải có lý do")
                revised.append(replace(line, accepted_qty=accepted_qty, reason=clean_reason))
            revised_by_id = {line.occurrence_id: line for line in revised}
            lines = [revised_by_id.get(line.occurrence_id, line) for line in view.lines]
            edited = replace(settlement, last_edited_by_id=edited_by_id)
            if not self.repository.put_settlement(
                site_id, edited, expected_state=SettlementState.DRAFT, expected_revision=settlement.revision,
            ):
                raise ContractsRuleError("kỳ đối soát đã thay đổi; hãy tải lại dữ liệu")
            self.repository.put_settlement_lines(site_id, settlement.id, lines)
            return SettlementView(edited, tuple(lines), view.confirmations)

    def submit_settlement(
        self, *, site_id: UUID, settlement_id: UUID, submitted_by_id: UUID,
    ) -> SettlementView:
        with self.repository.atomic():
            view = self.get_settlement_view(site_id=site_id, settlement_id=settlement_id, for_update=True)
            if view.settlement.state is not SettlementState.DRAFT:
                raise ContractsRuleError("chỉ bản nháp mới được trình xác nhận")
            if not view.lines:
                raise ContractsRuleError("không thể trình kỳ đối soát không có dòng nghĩa vụ")
            if any(line.accepted_qty > line.due_qty for line in view.lines):
                raise ContractsRuleError("khối lượng được chấp nhận vượt mức đến hạn")
            if any(line.accepted_qty < line.due_qty and not (line.reason and line.reason.strip())
                   for line in view.lines):
                raise ContractsRuleError("khối lượng thấp hơn mức đến hạn phải có lý do")
            submitted = replace(
                view.settlement, state=SettlementState.SUBMITTED, submitted_by_id=submitted_by_id,
            )
            if not self.repository.put_settlement(
                site_id, submitted, expected_state=SettlementState.DRAFT, expected_revision=view.settlement.revision,
            ):
                raise ContractsRuleError("kỳ đối soát đã thay đổi; hãy tải lại dữ liệu")
            return SettlementView(submitted, view.lines, view.confirmations)

    def confirm_settlement(
        self, *, site_id: UUID, settlement_id: UUID, side: str, actor_id: UUID,
        decision: str, now: datetime, reason: str | None = None,
    ) -> SettlementView:
        with self.repository.atomic():
            if side not in {"customer", "provider"} or decision not in {"confirm", "return"}:
                raise ContractsRuleError("bên xác nhận hoặc quyết định không hợp lệ")
            if decision == "return" and not (reason and reason.strip()):
                raise ContractsRuleError("trả lại đối soát phải có lý do")
            view = self.get_settlement_view(site_id=site_id, settlement_id=settlement_id, for_update=True)
            settlement = view.settlement
            if settlement.state is not SettlementState.SUBMITTED:
                raise ContractsRuleError("chỉ kỳ đã trình mới được xác nhận")
            if actor_id in {
                settlement.maker_id, settlement.submitted_by_id,
                settlement.reopened_by_id, settlement.last_edited_by_id,
            }:
                raise ContractsRuleError("người trình không được tự xác nhận")
            if any(row.actor_id == actor_id and row.side != side for row in view.confirmations):
                raise ContractsRuleError("một người không xác nhận thay cả hai bên")
            if self.repository.get_confirmation(site_id, settlement.id, side) is not None:
                raise ContractsRuleError("bên này đã phản hồi phiên bản đối soát")
            confirmation = Confirmation(
                uuid4(), settlement.id, side, actor_id, settlement.revision, decision, now,
                reason.strip() if reason else None,
            )
            if not self.repository.put_confirmation(site_id, confirmation):
                raise ContractsRuleError("bên này đã phản hồi phiên bản đối soát")
            confirmations = tuple(self.repository.list_confirmations(site_id, settlement.id))
            updated = settlement
            if decision == "return":
                updated = replace(settlement, state=SettlementState.RETURNED)
            elif len(confirmations) == 2 and all(
                row.decision == "confirm" and row.revision == settlement.revision for row in confirmations
            ):
                updated = replace(settlement, state=SettlementState.CONFIRMED)
            if updated is settlement:
                # The no-transition confirmation still participates in CAS so it
                # serializes against reopen on repositories with row-level locking.
                updated = replace(settlement)
            if not self.repository.put_settlement(
                site_id, updated, expected_state=SettlementState.SUBMITTED, expected_revision=settlement.revision,
            ):
                raise ContractsRuleError("kỳ đối soát đã thay đổi; hãy tải lại dữ liệu")
            return SettlementView(updated, view.lines, confirmations)

    def reopen_settlement(
        self, *, site_id: UUID, settlement_id: UUID, reviewer_id: UUID, reason: str,
    ) -> SettlementView:
        with self.repository.atomic():
            if not reason.strip():
                raise ContractsRuleError("mở lại kỳ phải có lý do")
            previous_view = self.get_settlement_view(site_id=site_id, settlement_id=settlement_id, for_update=True)
            previous = previous_view.settlement
            if previous.state not in {SettlementState.SUBMITTED, SettlementState.RETURNED, SettlementState.CONFIRMED}:
                raise ContractsRuleError("chỉ kỳ đã trình hoặc đã chốt mới được mở lại")
            siblings = self.repository.list_settlements(site_id, previous.contract_id)
            if any(row.previous_id == previous.id for row in siblings):
                raise ContractsRuleError("kỳ này đã có phiên bản thay thế")
            new_revision = max(
                (row.revision for row in siblings if row.period_start == previous.period_start
                 and row.period_end == previous.period_end), default=previous.revision,
            ) + 1
            superseded = replace(previous, state=SettlementState.SUPERSEDED)
            reopened = Settlement(
                id=uuid4(), site_id=previous.site_id, contract_id=previous.contract_id,
                period_start=previous.period_start, period_end=previous.period_end,
                revision=new_revision, state=SettlementState.DRAFT, maker_id=previous.maker_id,
                previous_id=previous.id, reopened_by_id=reviewer_id, reopen_reason=reason.strip(),
            )
            copied = [replace(line, id=uuid4(), settlement_id=reopened.id) for line in previous_view.lines]
            if not self.repository.put_settlement(
                site_id, superseded, expected_state=previous.state, expected_revision=previous.revision,
            ):
                raise ContractsRuleError("kỳ đối soát đã thay đổi; hãy tải lại dữ liệu")
            if not self.repository.put_settlement(site_id, reopened):
                raise ContractsRuleError("không tạo được phiên bản đối soát mới")
            self.repository.put_settlement_lines(site_id, reopened.id, copied)
            return SettlementView(reopened, tuple(copied))

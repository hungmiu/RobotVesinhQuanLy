"""Domain objects and rules for service contracts (UC 05.01–05.05)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Iterable
from uuid import UUID

from app.modules.cleaning.domain import Cadence


class ContractsRuleError(ValueError):
    """A business rule prevents the requested contract operation."""


class ContractsNotFoundError(LookupError):
    """The resource is absent or outside the requested site."""


class ContractsDependencyUnavailable(RuntimeError):
    """A required owner service/provider was not configured."""


class TermState(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"


class ObligationState(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"


class OccurrenceState(StrEnum):
    PLANNED = "planned"
    ADJUSTMENT_REQUIRED = "adjustment_required"


class SettlementState(StrEnum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    RETURNED = "returned"
    CONFIRMED = "confirmed"
    SUPERSEDED = "superseded"


@dataclass(frozen=True)
class Customer:
    id: UUID
    org_id: UUID
    code: str
    name: str


@dataclass(frozen=True)
class Contract:
    id: UUID
    customer_id: UUID
    code: str
    start: date
    end: date
    state: str = "draft"
    site_ids: frozenset[UUID] = frozenset()


@dataclass(frozen=True)
class Term:
    id: UUID
    contract_id: UUID
    revision: int
    valid_from: datetime
    valid_to: datetime | None
    file_id: UUID
    state: TermState = TermState.DRAFT
    maker_id: UUID | None = None
    approved_by_id: UUID | None = None


@dataclass(frozen=True)
class ZoneVersionRef:
    """Minimal owner-service projection used for site and validity checks."""

    id: UUID
    site_id: UUID
    valid_from: datetime
    valid_to: datetime | None = None


@dataclass(frozen=True)
class Obligation:
    id: UUID
    site_id: UUID
    term_id: UUID
    zone_version_id: UUID
    service_id: UUID
    code: str
    unit: str
    qty: Decimal
    cadence: Cadence
    criteria: dict[str, object]
    maker_id: UUID | None
    state: ObligationState = ObligationState.DRAFT
    approved_by_id: UUID | None = None


@dataclass(frozen=True)
class Occurrence:
    id: UUID
    site_id: UUID
    obligation_id: UUID
    slot_at: datetime
    due_at: datetime
    qty: Decimal
    state: OccurrenceState = OccurrenceState.PLANNED


@dataclass(frozen=True)
class OccurrenceOrderResult:
    occurrence_id: UUID
    order_id: UUID
    inspection_id: UUID | None
    accepted_qty: Decimal
    accepted: bool = True
    cancelled: bool = False


@dataclass(frozen=True)
class Settlement:
    id: UUID
    site_id: UUID
    contract_id: UUID
    period_start: date
    period_end: date
    revision: int
    state: SettlementState
    maker_id: UUID
    submitted_by_id: UUID | None = None
    previous_id: UUID | None = None
    reopened_by_id: UUID | None = None
    reopen_reason: str | None = None
    last_edited_by_id: UUID | None = None


@dataclass(frozen=True)
class SettlementLine:
    id: UUID
    settlement_id: UUID
    occurrence_id: UUID
    due_qty: Decimal
    accepted_qty: Decimal
    unit: str
    basis: dict[str, object]
    reason: str | None = None


@dataclass(frozen=True)
class Confirmation:
    id: UUID
    settlement_id: UUID
    side: str
    actor_id: UUID
    revision: int
    decision: str
    at: datetime
    reason: str | None = None


@dataclass(frozen=True)
class SchedulePreview:
    created: int
    existing: int
    needs_change: int
    conflicts: tuple[str, ...] = ()
    occurrences: tuple[Occurrence, ...] = ()
    obsolete_occurrence_ids: tuple[UUID, ...] = ()


@dataclass(frozen=True)
class SettlementView:
    settlement: Settlement
    lines: tuple[SettlementLine, ...]
    confirmations: tuple[Confirmation, ...] = ()


def _valid_interval(start: datetime, end: datetime | None) -> None:
    if start.tzinfo is None or start.utcoffset() is None:
        raise ContractsRuleError("thời điểm hiệu lực phải có múi giờ")
    if end is not None:
        if end.tzinfo is None or end.utcoffset() is None:
            raise ContractsRuleError("thời điểm kết thúc hiệu lực phải có múi giờ")
        if end <= start:
            raise ContractsRuleError("hiệu lực phải có kết thúc sau bắt đầu")


def intervals_overlap(
    a_start: datetime, a_end: datetime | None, b_start: datetime, b_end: datetime | None
) -> bool:
    far_future = datetime.max.replace(tzinfo=a_start.tzinfo)
    return a_start < (b_end or far_future) and b_start < (a_end or far_future)


def validate_contract_dates(start: date, end: date) -> None:
    if end < start:
        raise ContractsRuleError("ngày kết thúc hợp đồng phải bằng hoặc sau ngày bắt đầu")


def validate_term_window(contract: Contract, term: Term) -> None:
    _valid_interval(term.valid_from, term.valid_to)
    if term.valid_from.date() < contract.start:
        raise ContractsRuleError("phụ lục bắt đầu trước thời hạn hợp đồng")
    # Contract end is an inclusive calendar date; term ranges are half-open.
    if term.valid_to is not None and term.valid_to.date() > date.fromordinal(contract.end.toordinal() + 1):
        raise ContractsRuleError("phụ lục kết thúc sau thời hạn hợp đồng")


def term_at(contract: Contract, terms: Iterable[Term], at: datetime) -> Term | None:
    """Return the approved half-open term applying to ``at`` for this contract."""
    if at.tzinfo is None or at.utcoffset() is None:
        raise ContractsRuleError("thời điểm tra phụ lục phải có múi giờ")
    matches = [
        item for item in terms
        if item.contract_id == contract.id and item.state is TermState.APPROVED
        and item.valid_from <= at and (item.valid_to is None or at < item.valid_to)
    ]
    if len(matches) > 1:
        raise ContractsRuleError("các phụ lục đã duyệt của hợp đồng đang giao nhau")
    return matches[0] if matches else None


def validate_term_approval(term: Term, terms: Iterable[Term]) -> None:
    _valid_interval(term.valid_from, term.valid_to)
    if term.state is not TermState.DRAFT:
        raise ContractsRuleError("chỉ phụ lục nháp mới được duyệt")
    if any(
        existing.id != term.id and existing.contract_id == term.contract_id
        and existing.state is TermState.APPROVED
        and intervals_overlap(term.valid_from, term.valid_to, existing.valid_from, existing.valid_to)
        for existing in terms
    ):
        raise ContractsRuleError("hiệu lực phụ lục đã duyệt không được giao nhau")


def validate_obligation(
    obligation: Obligation, *, term: Term, zone_version: ZoneVersionRef,
    contract: Contract, existing: Iterable[Obligation],
) -> None:
    if term.state is not TermState.APPROVED:
        raise ContractsRuleError("nghĩa vụ chỉ được lập trên phụ lục đã duyệt")
    if obligation.site_id not in contract.site_ids or zone_version.site_id != obligation.site_id:
        raise ContractsRuleError("phiên bản vùng không thuộc cơ sở của hợp đồng")
    if not intervals_overlap(term.valid_from, term.valid_to, zone_version.valid_from, zone_version.valid_to):
        raise ContractsRuleError("phiên bản vùng không giao thời gian với phụ lục")
    if obligation.qty <= 0:
        raise ContractsRuleError("định mức nghĩa vụ phải lớn hơn 0")
    if not obligation.code.strip() or not obligation.unit.strip():
        raise ContractsRuleError("mã nghĩa vụ và đơn vị tính là bắt buộc")
    if any(
        current.site_id == obligation.site_id and current.term_id == obligation.term_id
        and current.code == obligation.code for current in existing
    ):
        raise ContractsRuleError("mã nghĩa vụ đã tồn tại trong phụ lục tại cơ sở này")


def expiring_contracts(contracts: Iterable[Contract], *, today: date, warning_days: int) -> list[Contract]:
    """Pure expiration warning helper; includes contracts ending today or within N days."""
    if warning_days < 0:
        raise ContractsRuleError("số ngày cảnh báo không được âm")
    last_day = date.fromordinal(today.toordinal() + warning_days)
    return sorted(
        (item for item in contracts if today <= item.end <= last_day and item.state != "closed"),
        key=lambda item: (item.end, item.code),
    )

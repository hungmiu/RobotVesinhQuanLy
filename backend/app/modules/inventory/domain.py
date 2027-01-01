"""Pure stock rules for UC 06.01–06.05.

All ledger quantities are stored in the material's base unit. A document line keeps
the factor used when it was created so later catalog changes cannot rewrite history.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from uuid import UUID, uuid4


ZERO = Decimal("0")


class InventoryRuleError(ValueError):
    """A stock operation violates a domain invariant."""


class InventoryConflictError(InventoryRuleError):
    """A stock write conflicts with an existing business record."""


class DocumentKind(StrEnum):
    RECEIPT = "receipt"
    ISSUE = "issue"
    RETURN = "return"
    ADJUSTMENT = "adjustment"
    ADJUSTMENT_IN = "adjustment_in"
    ADJUSTMENT_OUT = "adjustment_out"


class DocumentState(StrEnum):
    DRAFT = "draft"
    POSTED = "posted"


class CountState(StrEnum):
    PENDING = "pending"
    STALE = "stale"
    APPROVED = "approved"
    REJECTED = "rejected"


def _positive(value: Decimal, label: str) -> None:
    if not value.is_finite() or value <= ZERO:
        raise InventoryRuleError(f"{label} phải lớn hơn 0")


def _nonnegative(value: Decimal, label: str) -> None:
    if not value.is_finite() or value < ZERO:
        raise InventoryRuleError(f"{label} không được âm")


def _numeric_18_4(value: Decimal, label: str) -> None:
    """Reject values PostgreSQL numeric(18,4) cannot store without rounding."""
    maximum = Decimal("99999999999999.9999")
    if not value.is_finite() or abs(value) > maximum:
        raise InventoryRuleError(f"{label} vượt giới hạn numeric(18,4)")
    try:
        fits_scale = value == value.quantize(Decimal("0.0001"))
    except InvalidOperation:
        fits_scale = False
    if not fits_scale:
        raise InventoryRuleError(f"{label} không được vượt 4 chữ số thập phân")


def convert_quantity(quantity: Decimal, factor: Decimal) -> Decimal:
    """Convert pack units to base units with the factor captured on the line."""
    _positive(quantity, "số lượng")
    _positive(factor, "hệ số quy đổi")
    return quantity * factor


@dataclass(frozen=True)
class Material:
    id: UUID
    org_id: UUID
    code: str
    name: str
    base_unit: str
    compatible: frozenset[str]


@dataclass(frozen=True)
class Conversion:
    id: UUID
    material_id: UUID
    pack: str
    factor: Decimal
    valid_from: datetime
    valid_to: datetime | None = None

    def __post_init__(self) -> None:
        _positive(self.factor, "hệ số quy đổi")
        if self.valid_from.utcoffset() is None or (self.valid_to is not None and self.valid_to.utcoffset() is None):
            raise InventoryRuleError("thời điểm áp dụng quy đổi phải có múi giờ")
        if not self.pack.strip():
            raise InventoryRuleError("quy cách đóng gói không được trống")
        if self.valid_to is not None and self.valid_to <= self.valid_from:
            raise InventoryRuleError("kỳ áp dụng quy đổi không hợp lệ")


@dataclass(frozen=True)
class Lot:
    id: UUID
    material_id: UUID
    code: str
    expires_on: date | None = None


@dataclass(frozen=True)
class Warehouse:
    id: UUID
    site_id: UUID
    code: str
    name: str


@dataclass(frozen=True)
class Balance:
    site_id: UUID
    warehouse_id: UUID
    lot_id: UUID
    on_hand: Decimal = ZERO
    reserved: Decimal = ZERO
    minimum: Decimal = ZERO
    version: int = 1

    def __post_init__(self) -> None:
        _nonnegative(self.on_hand, "tồn kho")
        _nonnegative(self.reserved, "lượng giữ chỗ")
        _nonnegative(self.minimum, "mức tồn tối thiểu")
        if self.reserved > self.on_hand:
            raise InventoryRuleError("lượng giữ chỗ không được vượt tồn kho")

    @property
    def available(self) -> Decimal:
        return self.on_hand - self.reserved


@dataclass(frozen=True)
class DocumentLine:
    id: UUID
    lot_id: UUID
    quantity: Decimal
    factor: Decimal
    base_quantity: Decimal
    original_id: UUID | None = None

    def __post_init__(self) -> None:
        _positive(self.quantity, "số lượng trên dòng")
        _positive(self.factor, "hệ số quy đổi trên dòng")
        _positive(self.base_quantity, "lượng quy đổi trên dòng")
        _numeric_18_4(self.quantity, "số lượng trên dòng")
        _numeric_18_4(self.factor, "hệ số quy đổi trên dòng")
        _numeric_18_4(self.base_quantity, "lượng quy đổi trên dòng")
        if self.base_quantity != self.quantity * self.factor:
            raise InventoryRuleError("lượng quy đổi không khớp hệ số đã lưu")


@dataclass(frozen=True)
class StockDocument:
    id: UUID
    site_id: UUID
    warehouse_id: UUID
    code: str
    kind: DocumentKind
    state: DocumentState
    actor_id: UUID
    lines: tuple[DocumentLine, ...]
    recipient_id: UUID | None = None
    team_id: UUID | None = None
    robot_id: UUID | None = None
    machine_type: str | None = None
    posted_at: datetime | None = None
    transfer_id: UUID | None = None


def apply_document(
    balance: Balance,
    document: StockDocument,
    *,
    material: Material,
    lot: Lot,
    today: date,
    posted_at: datetime | None = None,
) -> tuple[Balance, StockDocument]:
    """Post one receipt/issue/return exactly once, atomically from the caller's view."""
    if document.state is DocumentState.POSTED:
        return balance, document
    if document.kind not in {DocumentKind.RECEIPT, DocumentKind.ISSUE, DocumentKind.RETURN}:
        raise InventoryRuleError("loại chứng từ không thể ghi sổ trực tiếp")
    if balance.warehouse_id != document.warehouse_id or balance.lot_id != lot.id:
        raise InventoryRuleError("kho hoặc lô không khớp chứng từ")
    if lot.material_id != material.id:
        raise InventoryRuleError("lô không thuộc mã vật tư")
    if not document.lines:
        raise InventoryRuleError("chứng từ phải có ít nhất một dòng")

    delta = ZERO
    for line in document.lines:
        if line.lot_id != lot.id:
            raise InventoryRuleError("dòng chứng từ không thuộc lô đang hạch toán")
        if document.kind in {DocumentKind.ISSUE, DocumentKind.RETURN}:
            if document.kind is DocumentKind.ISSUE and lot.expires_on is not None and lot.expires_on < today:
                raise InventoryRuleError("không thể cấp lô đã hết hạn")
            if material.compatible and document.robot_id is not None:
                if document.machine_type not in material.compatible:
                    raise InventoryRuleError("vật tư không tương thích với loại máy")
        delta += line.base_quantity

    if document.kind is DocumentKind.ISSUE:
        if delta > balance.available:
            raise InventoryRuleError("tồn khả dụng không đủ để cấp phát")
        next_balance = replace(balance, on_hand=balance.on_hand - delta, version=balance.version + 1)
    else:
        next_balance = replace(balance, on_hand=balance.on_hand + delta, version=balance.version + 1)
    next_document = replace(document, state=DocumentState.POSTED, posted_at=posted_at or datetime.now().astimezone())
    return next_balance, next_document


@dataclass(frozen=True)
class Transfer:
    id: UUID
    from_warehouse_id: UUID
    to_warehouse_id: UUID
    lot_id: UUID
    shipped: Decimal
    received: Decimal = ZERO
    state: str = "draft"
    sender_id: UUID | None = None
    sender_confirmed_by_id: UUID | None = None
    receiver_confirmed_by_id: UUID | None = None

    def __post_init__(self) -> None:
        _positive(self.shipped, "lượng điều chuyển")
        _nonnegative(self.received, "lượng đã nhận")
        if self.from_warehouse_id == self.to_warehouse_id:
            raise InventoryRuleError("hai kho điều chuyển phải khác nhau")
        if self.received > self.shipped:
            raise InventoryRuleError("lượng nhận không được vượt lượng gửi")

    @property
    def in_transit(self) -> Decimal:
        return self.shipped - self.received if self.state != "draft" else ZERO


def ship_transfer(source: Balance, transfer: Transfer) -> tuple[Balance, Transfer]:
    if transfer.state != "draft":
        return source, transfer
    if source.warehouse_id != transfer.from_warehouse_id or source.lot_id != transfer.lot_id:
        raise InventoryRuleError("kho đi hoặc lô không khớp điều chuyển")
    if transfer.shipped > source.available:
        raise InventoryRuleError("tồn khả dụng không đủ để điều chuyển")
    return (
        replace(source, on_hand=source.on_hand - transfer.shipped, version=source.version + 1),
        replace(transfer, state="in_transit"),
    )


def receive_transfer(destination: Balance, transfer: Transfer, quantity: Decimal) -> tuple[Balance, Transfer]:
    _positive(quantity, "lượng nhận")
    if transfer.state == "draft":
        raise InventoryRuleError("điều chuyển chưa được gửi")
    if destination.warehouse_id != transfer.to_warehouse_id or destination.lot_id != transfer.lot_id:
        raise InventoryRuleError("kho đến hoặc lô không khớp điều chuyển")
    if transfer.received + quantity > transfer.shipped:
        raise InventoryRuleError("lượng nhận vượt lượng đang vận chuyển")
    total_received = transfer.received + quantity
    next_state = "received" if total_received == transfer.shipped else "in_transit"
    return (
        replace(destination, on_hand=destination.on_hand + quantity, version=destination.version + 1),
        replace(transfer, received=total_received, state=next_state),
    )


@dataclass(frozen=True)
class Consumption:
    id: UUID
    issue_id: UUID
    used: Decimal | None
    held: Decimal | None
    returned: Decimal
    source: str
    recorded_by: UUID
    at: datetime
    status: str


def record_consumption(
    issue_id: UUID,
    *,
    issued: Decimal,
    returned: Decimal,
    used: Decimal | None,
    held: Decimal | None,
    source: str,
    recorded_by: UUID,
    at: datetime | None = None,
) -> Consumption:
    _positive(issued, "lượng đã cấp")
    _nonnegative(returned, "lượng đã trả")
    if used is not None:
        _nonnegative(used, "lượng đã dùng")
    if held is not None:
        _nonnegative(held, "lượng còn giữ")
    if returned > issued:
        raise InventoryRuleError("lượng trả vượt lượng đã cấp")
    status = "undetermined"
    if used is not None and held is not None:
        accounted = returned + used + held
        if accounted > issued:
            raise InventoryRuleError("tổng dùng, trả và còn giữ vượt lượng đã cấp")
        status = "verified" if accounted == issued else "discrepancy"
    return Consumption(uuid4(), issue_id, used, held, returned, source, recorded_by, at or datetime.now().astimezone(), status)


@dataclass(frozen=True)
class Count:
    id: UUID
    warehouse_id: UUID
    lot_id: UUID
    expected: Decimal
    actual: Decimal
    counted_by: UUID
    balance_version: int
    state: CountState = CountState.PENDING
    approved_by: UUID | None = None
    before: Decimal | None = None
    after: Decimal | None = None
    adjustment_id: UUID | None = None
    decision_reason: str | None = None

    def __post_init__(self) -> None:
        _nonnegative(self.expected, "tồn sổ tại thời điểm kiểm kê")
        _nonnegative(self.actual, "số đếm thực tế")
        if self.balance_version < 1:
            raise InventoryRuleError("phiên bản số dư không hợp lệ")

    @property
    def difference(self) -> Decimal:
        return self.actual - self.expected


def approve_count(
    balance: Balance, count: Count, reviewer_id: UUID, *, approve: bool = True, reason: str | None = None
) -> tuple[Balance, Count]:
    if count.state is CountState.STALE and approve:
        raise InventoryRuleError("số dư đã đổi sau mốc kiểm kê; cần đối chiếu lại")
    can_reject_stale = count.state is CountState.STALE and not approve
    if count.state is not CountState.PENDING and not can_reject_stale:
        raise InventoryRuleError("kiểm kê đã được quyết định")
    if reviewer_id == count.counted_by:
        raise InventoryRuleError("người ghi kiểm kê không được tự duyệt điều chỉnh")
    if not approve and not reason:
        raise InventoryRuleError("trả lại kiểm kê phải có lý do")
    if balance.warehouse_id != count.warehouse_id or balance.lot_id != count.lot_id:
        raise InventoryRuleError("kho hoặc lô không khớp kiểm kê")
    if not approve:
        return balance, replace(count, state=CountState.REJECTED, approved_by=reviewer_id, decision_reason=reason)
    if count.state is CountState.STALE or balance.version != count.balance_version or balance.on_hand != count.expected:
        raise InventoryRuleError("số dư đã đổi sau mốc kiểm kê; cần đối chiếu lại")
    updated = replace(balance, on_hand=count.actual, version=balance.version + 1)
    approved = replace(count, state=CountState.APPROVED, approved_by=reviewer_id, before=balance.on_hand,
                       after=count.actual, decision_reason=reason)
    return updated, approved


@dataclass(frozen=True)
class Replenishment:
    id: UUID
    site_id: UUID
    warehouse_id: UUID
    material_id: UUID
    quantity: Decimal
    maker_id: UUID
    state: str = "pending"


def request_replenishment(
    site_id: UUID, warehouse_id: UUID, material_id: UUID, quantity: Decimal, maker_id: UUID
) -> Replenishment:
    _positive(quantity, "lượng đề nghị bổ sung")
    return Replenishment(uuid4(), site_id, warehouse_id, material_id, quantity, maker_id)


def conversion_windows_overlap(first: Conversion, second: Conversion) -> bool:
    if first.material_id != second.material_id or first.pack != second.pack:
        return False
    first_end = first.valid_to or datetime.max.replace(tzinfo=first.valid_from.tzinfo)
    second_end = second.valid_to or datetime.max.replace(tzinfo=second.valid_from.tzinfo)
    return first.valid_from < second_end and second.valid_from < first_end

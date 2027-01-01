"""Quy tắc nghiệp vụ dịch vụ vệ sinh (UC 01.01-01.05): thuần Python, không phụ thuộc DB/HTTP."""
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from enum import StrEnum
from uuid import UUID
from zoneinfo import ZoneInfo


UTC = timezone.utc


class CleaningRuleError(Exception):
    """Vi phạm quy tắc nghiệp vụ (service đổi thành 409/422)."""


def check_numeric_18_4(value: Decimal, label: str) -> None:
    maximum = Decimal("99999999999999.9999")
    try:
        valid = value.is_finite() and value == value.quantize(Decimal("0.0001")) and abs(value) <= maximum
    except Exception:
        valid = False
    if not valid:
        raise CleaningRuleError(f"{label} không biểu diễn được chính xác trong numeric(18,4)")


# ---------- 01.01 Vùng và phiên bản vùng ----------

Point = tuple[Decimal, Decimal]


@dataclass(frozen=True)
class ZoneVersion:
    id: UUID
    site_id: UUID
    zone_id: UUID
    name: str
    area_m2: Decimal
    surface: str
    valid_from: datetime
    valid_to: datetime | None = None  # [valid_from, valid_to): đầu đóng, cuối mở
    hours: tuple[tuple[time, time], ...] = ()  # khung giờ cho phép làm; rỗng = không giới hạn
    polygon: tuple[Point, ...] | None = None

    def covers(self, at: datetime) -> bool:
        return self.valid_from <= at and (self.valid_to is None or at < self.valid_to)

    def __post_init__(self):
        check_numeric_18_4(self.area_m2, "diện tích vùng")
        if self.area_m2 <= 0:
            raise CleaningRuleError("diện tích vùng phải > 0")
        if self.valid_to is not None and self.valid_to <= self.valid_from:
            raise CleaningRuleError("hiệu lực vùng: kết thúc phải sau bắt đầu")
        if self.polygon is not None:
            validate_polygon(self.polygon)


def _cross(o: Point, a: Point, b: Point) -> Decimal:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _on_segment(p: Point, q: Point, r: Point) -> bool:
    return min(p[0], r[0]) <= q[0] <= max(p[0], r[0]) and min(p[1], r[1]) <= q[1] <= max(p[1], r[1])


def _segments_intersect(a: Point, b: Point, c: Point, d: Point) -> bool:
    d1, d2, d3, d4 = _cross(a, b, c), _cross(a, b, d), _cross(c, d, a), _cross(c, d, b)
    if ((d1 > 0 > d2) or (d1 < 0 < d2)) and ((d3 > 0 > d4) or (d3 < 0 < d4)):
        return True
    return ((d1 == 0 and _on_segment(a, c, b)) or (d2 == 0 and _on_segment(a, d, b))
            or (d3 == 0 and _on_segment(c, a, d)) or (d4 == 0 and _on_segment(c, b, d)))


def polygon_area(points: tuple[Point, ...]) -> Decimal:
    total = Decimal(0)
    for i, p in enumerate(points):
        q = points[(i + 1) % len(points)]
        total += p[0] * q[1] - q[0] * p[1]
    return abs(total) / 2


def validate_polygon(points: tuple[Point, ...]) -> None:
    """>= 3 đỉnh khác nhau, diện tích > 0, các cạnh không cắt nhau (đa giác đơn)."""
    if len(points) < 3 or len(set(points)) != len(points):
        raise CleaningRuleError("đa giác cần ít nhất 3 đỉnh khác nhau")
    if polygon_area(points) == 0:
        raise CleaningRuleError("đa giác suy biến (diện tích 0)")
    n = len(points)
    for i in range(n):
        a, b = points[i], points[(i + 1) % n]
        for j in range(i + 1, n):
            if j == i or (j + 1) % n == i or (i + 1) % n == j:
                continue  # cạnh kề nhau
            if _segments_intersect(a, b, points[j], points[(j + 1) % n]):
                raise CleaningRuleError("đa giác tự cắt")


def add_zone_version(existing: list[ZoneVersion], new: ZoneVersion) -> list[ZoneVersion]:
    """Đóng hiệu lực bản đang mở rồi thêm bản mới; hiệu lực các bản không được chồng nhau."""
    out = []
    for v in sorted(existing, key=lambda x: x.valid_from):
        if v.valid_to is None:
            if new.valid_from <= v.valid_from:
                raise CleaningRuleError("bản mới phải bắt đầu sau bản đang mở")
            v = replace(v, valid_to=new.valid_from)
        out.append(v)
    for v in out:
        end = v.valid_to
        new_end = new.valid_to
        if v.valid_from < (new_end or datetime.max.replace(tzinfo=new.valid_from.tzinfo)) and \
                new.valid_from < (end or datetime.max.replace(tzinfo=new.valid_from.tzinfo)):
            raise CleaningRuleError("hiệu lực phiên bản vùng bị chồng")
    return sorted([*out, new], key=lambda x: x.valid_from)


def version_at(versions: list[ZoneVersion], at: datetime) -> ZoneVersion | None:
    return next((v for v in versions if v.covers(at)), None)


# ---------- 01.02 Kế hoạch và mở rộng lịch ----------

@dataclass(frozen=True)
class Cadence:
    """freq: 'daily' | 'weekly'; weekdays: 0=Thứ hai..6=Chủ nhật (chỉ weekly); times: giờ bắt đầu địa phương."""
    freq: str
    times: tuple[time, ...]
    duration: timedelta
    weekdays: tuple[int, ...] = ()

    def __post_init__(self):
        if self.freq not in ("daily", "weekly"):
            raise CleaningRuleError("tần suất không hợp lệ")
        if not self.times or self.duration <= timedelta(0):
            raise CleaningRuleError("cần giờ bắt đầu và thời lượng > 0")
        if self.freq == "weekly" and (not self.weekdays or any(d not in range(7) for d in self.weekdays)):
            raise CleaningRuleError("tần suất tuần cần các ngày trong tuần hợp lệ")


@dataclass(frozen=True)
class SlotSpec:
    start_at: datetime  # tuyệt đối (tz-aware, quy về UTC khi lưu)
    due_at: datetime


def expand_cadence(cadence: Cadence, first_day: date, last_day: date, tz: str,
                   exclusions: frozenset[date] = frozenset()) -> list[SlotSpec]:
    """Mở rộng theo MÚI GIỜ CƠ SỞ (không theo UTC); bỏ ngày loại trừ; bỏ giờ không tồn tại do chuyển giờ mùa."""
    if last_day < first_day:
        raise CleaningRuleError("kỳ kế hoạch: kết thúc trước bắt đầu")
    zone = ZoneInfo(tz)
    out: list[SlotSpec] = []
    day = first_day
    while day <= last_day:
        if day not in exclusions and (cadence.freq == "daily" or day.weekday() in cadence.weekdays):
            for t in cadence.times:
                start = datetime.combine(day, t, tzinfo=zone)
                if start.astimezone(ZoneInfo("UTC")).astimezone(zone).replace(tzinfo=None) != start.replace(tzinfo=None):
                    continue  # giờ rơi vào khoảng nhảy giờ mùa: không tồn tại
                out.append(SlotSpec(start, (start.astimezone(UTC) + cadence.duration).astimezone(zone)))  # thời lượng thực, không cộng theo giờ tường
        day += timedelta(days=1)
    return out


def within_allowed_hours(version: ZoneVersion, slot: SlotSpec, tz: str) -> bool:
    """Khung giờ cho phép tính theo giờ địa phương của cơ sở; slot không được vắt qua nửa đêm khi có khung."""
    if not version.hours:
        return True
    zone = ZoneInfo(tz)
    s, e = slot.start_at.astimezone(zone), slot.due_at.astimezone(zone)
    if s.date() != e.date():
        return False
    return any(lo <= s.time() and e.time() <= hi for lo, hi in version.hours)


class PlanState(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"
    PUBLISHED = "published"


@dataclass
class PublishResult:
    created: int = 0
    skipped: int = 0  # slot đã tồn tại (công bố lại không tạo trùng)
    conflicts: list[str] = field(default_factory=list)


# ---------- 01.03/01.04 Phiếu, phần việc, tiến độ ----------

class OrderState(StrEnum):
    PENDING_VERIFICATION = "pending_verification"  # phản ánh của khách chờ QL xác minh
    NEW = "new"
    ASSIGNED = "assigned"
    IN_PROGRESS = "in_progress"
    AWAITING_INSPECTION = "awaiting_inspection"
    REWORK = "rework"
    CLOSED = "closed"
    CANCELLED = "cancelled"


ORDER_TRANSITIONS: dict[OrderState, frozenset[OrderState]] = {
    OrderState.PENDING_VERIFICATION: frozenset({OrderState.NEW, OrderState.CANCELLED}),
    OrderState.NEW: frozenset({OrderState.ASSIGNED, OrderState.CANCELLED}),
    OrderState.ASSIGNED: frozenset({OrderState.IN_PROGRESS, OrderState.NEW, OrderState.CANCELLED}),
    OrderState.IN_PROGRESS: frozenset({OrderState.AWAITING_INSPECTION, OrderState.ASSIGNED}),
    OrderState.AWAITING_INSPECTION: frozenset({OrderState.CLOSED, OrderState.REWORK}),
    OrderState.REWORK: frozenset({OrderState.IN_PROGRESS}),
    OrderState.CLOSED: frozenset(),
    OrderState.CANCELLED: frozenset(),
}


def transition(current: OrderState, target: OrderState) -> OrderState:
    if target not in ORDER_TRANSITIONS[current]:
        raise CleaningRuleError(f"không thể chuyển phiếu từ {current} sang {target}")
    return target


ORDER_SOURCES = frozenset({"scheduled", "adhoc", "complaint"})


def initial_order_state(source: str) -> OrderState:
    if source not in ORDER_SOURCES:
        raise CleaningRuleError("nguồn phiếu không hợp lệ")
    return OrderState.PENDING_VERIFICATION if source == "complaint" else OrderState.NEW


@dataclass(frozen=True)
class Item:
    id: UUID
    order_id: UUID
    mandatory: bool
    progress: Decimal  # 0..1
    ver: int = 1
    rework_open: bool = False
    evidence_count: int = 0

    def __post_init__(self):
        check_numeric_18_4(self.progress, "tiến độ")
        if not Decimal(0) <= self.progress <= Decimal(1) or self.evidence_count < 0:
            raise CleaningRuleError("tiến độ hoặc số ảnh không hợp lệ")


def order_progress(items: list[Item]) -> Decimal:
    """Tiến độ tính từ phần BẮT BUỘC; không có phần bắt buộc thì tính trên mọi phần."""
    pool = [i for i in items if i.mandatory] or items
    if not pool:
        return Decimal(0)
    return (sum((i.progress for i in pool), Decimal(0)) / len(pool)).quantize(Decimal("0.0001"))


def apply_progress(item: Item, expected_ver: int, progress: Decimal) -> Item:
    if expected_ver != item.ver:
        raise CleaningRuleError("phiên bản phần việc đã đổi, tải lại trước khi cập nhật")
    if not (Decimal(0) <= progress <= Decimal(1)):
        raise CleaningRuleError("tiến độ phải trong 0..1")
    if progress < item.progress:
        raise CleaningRuleError("tiến độ không được giảm; dùng làm lại để mở lại phần việc")
    return replace(item, progress=progress, ver=item.ver + 1)


def can_request_inspection(items: list[Item], required_evidence: int) -> None:
    """Chỉ chuyển chờ kiểm tra khi mọi phần bắt buộc xong, đủ ảnh, và không còn phần khắc phục mở."""
    if not items:
        raise CleaningRuleError("phiếu chưa có phần việc")
    if any(i.rework_open for i in items):
        raise CleaningRuleError("còn phần khắc phục đang mở")
    for i in items:
        if i.mandatory and i.progress < 1:
            raise CleaningRuleError("còn phần bắt buộc chưa hoàn thành")
    if sum(i.evidence_count for i in items) < required_evidence:
        raise CleaningRuleError("chưa đủ ảnh bằng chứng")


def check_independent_inspection(inspector_id: UUID, worker_ids: frozenset[UUID]) -> None:
    """Người làm (hoặc bàn giao) không được tự kiểm tra/xác nhận kết quả của chính mình."""
    if inspector_id in worker_ids:
        raise CleaningRuleError("người kiểm tra không được là người đã làm phiếu này")


# ---------- 01.05 Bàn giao ca ----------

HANDOVER_GROUPS = ("unassigned", "in_progress", "awaiting_inspection")


def handover_group(state: OrderState, assigned: bool) -> str | None:
    if state in (OrderState.CLOSED, OrderState.CANCELLED, OrderState.PENDING_VERIFICATION):
        return None
    if state == OrderState.AWAITING_INSPECTION:
        return "awaiting_inspection"
    if not assigned or state == OrderState.NEW:
        return "unassigned"
    return "in_progress"


@dataclass(frozen=True)
class HandoverDecision:
    accepted: bool
    keeps_previous_owner: bool
    notify_manager: bool
    reason: str = ""


def decide_handover(receiver_id: UUID | None, to_shift_members: frozenset[UUID]) -> HandoverDecision:
    """Chưa có người nhận (hoặc người nhận không thuộc ca mới) thì giữ trách nhiệm cũ và báo QL."""
    if receiver_id is None:
        return HandoverDecision(False, True, True, "chưa có người nhận")
    if receiver_id not in to_shift_members:
        return HandoverDecision(False, True, True, "người nhận không thuộc ca mới")
    return HandoverDecision(True, False, False)


# ---------- Thực thể lưu trữ (service/repository) ----------

@dataclass(frozen=True)
class Plan:
    id: UUID
    site_id: UUID
    zone_id: UUID
    owner_id: UUID
    cadence: Cadence
    first_day: date
    last_day: date
    exclusions: frozenset[date] = frozenset()
    state: PlanState = PlanState.DRAFT
    approver_id: UUID | None = None


@dataclass(frozen=True)
class Order:
    id: UUID
    site_id: UUID
    zone_id: UUID
    source: str
    state: OrderState
    start_at: datetime
    due_at: datetime
    created_by: UUID
    plan_id: UUID | None = None
    assignees: frozenset[UUID] = frozenset()
    workers: frozenset[UUID] = frozenset()  # mọi người đã cập nhật phần việc (để kiểm tra độc lập)
    required_evidence: int = 0
    pending_receiver: UUID | None = None  # bàn giao chờ người nhận xác nhận
    ver: int = 1
    occurrence_id: UUID | None = None  # lần đến hạn của nghĩa vụ hợp đồng (UC 05.03); duy nhất
    inspection_id: UUID | None = None  # lần kiểm tra gần nhất (truy vết cho đối soát UC 05.04)
    inspected_by: UUID | None = None

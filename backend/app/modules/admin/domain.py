"""Quy tắc phân quyền (UC 07.02, 07.06): thuần Python, không phụ thuộc DB.

Mã quyền: "<phân hệ>.<thao tác>". Dấu * trong ma trận spec (quyền có điều kiện) nằm ở CONDITIONAL
và chỉ hiệu lực khi có dòng cho phép rõ ràng (Grant.explicit).
"""
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum
from uuid import UUID


class Role(StrEnum):
    VH = "VH"  # Vận hành robot
    VS = "VS"  # Nhân viên vệ sinh
    QL = "QL"  # Quản lý vận hành
    GS = "GS"  # Giám sát vận hành
    KH = "KH"  # Đại diện khách hàng
    HD = "HD"  # Cán bộ hợp đồng
    KT = "KT"  # Kỹ thuật viên bảo trì
    TK = "TK"  # Thủ kho
    QT = "QT"  # Quản trị nghiệp vụ
    HT = "HT"  # Quản trị hệ thống


ROLE_PERMISSIONS: dict[Role, frozenset[str]] = {
    Role.VH: frozenset({"01.update_task", "02.record_run", "02.run_robot", "03.report_fault",
                        "04.upload_photo", "06.report_usage"}),
    Role.VS: frozenset({"01.update_task", "02.accept_part", "03.report_blocker",
                        "04.upload_photo", "06.report_usage"}),
    Role.QL: frozenset({"01.approve_schedule", "02.assign", "03.dispatch", "03.view_progress", "03.export_report",
                        "05.view_targets", "05.approve_obligation", "05.confirm_provider", "06.approve_diff"}),
    Role.GS: frozenset({"01.confirm_task", "02.view_runs", "03.inspect", "04.return_or_approve",
                        "05.reconcile"}),
    Role.KH: frozenset({"01.view_result", "01.submit_complaint", "03.view_report", "03.export_report", "05.respond_sign"}),
    Role.HD: frozenset({"01.view_schedule", "03.view_summary", "03.export_report", "05.make_settlement",
                        "05.manage_contract"}),
    Role.KT: frozenset({"02.maintain_robot", "03.handle_fault", "06.record_replacement"}),
    Role.TK: frozenset({"06.post_ledger"}),
    Role.QT: frozenset({"01.configure_zone", "02.catalog", "03.configure", "06.catalog",
                        "07.manage_grants", "07.approve_grant"}),
    Role.HT: frozenset({"03.monitor_connection", "07.operate_server"}),
}

# Quyền có dấu * trong ma trận: chỉ hiệu lực khi Grant.explicit chứa mã quyền.
# 07.approve_grant: tư cách PD (phê duyệt theo thẩm quyền) phải được cấp rõ, không mặc nhiên của QT.
# 03.export_report: spec 03.09 "người xem có quyền xuất riêng" => chỉ hiệu lực khi grant ghi rõ.
# 05.approve_obligation: PD (phê duyệt theo thẩm quyền) trong QL duyệt nghĩa vụ/mở lại kỳ; 05.confirm_provider: người đại diện
# bên cung cấp (CC) có ủy quyền xác nhận chốt kỳ; 05.respond_sign: KH ký khi được ủy quyền (spec đánh dấu *).
# Phải nằm trong tập quyền của một vai trò (điều kiện cần) VÀ được cấp rõ trong grant (điều kiện đủ).
CONDITIONAL = frozenset({"02.run_robot", "03.view_report", "03.export_report", "06.approve_diff", "07.approve_grant",
                         "05.approve_obligation", "05.confirm_provider", "05.respond_sign"})

# Cặp quyền không được cùng một người giữ tại một cơ sở (tách nhiệm: duyệt nghĩa vụ của bên mình vs xác nhận chốt kỳ
# thay bên cung cấp). Áp ở ba lớp: lúc lập yêu cầu cấp, lúc duyệt (kiểm lại) và lúc kiểm quyền (is_allowed fail closed).
MUTUALLY_EXCLUSIVE = (frozenset({"05.approve_obligation", "05.confirm_provider"}),)

SITE_WIDE: tuple[str, UUID | None] = ("site", None)  # phạm vi toàn cơ sở phải ghi rõ (grant_scopes)


@dataclass(frozen=True)
class Grant:
    user_id: UUID
    site_id: UUID
    role: Role
    valid_from: datetime
    valid_to: datetime | None
    state: str  # pending | active | revoked
    policy_ver: int
    scopes: frozenset[tuple[str, UUID | None]] = frozenset()  # (scope_kind, id): floor|zone|robot|warehouse|contract|site
    explicit: frozenset[str] = frozenset()
    denied: frozenset[str] = frozenset()  # luôn thắng quyền cho phép trong cùng phạm vi


@dataclass
class Approval:
    maker_id: UUID
    beneficiary_id: UUID
    revision: int
    reviewer_id: UUID | None = None
    decision: str | None = None  # approved | rejected
    reason: str | None = None


class AuthzError(Exception):
    pass


def decide(approval: Approval, reviewer_id: UUID, decision: str, reason: str | None = None, *,
           reviewer_grants: list[Grant], site_id: UUID, now: datetime) -> None:
    if decision not in ("approved", "rejected"):
        raise AuthzError("decision không hợp lệ")
    if reviewer_id == approval.maker_id:
        raise AuthzError("người duyệt không được là người lập")
    if reviewer_id == approval.beneficiary_id:
        raise AuthzError("người duyệt không được là người hưởng quyền")
    if not is_allowed(reviewer_grants, reviewer_id, site_id, "07.approve_grant", now):
        raise AuthzError("người duyệt không có thẩm quyền phê duyệt tại cơ sở này")
    if approval.decision is not None:
        raise AuthzError("yêu cầu đã được quyết định")
    if decision == "rejected" and not reason:
        raise AuthzError("từ chối phải có lý do")
    approval.reviewer_id, approval.decision, approval.reason = reviewer_id, decision, reason


def activate(grant: Grant, approval: Approval) -> Grant:
    """Chỉ kích hoạt khi đã duyệt đúng phiên bản (policy_ver == revision)."""
    if approval.decision != "approved":
        raise AuthzError("chưa được duyệt")
    if approval.revision != grant.policy_ver:
        raise AuthzError("phiên bản duyệt không khớp")
    if approval.beneficiary_id != grant.user_id:
        raise AuthzError("duyệt cho người khác")
    return replace(grant, state="active")


def revoke(grant: Grant) -> Grant:
    return replace(grant, state="revoked", policy_ver=grant.policy_ver + 1)


def _allowed_core(grants: list[Grant], user_id: UUID, site_id: UUID, permission: str, now: datetime,
                  resource: tuple[str, UUID] | None) -> bool:
    allowed = False
    for g in grants:
        if g.user_id != user_id or g.site_id != site_id or g.state != "active":
            continue
        if g.valid_from > now or (g.valid_to is not None and g.valid_to <= now):
            continue
        if SITE_WIDE not in g.scopes and (resource is None or resource not in g.scopes):
            continue
        if permission in g.denied:
            return False
        if permission not in ROLE_PERMISSIONS[g.role]:
            continue
        if permission in CONDITIONAL and permission not in g.explicit:
            continue
        allowed = True
    return allowed


def is_allowed(grants: list[Grant], user_id: UUID, site_id: UUID, permission: str, now: datetime,
               resource: tuple[str, UUID] | None = None) -> bool:
    """Chỉ gộp quyền trong cùng một phân công; khác cơ sở thì không bao giờ khớp.

    resource=(scope_kind, id): tài nguyên cụ thể. Không truyền = thao tác cấp cơ sở, cần phạm vi toàn cơ sở.
    Nếu cùng người đang giữ cả hai quyền của một cặp MUTUALLY_EXCLUSIVE (dữ liệu cũ/đường vòng) thì cả hai đều bị từ chối.
    """
    if not _allowed_core(grants, user_id, site_id, permission, now, resource):
        return False
    for pair in MUTUALLY_EXCLUSIVE:
        if permission in pair and any(_holds(grants, user_id, site_id, other, now) for other in pair - {permission}):
            return False
    return True


def _holds(grants: list[Grant], user_id: UUID, site_id: UUID, permission: str, now: datetime) -> bool:
    """Người này đang giữ quyền ở BẤT KỲ phạm vi nào tại cơ sở (dùng cho loại trừ: phạm vi khác nhau không né được)."""
    for g in grants:
        if g.user_id != user_id or g.site_id != site_id or g.state != "active" or permission in g.denied:
            continue
        if g.valid_from > now or (g.valid_to is not None and g.valid_to <= now):
            continue
        if permission in ROLE_PERMISSIONS[g.role] and (permission not in CONDITIONAL or permission in g.explicit):
            return True
    return False


def check_grant_request(role: Role, explicit: frozenset[str], denied: frozenset[str],
                        held_explicit: frozenset[str] = frozenset()) -> None:
    """Kiểm tra một yêu cầu cấp quyền. held_explicit = quyền CONDITIONAL người đó đã/đang được cấp tại cùng cơ sở
    (grant pending hoặc active còn hiệu lực), để chặn lách bằng hai grant riêng."""
    unknown = explicit - CONDITIONAL
    if unknown:
        raise AuthzError(f"chỉ được cấp rõ quyền có điều kiện, không phải: {sorted(unknown)}")
    outside = explicit - ROLE_PERMISSIONS[role]
    if outside:
        raise AuthzError(f"vai trò {role} không có quyền: {sorted(outside)}")
    if explicit & denied:
        raise AuthzError("một quyền không thể vừa cấp rõ vừa bị từ chối")
    combined = explicit | held_explicit
    for pair in MUTUALLY_EXCLUSIVE:
        if pair <= combined:
            raise AuthzError(f"không được cấp đồng thời {' và '.join(sorted(pair))} cho cùng một người tại cơ sở")


@dataclass
class Session:
    user_id: UUID
    expires_at: datetime
    revoked_at: datetime | None = None
    site_ids: set[UUID] = field(default_factory=set)


def session_valid(s: Session, now: datetime, site_id: UUID | None = None) -> bool:
    if site_id is not None and site_id not in s.site_ids:
        return False
    return s.revoked_at is None and s.expires_at > now


def revoke_user_sessions(sessions: list[Session], user_id: UUID, now: datetime, site_id: UUID | None = None) -> int:
    """Khóa tài khoản (site_id=None): hủy mọi phiên. Thu hồi quyền một cơ sở: chỉ gỡ cơ sở đó khỏi phiên,
    phiên chỉ còn cơ sở đó thì hủy hẳn; phiên và quyền ở cơ sở khác giữ nguyên."""
    n = 0
    for s in sessions:
        if s.user_id != user_id or s.revoked_at is not None:
            continue
        if site_id is None:
            s.revoked_at = now
            n += 1
        elif site_id in s.site_ids:
            s.site_ids.discard(site_id)
            n += 1
            if not s.site_ids:
                s.revoked_at = now
    return n


class AdminError(Exception):
    """Gốc các lỗi dịch vụ quản lý grant (router ánh xạ sang mã HTTP)."""


class AdminNotFoundError(AdminError):
    pass


class AdminInvalidError(AdminError):
    """Yêu cầu sai quy tắc (422)."""


class AdminForbiddenError(AdminError):
    """Người thực hiện không đủ tư cách (403), vd tự duyệt."""


class AdminConflictError(AdminError):
    """Trạng thái không cho phép thao tác (409)."""


class AdminUnavailableError(AdminError):
    def __init__(self, retryable: bool = False):
        super().__init__("dịch vụ phân quyền tạm thời không khả dụng")
        self.retryable = retryable


@dataclass(frozen=True)
class GrantRecord:
    """Một grant cùng phiếu duyệt của nó (iam.grants + iam.approvals kind=grant, revision = policy_ver lúc lập)."""
    id: UUID
    site_id: UUID
    user_id: UUID
    role: Role
    valid_from: datetime
    valid_to: datetime | None
    state: str  # pending | approved (PD đã duyệt, chờ QT áp dụng) | active | rejected | revoked
    policy_ver: int
    scopes: frozenset[tuple[str, UUID | None]]
    explicit: frozenset[str]
    denied: frozenset[str]
    maker_id: UUID
    decision: str = "pending"  # pending | approved | rejected
    reviewer_id: UUID | None = None
    reason: str | None = None
    approval_revision: int = 1

    def as_grant(self) -> Grant:
        return Grant(self.user_id, self.site_id, self.role, self.valid_from, self.valid_to, self.state,
                     self.policy_ver, self.scopes, self.explicit, self.denied)

    def holds_now(self, now: datetime) -> bool:
        """Còn tính vào đang giữ quyền: pending, approved (chờ áp dụng) hoặc active và chưa hết hạn."""
        return self.state in ("pending", "approved", "active") and (self.valid_to is None or self.valid_to > now)

"""Dịch vụ quản lý grant (UC 07.02, 07.06): lập yêu cầu -> người khác duyệt -> hiệu lực; thu hồi có hiệu lực ngay
(phiên lấy cơ sở từ grant còn hiệu lực, xem core/auth_pg). Quyền gọi (07.manage_grants / 07.approve_grant) kiểm ở router."""
from dataclasses import replace
from datetime import datetime
from uuid import UUID, uuid4

from .domain import (SITE_WIDE, AdminConflictError, AdminForbiddenError, AdminInvalidError, AdminNotFoundError,
                     Approval, AuthzError, Grant, GrantRecord, Role, activate, check_grant_request, decide, revoke)
from .repository import AdminRepository

SCOPE_KINDS = frozenset({"site", "floor", "zone", "robot", "warehouse", "contract"})


def normalize_scopes(raw: list[tuple[str, UUID | None]]) -> frozenset[tuple[str, UUID | None]]:
    if not raw:
        raise AdminInvalidError("phải nêu ít nhất một phạm vi (toàn cơ sở phải ghi rõ)")
    out: set[tuple[str, UUID | None]] = set()
    for kind, target in raw:
        if kind not in SCOPE_KINDS:
            raise AdminInvalidError(f"phạm vi không hợp lệ: {kind}")
        if kind == "site":
            out.add(SITE_WIDE)
        elif target is None:
            raise AdminInvalidError(f"phạm vi {kind} cần mã tài nguyên")
        else:
            out.add((kind, target))
    return frozenset(out)


class AdminService:
    def __init__(self, repo: AdminRepository):
        self._repo = repo

    def request_grant(self, site_id: UUID, maker_id: UUID, user_id: UUID, role: str,
                      scopes: list[tuple[str, UUID | None]], explicit: frozenset[str], denied: frozenset[str],
                      valid_from: datetime | None, valid_to: datetime | None, now: datetime) -> GrantRecord:
        try:
            role_enum = Role(role)
        except ValueError:
            raise AdminInvalidError(f"vai trò không hợp lệ: {role}") from None
        if "07.approve_grant" in explicit:  # chưa định nghĩa thẩm quyền PD (QUESTIONS.md): không cho tự nhân rộng qua API
            raise AdminInvalidError("tư cách phê duyệt grant (07.approve_grant) không cấp qua API; cấp qua quy trình khởi tạo")
        if user_id == maker_id:
            raise AdminForbiddenError("không được tự lập yêu cầu cấp quyền cho chính mình")
        start = valid_from or now
        if valid_to is not None and valid_to <= start:
            raise AdminInvalidError("thời hạn kết thúc phải sau thời điểm bắt đầu")
        if self._repo.user_state(user_id) != "active":
            raise AdminInvalidError("người hưởng không tồn tại hoặc không hoạt động")
        record = GrantRecord(uuid4(), site_id, user_id, role_enum, start, valid_to, "pending", 1,
                             normalize_scopes(scopes), explicit, denied, maker_id)

        def validate(held: frozenset[str]) -> None:
            try:
                check_grant_request(role_enum, explicit, denied, held)
            except AuthzError as exc:
                raise AdminInvalidError(str(exc)) from None

        return self._repo.create_request(record, now, validate)

    def decide(self, site_id: UUID, grant_id: UUID, reviewer_id: UUID, reviewer_grants: list[Grant],
               decision: str, reason: str | None, now: datetime) -> GrantRecord:
        if decision not in ("approved", "rejected"):
            raise AdminInvalidError("decision không hợp lệ")
        if decision == "rejected" and not reason:
            raise AdminInvalidError("từ chối phải có lý do")

        def apply(rec: GrantRecord, held_others: frozenset[str]) -> GrantRecord:
            if rec.state != "pending" or rec.decision != "pending":
                raise AdminConflictError("yêu cầu đã được quyết định hoặc không còn hiệu lực")
            approval = Approval(rec.maker_id, rec.user_id, rec.approval_revision)
            try:
                decide(approval, reviewer_id, decision, reason, reviewer_grants=reviewer_grants,
                       site_id=site_id, now=now)
            except AuthzError as exc:
                raise AdminForbiddenError(str(exc)) from None
            updated = replace(rec, decision=decision, reviewer_id=reviewer_id, reason=reason)
            if decision == "rejected":
                return replace(updated, state="rejected")
            try:
                check_grant_request(rec.role, rec.explicit, rec.denied, held_others)  # kiểm lại lúc duyệt
            except AuthzError as exc:
                raise AdminConflictError(str(exc)) from None
            return replace(updated, state="approved")  # chờ QT áp dụng (UC 07.02: QT đề xuất, PD duyệt, QT áp dụng)

        return self._repo.mutate(site_id, grant_id, now, apply, reviewer_id, "grant.decide")

    def apply(self, site_id: UUID, grant_id: UUID, actor_id: UUID, now: datetime) -> GrantRecord:
        """Áp dụng grant đã được duyệt đúng phiên bản; kiểm lại loại trừ quyền và hạn tại thời điểm áp dụng."""

        def fn(rec: GrantRecord, held_others: frozenset[str]) -> GrantRecord:
            if rec.state != "approved" or rec.decision != "approved":
                raise AdminConflictError("chỉ áp dụng grant đã được duyệt")
            if actor_id == rec.user_id:
                raise AdminForbiddenError("người hưởng không tự áp dụng quyền của mình")
            if rec.valid_to is not None and rec.valid_to <= now:
                raise AdminConflictError("grant đã hết hạn, không áp dụng được")
            try:
                check_grant_request(rec.role, rec.explicit, rec.denied, held_others)
                active = activate(rec.as_grant(), Approval(rec.maker_id, rec.user_id, rec.approval_revision,
                                                           rec.reviewer_id, rec.decision, rec.reason))
            except AuthzError as exc:
                raise AdminConflictError(str(exc)) from None
            return replace(rec, state=active.state)

        return self._repo.mutate(site_id, grant_id, now, fn, actor_id, "grant.apply")

    def revoke(self, site_id: UUID, grant_id: UUID, actor_id: UUID, now: datetime) -> GrantRecord:
        def apply(rec: GrantRecord, _held: frozenset[str]) -> GrantRecord:
            if rec.state not in ("pending", "approved", "active"):
                raise AdminConflictError("grant không còn hiệu lực để thu hồi")
            revoked = revoke(rec.as_grant())
            return replace(rec, state=revoked.state, policy_ver=revoked.policy_ver)

        return self._repo.mutate(site_id, grant_id, now, apply, actor_id, "grant.revoke")

    def get(self, site_id: UUID, grant_id: UUID) -> GrantRecord:
        rec = self._repo.get(site_id, grant_id)
        if rec is None:
            raise AdminNotFoundError("không tìm thấy grant")
        return rec

    def list(self, site_id: UUID, user_id: UUID | None = None, state: str | None = None) -> list[GrantRecord]:
        return self._repo.list(site_id, user_id, state)

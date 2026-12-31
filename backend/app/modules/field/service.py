"""Use case orchestration for mobile field work (UC 04)."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol
from uuid import UUID, uuid4

from app.modules.admin.domain import SITE_WIDE, is_allowed

from .domain import Checkpoint, FieldAccessContext, FieldAssignment, FieldCheckin
from .repository import FieldRepository


WORKER_PERMISSION = "04.upload_photo"
INSPECT_PERMISSION = "04.return_or_approve"


class FieldNotFoundError(LookupError):
    pass


class FieldForbiddenError(PermissionError):
    pass


class FieldConflictError(ValueError):
    pass


class FieldDependencyUnavailable(RuntimeError):
    pass


class WorkProvider(Protocol):
    """P01 service boundary. Assignment user IDs must be resolved by the owner service."""

    def list_assignments(self, site_id: UUID) -> list[FieldAssignment]: ...
    def get_assignment(self, site_id: UUID, assignment_id: UUID) -> FieldAssignment | None: ...
    def respond_assignment(
        self, site_id: UUID, assignment_id: UUID, *, actor_id: UUID, decision: str,
        reason: str | None, expected_ver: int, at: datetime,
    ) -> FieldAssignment: ...


class FieldService:
    def __init__(self, repository: FieldRepository, *, work: WorkProvider | None = None) -> None:
        self.repository = repository
        self.work = work

    def _require_session_site(self, context: FieldAccessContext) -> None:
        if context.site_id not in context.session_site_ids:
            raise FieldForbiddenError("phiên hiện tại không có quyền tại cơ sở này")

    def _has_site_or_zone_grant(self, context: FieldAccessContext, permission: str) -> bool:
        if is_allowed(context.grants, context.user_id, context.site_id, permission, context.now):
            return True
        for grant in context.grants:
            for scope_kind, scope_id in grant.scopes:
                if scope_kind == "zone" and scope_id is not None and is_allowed(
                    context.grants, context.user_id, context.site_id, permission, context.now,
                    (scope_kind, scope_id),
                ):
                    return True
        return False

    def _require_resource(self, context: FieldAccessContext, permission: str, zone_id: UUID) -> None:
        self._require_session_site(context)
        if not is_allowed(
            context.grants, context.user_id, context.site_id, permission, context.now, ("zone", zone_id),
        ):
            raise FieldForbiddenError("không có quyền thao tác tại vùng này")

    def _work_provider(self) -> WorkProvider:
        if self.work is None:
            raise FieldDependencyUnavailable("cleaning WorkProvider is not configured")
        return self.work

    def _get_assignment(self, context: FieldAccessContext, assignment_id: UUID) -> FieldAssignment:
        assignment = self._work_provider().get_assignment(context.site_id, assignment_id)
        if assignment is None or assignment.site_id != context.site_id:
            raise FieldNotFoundError("không tìm thấy phần việc tại cơ sở")
        return assignment

    @staticmethod
    def _is_worker(assignment: FieldAssignment, user_id: UUID) -> bool:
        # owner_employee_id and iam.users.id are different key types. Compare account IDs only.
        return assignment.owner_user_id == user_id or user_id in assignment.team_user_ids

    def list_assignments(self, context: FieldAccessContext) -> list[FieldAssignment]:
        self._require_session_site(context)
        if not self._has_site_or_zone_grant(context, WORKER_PERMISSION):
            raise FieldForbiddenError("không có quyền xem phần việc hiện trường")
        provider = self._work_provider()
        rows = provider.list_assignments(context.site_id)
        return [
            row for row in rows
            if row.site_id == context.site_id
            and self._is_worker(row, context.user_id)
            and is_allowed(
                context.grants, context.user_id, context.site_id, WORKER_PERMISSION, context.now,
                ("zone", row.zone_id),
            )
        ]

    def respond_to_assignment(
        self, context: FieldAccessContext, assignment_id: UUID, *, decision: str,
        expected_ver: int, reason: str | None = None,
    ) -> FieldAssignment:
        if decision not in {"accepted", "rejected"}:
            raise ValueError("quyết định nhận việc không hợp lệ")
        if decision == "rejected" and not (reason and reason.strip()):
            raise ValueError("từ chối nhận việc phải có lý do")
        if expected_ver < 1:
            raise ValueError("phiên bản phần việc không hợp lệ")
        self._require_session_site(context)
        if not self._has_site_or_zone_grant(context, WORKER_PERMISSION):
            raise FieldForbiddenError("không có quyền nhận việc")
        assignment = self._get_assignment(context, assignment_id)
        self._require_resource(context, WORKER_PERMISSION, assignment.zone_id)
        if not self._is_worker(assignment, context.user_id):
            raise FieldForbiddenError("chỉ người được giao hoặc thành viên tổ mới được phản hồi việc")
        if assignment.ver != expected_ver:
            raise FieldConflictError("phiên bản phần việc đã thay đổi")
        if assignment.state != "assigned":
            raise FieldConflictError("phần việc không còn chờ nhận")
        return self._work_provider().respond_assignment(
            context.site_id, assignment_id, actor_id=context.user_id, decision=decision,
            reason=reason.strip() if reason else None, expected_ver=expected_ver, at=context.now,
        )

    def check_in(
        self, context: FieldAccessContext, assignment_id: UUID, *, checkpoint_code: str,
        happened_at: datetime | None = None,
    ) -> FieldCheckin:
        self._require_session_site(context)
        if not self._has_site_or_zone_grant(context, WORKER_PERMISSION):
            raise FieldForbiddenError("không có quyền xác nhận khu vực")
        assignment = self._get_assignment(context, assignment_id)
        self._require_resource(context, WORKER_PERMISSION, assignment.zone_id)
        if not self._is_worker(assignment, context.user_id):
            raise FieldForbiddenError("phần việc không được giao cho tài khoản này hoặc tổ của họ")
        if assignment.state not in {"accepted", "active"}:
            raise FieldConflictError("cần nhận phần việc trước khi xác nhận khu vực")
        if context.device_id is None:
            raise FieldDependencyUnavailable("verified device is not available in access context")
        checkpoint = self.repository.get_checkpoint_by_code(context.site_id, checkpoint_code)
        if checkpoint is None:
            raise FieldForbiddenError("QR không thuộc cơ sở của phần việc")
        if checkpoint.zone_id != assignment.zone_id:
            raise FieldForbiddenError("QR thuộc vùng ngoài phần việc được giao")
        at = happened_at or context.now
        if at.utcoffset() is None or checkpoint.valid_from.utcoffset() is None or checkpoint.valid_to.utcoffset() is None:
            raise ValueError("thời điểm xác nhận phải có múi giờ")
        if checkpoint.state != "active" or not checkpoint.valid_from <= at < checkpoint.valid_to:
            raise FieldForbiddenError("mã QR không còn hiệu lực")
        checkin = FieldCheckin(
            id=uuid4(), site_id=context.site_id, assignment_id=assignment.id,
            checkpoint_id=checkpoint.id, actor_user_id=context.user_id, device_id=context.device_id,
            method="qr", at=at,
        )
        with self.repository.transaction():
            self.repository.put_checkin(checkin)
        return checkin


"""Use case orchestration for mobile field work (UC 04)."""

from __future__ import annotations

import base64
import binascii
import json
from hashlib import sha256
from datetime import datetime, timedelta
from typing import Protocol
from uuid import UUID, uuid4

from app.modules.admin.domain import SITE_WIDE, is_allowed

from .domain import (
    FieldAccessContext, FieldAssignment, FieldCheckin, FieldConflictError, FieldEvidence, FieldInspection,
    FieldRuleError, InspectionOutcome, OfflineOperation, OfflinePackage, StoredFile, SyncReceipt, SyncResult,
)
from .repository import FieldRepository


WORKER_PERMISSION = "04.upload_photo"
INSPECT_PERMISSION = "04.return_or_approve"


class FieldNotFoundError(LookupError):
    pass


class FieldForbiddenError(PermissionError):
    def __init__(self, message: str, *, code: str = "forbidden") -> None:
        super().__init__(message)
        self.code = code


class FieldDependencyUnavailable(RuntimeError):
    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


class WorkProvider(Protocol):
    """P01 service boundary. Assignment user IDs must be resolved by the owner service."""

    def list_assignments(self, site_id: UUID) -> list[FieldAssignment]: ...
    def get_assignment(self, site_id: UUID, assignment_id: UUID) -> FieldAssignment | None: ...
    def respond_assignment(
        self, site_id: UUID, assignment_id: UUID, *, actor_id: UUID, decision: str,
        reason: str | None, expected_ver: int, at: datetime,
    ) -> FieldAssignment: ...
    def was_performer(self, site_id: UUID, order_id: UUID, user_id: UUID) -> bool: ...
    def record_inspection(
        self, site_id: UUID, assignment_id: UUID, *, inspector_id: UUID, verdict: str,
        checklist: dict[str, object], at: datetime,
    ) -> FieldInspection: ...
    def list_inspections(self, site_id: UUID, order_id: UUID) -> list[FieldInspection]: ...
    def is_ready_for_inspection(self, site_id: UUID, order_id: UUID) -> bool: ...


class FileStore(Protocol):
    """Internal file service. It accepts bytes and never reads a client path or URL."""

    def put_file(
        self, site_id: UUID, org_id: UUID, *, purpose: str, content: bytes, mime: str,
        digest: str, size_bytes: int, idempotency_key: UUID,
    ) -> StoredFile: ...


class FieldService:
    def __init__(
        self, repository: FieldRepository, *, work: WorkProvider | None = None,
        file_store: FileStore | None = None, max_image_bytes: int = 10_000_000,
        max_offline_age: timedelta = timedelta(hours=24),
    ) -> None:
        if max_image_bytes <= 0:
            raise ValueError("giới hạn ảnh phải lớn hơn 0")
        if max_offline_age <= timedelta(0):
            raise ValueError("thời hạn gói ngoại tuyến phải lớn hơn 0")
        self.repository = repository
        self.work = work
        self.file_store = file_store
        self.max_image_bytes = max_image_bytes
        self.max_offline_age = max_offline_age

    def _require_session_site(self, context: FieldAccessContext) -> None:
        if context.site_id not in context.session_site_ids:
            raise FieldForbiddenError("phiên hiện tại không có quyền tại cơ sở này", code="access_revoked")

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
    ) -> FieldCheckin:
        return self._check_in_at(context, assignment_id, checkpoint_code=checkpoint_code, at=context.now)

    def _check_in_at(
        self, context: FieldAccessContext, assignment_id: UUID, *, checkpoint_code: str, at: datetime,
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
            raise FieldForbiddenError("QR không thuộc cơ sở của phần việc", code="qr_not_found")
        if checkpoint.zone_id != assignment.zone_id:
            raise FieldForbiddenError("QR thuộc vùng ngoài phần việc được giao", code="qr_wrong_zone")
        if at.utcoffset() is None or checkpoint.valid_from.utcoffset() is None or checkpoint.valid_to.utcoffset() is None:
            raise ValueError("thời điểm xác nhận phải có múi giờ")
        if checkpoint.state != "active" or not checkpoint.valid_from <= at < checkpoint.valid_to:
            raise FieldForbiddenError("mã QR không còn hiệu lực", code="qr_expired")
        checkin = FieldCheckin(
            id=uuid4(), site_id=context.site_id, assignment_id=assignment.id,
            checkpoint_id=checkpoint.id, actor_user_id=context.user_id, device_id=context.device_id,
            method="qr", at=at, received_at=context.now,
        )
        with self.repository.transaction():
            existing = self.repository.find_checkin(context.site_id, assignment.id, checkpoint.id)
            if existing is not None:
                return existing
            self.repository.put_checkin(checkin)
            saved = self.repository.find_checkin(context.site_id, assignment.id, checkpoint.id)
            if saved is None:
                raise FieldDependencyUnavailable("check-in could not be read after persistence")
            return saved

    def submit_evidence(
        self, context: FieldAccessContext, assignment_id: UUID, *, content: bytes,
        content_type: str, kind: str, captured_at: datetime, idempotency_key: UUID,
    ) -> FieldEvidence:
        self._require_session_site(context)
        if not self._has_site_or_zone_grant(context, WORKER_PERMISSION):
            raise FieldForbiddenError("không có quyền gửi bằng chứng hiện trường")
        assignment = self._get_assignment(context, assignment_id)
        self._require_resource(context, WORKER_PERMISSION, assignment.zone_id)
        if not self._is_worker(assignment, context.user_id):
            raise FieldForbiddenError("bằng chứng phải thuộc phần việc của người gửi hoặc tổ")
        if assignment.state not in {"accepted", "active"}:
            raise FieldConflictError("cần nhận phần việc trước khi gửi bằng chứng")
        if self.file_store is None:
            raise FieldDependencyUnavailable("internal file store is not configured")
        if context.org_id is None:
            raise FieldDependencyUnavailable("organization context is not configured for file storage")
        if not content or len(content) > self.max_image_bytes:
            raise ValueError("dung lượng ảnh rỗng hoặc vượt giới hạn")
        if captured_at.utcoffset() is None:
            raise ValueError("thời điểm chụp phải có múi giờ")
        if not kind.strip() or len(kind) > 64:
            raise ValueError("loại bằng chứng không hợp lệ")
        mime = _sniff_image_mime(content)
        claimed_mime = content_type.split(";", 1)[0].strip().lower()
        if mime is None or claimed_mime != mime:
            raise ValueError("chỉ nhận ảnh JPEG, PNG hoặc WebP khớp nội dung")
        digest = sha256(content).hexdigest()
        with self.repository.transaction():
            existing = self.repository.find_evidence_idempotent(
                context.site_id, context.user_id, idempotency_key,
            )
            if existing is not None:
                if (existing.assignment_id, existing.kind, existing.digest, existing.captured_at) != (
                    assignment_id, kind, digest, captured_at,
                ):
                    raise FieldConflictError("khóa idempotency đã được dùng cho nội dung khác")
                return existing
            try:
                stored = self.file_store.put_file(
                    context.site_id, context.org_id, purpose="mobile_evidence", content=content,
                    mime=mime, digest=digest, size_bytes=len(content), idempotency_key=idempotency_key,
                )
            except FieldDependencyUnavailable:
                raise
            except Exception as exc:
                raise FieldDependencyUnavailable("internal file store could not persist evidence") from exc
            if (stored.mime, stored.size_bytes, stored.digest) != (mime, len(content), digest):
                raise FieldDependencyUnavailable("internal file store returned mismatched file metadata")
            evidence = FieldEvidence(
                id=uuid4(), site_id=context.site_id, assignment_id=assignment.id, zone_id=assignment.zone_id,
                file_id=stored.id, kind=kind, captured_at=captured_at, uploaded_by_id=context.user_id,
                digest=digest, size_bytes=len(content), mime=mime, idempotency_key=idempotency_key,
            )
            self.repository.put_evidence(evidence)
            saved = self.repository.find_evidence_idempotent(
                context.site_id, context.user_id, idempotency_key,
            )
            if saved is None:
                raise FieldDependencyUnavailable("evidence could not be read after persistence")
            if (saved.assignment_id, saved.kind, saved.digest, saved.size_bytes, saved.mime, saved.captured_at) != (
                assignment_id, kind, digest, len(content), mime, captured_at,
            ):
                raise FieldConflictError("khóa idempotency đã được dùng cho nội dung khác")
            return saved

    def inspect_assignment(
        self, context: FieldAccessContext, assignment_id: UUID, *, verdict: str,
        checklist: dict[str, object],
    ) -> InspectionOutcome:
        if verdict not in {"passed", "failed"}:
            raise ValueError("kết quả kiểm tra không hợp lệ")
        if not checklist:
            raise ValueError("cần có tiêu chí kiểm tra")
        self._require_session_site(context)
        if not self._has_site_or_zone_grant(context, INSPECT_PERMISSION):
            raise FieldForbiddenError("không có quyền kiểm tra tại chỗ")
        provider = self._work_provider()
        assignment = self._get_assignment(context, assignment_id)
        self._require_resource(context, INSPECT_PERMISSION, assignment.zone_id)
        if (
            not hasattr(provider, "was_performer") or not hasattr(provider, "record_inspection")
            or not hasattr(provider, "list_inspections") or not hasattr(provider, "is_ready_for_inspection")
        ):
            raise FieldDependencyUnavailable("cleaning inspection provider is not configured")
        if provider.was_performer(context.site_id, assignment.order_id, context.user_id):
            raise FieldForbiddenError("người đã thực hiện phần việc không được tự kiểm tra")
        if not provider.is_ready_for_inspection(context.site_id, assignment.order_id):
            raise FieldConflictError("bằng chứng bắt buộc chưa đồng bộ đầy đủ để kiểm tra")
        current = provider.record_inspection(
            context.site_id, assignment.id, inspector_id=context.user_id, verdict=verdict,
            checklist=checklist, at=context.now,
        )
        history = provider.list_inspections(context.site_id, assignment.order_id)
        if not history or current not in history or current.inspector_id != context.user_id:
            raise FieldDependencyUnavailable("cleaning inspection service returned incomplete history")
        first = min(history, key=lambda row: row.attempt)
        return InspectionOutcome(inspection=current, first_inspection=first)

    def offline_package(self, context: FieldAccessContext) -> OfflinePackage:
        if context.device_id is None:
            raise FieldDependencyUnavailable("verified device is not available in access context")
        assignments = self.list_assignments(context)
        with self.repository.transaction():
            for assignment in assignments:
                self.repository.put_downloaded_assignment(
                    context.site_id, context.user_id, context.device_id, assignment.id, assignment.ver,
                    generated_at=context.now,
                )
        return OfflinePackage(context.site_id, context.user_id, context.device_id, context.now, tuple(assignments))

    def sync_operation(
        self, context: FieldAccessContext, *, client_id: UUID, operation: OfflineOperation,
    ) -> SyncResult:
        if context.device_id is None:
            raise FieldDependencyUnavailable("verified device is not available in access context")
        if client_id != context.device_id:
            return SyncResult(operation.op_id, "rejected", "client does not match the authenticated device")
        if operation.happened_at.utcoffset() is None:
            return SyncResult(operation.op_id, "rejected", "operation time must include a timezone")
        body_hash = sha256(json.dumps(
            {
                "assignment_id": str(operation.assignment_id), "base_ver": operation.base_ver,
                "kind": operation.kind, "payload": operation.payload,
                "happened_at": operation.happened_at.isoformat(),
            }, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        ).encode("utf-8")).hexdigest()
        receipt_key = (context.site_id, context.user_id, client_id, operation.op_id)
        with self.repository.transaction():
            old_receipt = self.repository.find_sync_receipt(receipt_key)
            if old_receipt is not None:
                try:
                    downloaded_ver, _ = self._authorize_sync_operation(context, client_id, operation)
                except FieldForbiddenError as exc:
                    return SyncResult(operation.op_id, "rejected", str(exc), code=exc.code)
                except FieldNotFoundError as exc:
                    return SyncResult(operation.op_id, "rejected", str(exc))
                if downloaded_ver is None:
                    return SyncResult(operation.op_id, "rejected", "assignment was not downloaded by this device")
                if old_receipt.body_hash != body_hash:
                    return SyncResult(
                        operation.op_id, "conflict", "idempotency key was reused with a different payload",
                        replayed=True,
                    )
                return SyncResult(
                    operation.op_id, old_receipt.state,
                    old_receipt.result.get("reason") if isinstance(old_receipt.result.get("reason"), str) else None,
                    old_receipt.result.get("current_ver") if isinstance(old_receipt.result.get("current_ver"), int) else None,
                    old_receipt.result.get("result") if isinstance(old_receipt.result.get("result"), dict) else None,
                    replayed=True,
                    code=old_receipt.result.get("code") if isinstance(old_receipt.result.get("code"), str) else None,
                )
            return self._apply_sync_operation(context, client_id, operation, body_hash, receipt_key)

    def _apply_sync_operation(
        self, context: FieldAccessContext, client_id: UUID, operation: OfflineOperation,
        body_hash: str, receipt_key: tuple[UUID, UUID, UUID, UUID],
    ) -> SyncResult:
        current_ver: int | None = None
        try:
            downloaded_ver, assignment = self._authorize_sync_operation(context, client_id, operation)
            if downloaded_ver is None:
                return self._save_sync_result(
                    context, client_id, operation, body_hash, receipt_key, "rejected",
                    reason="assignment was not downloaded by this device",
                )
            assert assignment is not None
            current_ver = assignment.ver
            if operation.base_ver != downloaded_ver or operation.base_ver != assignment.ver:
                return self._save_sync_result(
                    context, client_id, operation, body_hash, receipt_key, "conflict",
                    reason="assignment version changed", current_ver=current_ver,
                )
            if operation.happened_at > context.now + timedelta(minutes=5):
                raise ValueError("operation time is too far in the future")
            first_downloaded_at = self.repository.get_downloaded_assignment_at(
                context.site_id, context.user_id, client_id, operation.assignment_id,
            )
            last_downloaded_at = self.repository.get_last_downloaded_assignment_at(
                context.site_id, context.user_id, client_id, operation.assignment_id,
            )
            if first_downloaded_at is not None and operation.happened_at < first_downloaded_at:
                raise ValueError("operation time predates the downloaded package")
            if (
                last_downloaded_at is not None
                and operation.happened_at >= last_downloaded_at
                and operation.happened_at - last_downloaded_at > self.max_offline_age
            ):
                raise ValueError("offline package has expired")
            last_happened_at = self.repository.last_happened_at(
                context.site_id, assignment.id, context.user_id, operation.kind,
            )
            if last_happened_at is not None and operation.happened_at < last_happened_at:
                raise ValueError("operation time is older than an already recorded operation")
            result_data: dict[str, object]
            if operation.kind in {"accept", "reject"}:
                reason = operation.payload.get("reason")
                if reason is not None and not isinstance(reason, str):
                    raise ValueError("rejection reason must be text")
                updated = self.respond_to_assignment(
                    context, assignment.id, decision="accepted" if operation.kind == "accept" else "rejected",
                    expected_ver=operation.base_ver, reason=reason,
                )
                current_ver = updated.ver
                result_data = {"assignment_id": str(updated.id), "ver": updated.ver, "state": updated.state}
            elif operation.kind == "checkin":
                checkpoint_code = operation.payload.get("checkpoint_code")
                if not isinstance(checkpoint_code, str):
                    raise ValueError("checkpoint_code is required")
                checkin = self._check_in_at(
                    context, assignment.id, checkpoint_code=checkpoint_code, at=operation.happened_at,
                )
                result_data = {"checkin_id": str(checkin.id), "checkpoint_id": str(checkin.checkpoint_id)}
            elif operation.kind == "evidence":
                encoded = operation.payload.get("content_base64")
                content_type = operation.payload.get("content_type")
                kind = operation.payload.get("evidence_kind")
                if not isinstance(encoded, str) or not isinstance(content_type, str) or not isinstance(kind, str):
                    raise ValueError("evidence operation requires content_base64, content_type and evidence_kind")
                if len(encoded) > ((self.max_image_bytes + 2) // 3) * 4:
                    raise ValueError("dung lượng ảnh vượt giới hạn")
                try:
                    content = base64.b64decode(encoded, validate=True)
                except (binascii.Error, ValueError) as exc:
                    raise ValueError("evidence content is not valid base64") from exc
                evidence = self.submit_evidence(
                    context, assignment.id, content=content, content_type=content_type, kind=kind,
                    captured_at=operation.happened_at, idempotency_key=operation.op_id,
                )
                result_data = {
                    "evidence_id": str(evidence.id), "file_id": str(evidence.file_id),
                    "digest": evidence.digest, "size_bytes": evidence.size_bytes, "mime": evidence.mime,
                }
            else:
                raise ValueError("unsupported offline operation kind")
            self.repository.set_last_happened_at(
                context.site_id, assignment.id, context.user_id, operation.kind, operation.happened_at,
            )
            self.repository.put_downloaded_assignment(
                context.site_id, context.user_id, client_id, assignment.id, current_ver,
            )
            return self._save_sync_result(
                context, client_id, operation, body_hash, receipt_key, "accepted",
                current_ver=current_ver, result=result_data,
            )
        except FieldDependencyUnavailable:
            raise
        except FieldForbiddenError as exc:
            return self._save_sync_result(
                context, client_id, operation, body_hash, receipt_key, "rejected", reason=str(exc), code=exc.code,
            )
        except FieldNotFoundError as exc:
            return self._save_sync_result(
                context, client_id, operation, body_hash, receipt_key, "rejected", reason=str(exc),
            )
        except FieldConflictError as exc:
            assignment = self.work.get_assignment(context.site_id, operation.assignment_id) if self.work else None
            return self._save_sync_result(
                context, client_id, operation, body_hash, receipt_key, "conflict", reason=str(exc),
                current_ver=assignment.ver if assignment else current_ver,
            )
        except ValueError as exc:
            return self._save_sync_result(
                context, client_id, operation, body_hash, receipt_key, "rejected", reason=str(exc),
            )

    def _authorize_sync_operation(
        self, context: FieldAccessContext, client_id: UUID, operation: OfflineOperation,
    ) -> tuple[int | None, FieldAssignment | None]:
        """Recheck live worker access before either applying or replaying a sync operation."""
        self._require_session_site(context)
        if not self._has_site_or_zone_grant(context, WORKER_PERMISSION):
            raise FieldForbiddenError("worker grant is no longer active", code="access_revoked")
        downloaded_ver = self.repository.get_downloaded_assignment(
            context.site_id, context.user_id, client_id, operation.assignment_id,
        )
        if downloaded_ver is None:
            return None, None
        assignment = self._get_assignment(context, operation.assignment_id)
        self._require_resource(context, WORKER_PERMISSION, assignment.zone_id)
        if not self._is_worker(assignment, context.user_id):
            raise FieldForbiddenError(
                "assignment was reassigned or is outside the worker's team", code="assignment_reassigned",
            )
        return downloaded_ver, assignment

    def _save_sync_result(
        self, context: FieldAccessContext, client_id: UUID, operation: OfflineOperation,
        body_hash: str, receipt_key: tuple[UUID, UUID, UUID, UUID], state: str, *,
        reason: str | None = None, current_ver: int | None = None,
        result: dict[str, object] | None = None, code: str | None = None,
    ) -> SyncResult:
        response = SyncResult(operation.op_id, state, reason, current_ver, result, replayed=False, code=code)
        receipt = SyncReceipt(
            site_id=context.site_id, actor_id=context.user_id, client_id=client_id, op_id=operation.op_id,
            assignment_id=operation.assignment_id, base_ver=operation.base_ver, kind=operation.kind,
            body_hash=body_hash, happened_at=operation.happened_at, received_at=context.now,
            state=state,
            result={"reason": reason, "current_ver": current_ver, "result": result, "code": code},
        )
        self.repository.put_sync_receipt(receipt_key, receipt)
        return response


def _sniff_image_mime(content: bytes) -> str | None:
    if content.startswith(b"\xff\xd8\xff") and content.endswith(b"\xff\xd9"):
        return "image/jpeg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    return None


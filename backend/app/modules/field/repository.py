"""Field repository contract and in-memory adapter for isolated UC 04 tests."""

from __future__ import annotations

from contextlib import AbstractContextManager, contextmanager
from datetime import datetime
from threading import RLock
from typing import Protocol
from uuid import UUID

from .domain import (
    Checkpoint, FieldCheckin, FieldConflictError, FieldEvidence, FieldInspection, FieldRuleError, SyncReceipt,
)


class FieldRepository(Protocol):
    def transaction(self) -> AbstractContextManager[None]: ...
    def put_checkpoint(self, checkpoint: Checkpoint) -> None: ...
    def get_checkpoint_by_code(self, site_id: UUID, code: str) -> Checkpoint | None: ...
    def put_checkin(self, checkin: FieldCheckin) -> None: ...
    def find_checkin(self, site_id: UUID, assignment_id: UUID, checkpoint_id: UUID) -> FieldCheckin | None: ...
    def list_checkins(self, site_id: UUID, assignment_id: UUID) -> list[FieldCheckin]: ...
    def put_evidence(self, evidence: FieldEvidence) -> None: ...
    def find_evidence_idempotent(self, site_id: UUID, actor_id: UUID, key: UUID) -> FieldEvidence | None: ...
    def list_evidence(self, site_id: UUID, assignment_id: UUID) -> list[FieldEvidence]: ...
    def put_inspection(self, inspection: FieldInspection) -> None: ...
    def list_inspections(self, site_id: UUID, order_id: UUID) -> list[FieldInspection]: ...
    def find_sync_receipt(self, key: tuple[UUID, UUID, UUID, UUID]) -> SyncReceipt | None: ...
    def put_sync_receipt(self, key: tuple[UUID, UUID, UUID, UUID], receipt: SyncReceipt) -> None: ...
    def last_happened_at(self, site_id: UUID, assignment_id: UUID, actor_id: UUID, kind: str) -> datetime | None: ...
    def set_last_happened_at(
        self, site_id: UUID, assignment_id: UUID, actor_id: UUID, kind: str, happened_at: datetime,
    ) -> None: ...
    def put_downloaded_assignment(
        self, site_id: UUID, actor_id: UUID, client_id: UUID, assignment_id: UUID, ver: int,
        generated_at: datetime | None = None,
    ) -> None: ...
    def get_downloaded_assignment(self, site_id: UUID, actor_id: UUID, client_id: UUID, assignment_id: UUID) -> int | None: ...
    def get_downloaded_assignment_at(
        self, site_id: UUID, actor_id: UUID, client_id: UUID, assignment_id: UUID,
    ) -> datetime | None: ...
    def get_last_downloaded_assignment_at(
        self, site_id: UUID, actor_id: UUID, client_id: UUID, assignment_id: UUID,
    ) -> datetime | None: ...


class InMemoryFieldRepository:
    """Small atomic adapter; production storage must preserve these unique keys."""

    def __init__(self) -> None:
        self._lock = RLock()
        self.checkpoints: dict[tuple[UUID, UUID], Checkpoint] = {}
        self.checkins: dict[tuple[UUID, UUID], FieldCheckin] = {}
        self.evidence: dict[tuple[UUID, UUID], FieldEvidence] = {}
        self.evidence_idempotency: dict[tuple[UUID, UUID, UUID], FieldEvidence] = {}
        self.inspections: dict[tuple[UUID, UUID], FieldInspection] = {}
        self.sync_receipts: dict[tuple[UUID, UUID, UUID, UUID], SyncReceipt] = {}
        self.assignment_happened_at: dict[tuple[UUID, UUID, UUID, str], datetime] = {}
        self.downloaded_assignments: dict[
            tuple[UUID, UUID, UUID, UUID], tuple[int, datetime | None, datetime | None]
        ] = {}
        self._zone_sites: dict[UUID, UUID] = {}
        self._checkpoint_sites: dict[UUID, UUID] = {}
        self._assignment_sites: dict[UUID, UUID] = {}
        self._order_sites: dict[UUID, UUID] = {}

    @staticmethod
    def _claim_site(owners: dict[UUID, UUID], row_id: UUID, site_id: UUID, label: str) -> None:
        owner_site = owners.get(row_id)
        if owner_site is not None and owner_site != site_id:
            raise FieldRuleError(f"{label} không thuộc cơ sở này")
        owners.setdefault(row_id, site_id)

    @contextmanager
    def transaction(self) -> AbstractContextManager[None]:
        """Match PostgreSQL rollback behavior while retaining the serial test lock."""
        with self._lock:
            names = (
                "checkpoints", "checkins", "evidence", "evidence_idempotency", "inspections",
                "sync_receipts", "assignment_happened_at", "downloaded_assignments",
                "_zone_sites", "_checkpoint_sites", "_assignment_sites", "_order_sites",
            )
            before = {name: getattr(self, name).copy() for name in names}
            try:
                yield
            except Exception:
                for name, value in before.items():
                    setattr(self, name, value)
                raise

    def put_checkpoint(self, checkpoint: Checkpoint) -> None:
        key = (checkpoint.site_id, checkpoint.id)
        current = self.checkpoints.get(key)
        if current is not None and current.zone_id != checkpoint.zone_id:
            raise FieldConflictError("checkpoint zone is immutable")
        if any(row.id == checkpoint.id and owner_site != checkpoint.site_id
               for (owner_site, _), row in self.checkpoints.items()):
            raise FieldConflictError("checkpoint ID is already used by another site")
        if any(site == checkpoint.site_id and row.code == checkpoint.code and row.id != checkpoint.id
               for (site, _), row in self.checkpoints.items()):
            raise FieldConflictError("checkpoint code already exists at this site")
        self._claim_site(self._zone_sites, checkpoint.zone_id, checkpoint.site_id, "vùng của QR")
        self._claim_site(self._checkpoint_sites, checkpoint.id, checkpoint.site_id, "QR")
        self.checkpoints[key] = checkpoint

    def get_checkpoint_by_code(self, site_id: UUID, code: str) -> Checkpoint | None:
        return next((row for (owner_site, _), row in self.checkpoints.items()
                     if owner_site == site_id and row.code == code), None)

    def put_checkin(self, checkin: FieldCheckin) -> None:
        self._claim_site(self._assignment_sites, checkin.assignment_id, checkin.site_id, "phần việc check-in")
        self._claim_site(self._checkpoint_sites, checkin.checkpoint_id, checkin.site_id, "QR check-in")
        if self.find_checkin(checkin.site_id, checkin.assignment_id, checkin.checkpoint_id) is not None:
            return
        key = (checkin.site_id, checkin.id)
        if key not in self.checkins and any(existing.id == checkin.id for existing in self.checkins.values()):
            raise FieldConflictError("check-in ID is already used by another site")
        current = self.checkins.get(key)
        if current is not None and (current.assignment_id, current.checkpoint_id) != (
            checkin.assignment_id, checkin.checkpoint_id,
        ):
            raise FieldConflictError("check-in assignment and checkpoint are immutable")
        self.checkins.setdefault(key, checkin)

    def find_checkin(self, site_id: UUID, assignment_id: UUID, checkpoint_id: UUID) -> FieldCheckin | None:
        return next((row for row in self.checkins.values()
                     if row.site_id == site_id and row.assignment_id == assignment_id
                     and row.checkpoint_id == checkpoint_id), None)

    def list_checkins(self, site_id: UUID, assignment_id: UUID) -> list[FieldCheckin]:
        return [row for (owner_site, _), row in self.checkins.items()
                if owner_site == site_id and row.assignment_id == assignment_id]

    def put_evidence(self, evidence: FieldEvidence) -> None:
        self._claim_site(self._assignment_sites, evidence.assignment_id, evidence.site_id, "phần việc bằng chứng")
        self._claim_site(self._zone_sites, evidence.zone_id, evidence.site_id, "vùng bằng chứng")
        idempotency_key = (evidence.site_id, evidence.uploaded_by_id, evidence.idempotency_key)
        if idempotency_key in self.evidence_idempotency:
            return
        if any(row.site_id == evidence.site_id and row.assignment_id == evidence.assignment_id
               and row.file_id == evidence.file_id and row.kind == evidence.kind
               for row in self.evidence.values()):
            raise FieldConflictError("file and evidence kind already exist for this assignment")
        key = (evidence.site_id, evidence.id)
        if key not in self.evidence and any(row.id == evidence.id for row in self.evidence.values()):
            raise FieldConflictError("evidence ID is already used by another site")
        current = self.evidence.get(key)
        if current is not None:
            if (current.assignment_id, current.zone_id, current.file_id) != (
                evidence.assignment_id, evidence.zone_id, evidence.file_id,
            ):
                raise FieldConflictError("evidence assignment, zone and file are immutable")
            return
        self.evidence[key] = evidence
        self.evidence_idempotency[idempotency_key] = evidence

    def find_evidence_idempotent(self, site_id: UUID, actor_id: UUID, key: UUID) -> FieldEvidence | None:
        return self.evidence_idempotency.get((site_id, actor_id, key))

    def list_evidence(self, site_id: UUID, assignment_id: UUID) -> list[FieldEvidence]:
        return [row for (owner_site, _), row in self.evidence.items()
                if owner_site == site_id and row.assignment_id == assignment_id]

    def put_inspection(self, inspection: FieldInspection) -> None:
        self._claim_site(self._order_sites, inspection.order_id, inspection.site_id, "phiếu kiểm tra")
        key = (inspection.site_id, inspection.id)
        if key not in self.inspections and any(row.id == inspection.id for row in self.inspections.values()):
            raise FieldConflictError("inspection ID is already used by another site")
        current = self.inspections.get(key)
        if current is not None:
            if (current.order_id, current.attempt) != (inspection.order_id, inspection.attempt):
                raise FieldConflictError("inspection order and attempt are immutable")
            return
        if any(row.site_id == inspection.site_id and row.order_id == inspection.order_id
               and row.attempt == inspection.attempt for row in self.inspections.values()):
            raise FieldConflictError("inspection attempt already exists")
        self.inspections.setdefault(key, inspection)

    def list_inspections(self, site_id: UUID, order_id: UUID) -> list[FieldInspection]:
        return sorted((row for row in self.inspections.values()
                       if row.site_id == site_id and row.order_id == order_id),
                      key=lambda row: (row.attempt, row.id.int))

    def find_sync_receipt(self, key: tuple[UUID, UUID, UUID, UUID]) -> SyncReceipt | None:
        return self.sync_receipts.get(key)

    def put_sync_receipt(self, key: tuple[UUID, UUID, UUID, UUID], receipt: SyncReceipt) -> None:
        if key != (receipt.site_id, receipt.actor_id, receipt.client_id, receipt.op_id):
            raise FieldRuleError("sync receipt key does not match its site and actor scope")
        self._claim_site(self._assignment_sites, receipt.assignment_id, receipt.site_id, "phần việc biên nhận")
        self.sync_receipts.setdefault(key, receipt)

    def last_happened_at(self, site_id: UUID, assignment_id: UUID, actor_id: UUID, kind: str) -> datetime | None:
        return self.assignment_happened_at.get((site_id, assignment_id, actor_id, kind))

    def set_last_happened_at(
        self, site_id: UUID, assignment_id: UUID, actor_id: UUID, kind: str, happened_at: datetime,
    ) -> None:
        self._claim_site(self._assignment_sites, assignment_id, site_id, "phần việc ngoại tuyến")
        key = (site_id, assignment_id, actor_id, kind)
        previous = self.assignment_happened_at.get(key)
        self.assignment_happened_at[key] = max(previous, happened_at) if previous is not None else happened_at

    def put_downloaded_assignment(
        self, site_id: UUID, actor_id: UUID, client_id: UUID, assignment_id: UUID, ver: int,
        generated_at: datetime | None = None,
    ) -> None:
        self._claim_site(self._assignment_sites, assignment_id, site_id, "phần việc đã tải")
        key = (site_id, actor_id, client_id, assignment_id)
        previous = self.downloaded_assignments.get(key)
        first_downloaded_at = previous[1] if previous and previous[1] is not None else generated_at
        last_downloaded_at = generated_at if generated_at is not None else (previous[2] if previous else None)
        self.downloaded_assignments[key] = (ver, first_downloaded_at, last_downloaded_at)

    def get_downloaded_assignment(
        self, site_id: UUID, actor_id: UUID, client_id: UUID, assignment_id: UUID,
    ) -> int | None:
        stored = self.downloaded_assignments.get((site_id, actor_id, client_id, assignment_id))
        return stored[0] if stored is not None else None

    def get_downloaded_assignment_at(
        self, site_id: UUID, actor_id: UUID, client_id: UUID, assignment_id: UUID,
    ) -> datetime | None:
        stored = self.downloaded_assignments.get((site_id, actor_id, client_id, assignment_id))
        return stored[1] if stored is not None else None

    def get_last_downloaded_assignment_at(
        self, site_id: UUID, actor_id: UUID, client_id: UUID, assignment_id: UUID,
    ) -> datetime | None:
        stored = self.downloaded_assignments.get((site_id, actor_id, client_id, assignment_id))
        return stored[2] if stored is not None else None


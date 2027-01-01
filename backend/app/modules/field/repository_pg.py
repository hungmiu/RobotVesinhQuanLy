"""PostgreSQL adapter for the site scoped mobile field repository."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from hashlib import sha256
from typing import Iterator
from uuid import UUID

from psycopg import Connection
from psycopg.errors import (
    CheckViolation,
    DataError,
    DeadlockDetected,
    ExclusionViolation,
    ForeignKeyViolation,
    InsufficientPrivilege,
    IntegrityError,
    InterfaceError,
    InternalError,
    InvalidTextRepresentation,
    LockNotAvailable,
    NotNullViolation,
    OperationalError,
    ProgrammingError,
    QueryCanceled,
    SerializationFailure,
    UniqueViolation,
)
from psycopg.types.json import Jsonb

from app.core.pg import (
    DatabaseConflictError,
    DatabaseConstraintError,
    DatabaseReferenceError,
    DatabaseUnavailableError,
)
from .domain import (
    Checkpoint, FieldCheckin, FieldConflictError, FieldEvidence, FieldInspection, FieldRuleError, SyncReceipt,
)
from .repository import FieldRepository
from .service import (
    FieldDependencyUnavailable,
    FieldNotFoundError,
)


_CHECKPOINT_COLUMNS = "id, site_id, zone_id, code, lower(valid), upper(valid), state"
_CHECKIN_COLUMNS = (
    "id, site_id, assignment_id, checkpoint_id, actor_user_id, device_id, method, at, received_at, ver"
)
_EVIDENCE_COLUMNS = (
    "id, site_id, assignment_id, zone_id, file_id, kind, captured_at, uploaded_by_id, "
    "digest, size_bytes, mime, idempotency_key, state, ver"
)
_INSPECTION_COLUMNS = "id, site_id, order_id, attempt, inspector_id, verdict, checklist, at"
_RECEIPT_COLUMNS = (
    "site_id, actor_id, client_id, op_id, assignment_id, base_ver, kind, body_hash, happened_at, "
    "received_at, state, result"
)

_PSYCOPG_ERRORS = (
    UniqueViolation, ExclusionViolation, ForeignKeyViolation, CheckViolation, NotNullViolation,
    InvalidTextRepresentation, DataError, DeadlockDetected, SerializationFailure, LockNotAvailable,
    QueryCanceled, IntegrityError, OperationalError, InterfaceError, InternalError, ProgrammingError,
    InsufficientPrivilege,
)


class PgFieldRepository:
    """Persist UC 04 data in ``mobile`` while keeping all methods site scoped.

    ``connect`` may be the shared :class:`PgConnectionFactory`; each method then
    opens a SAVEPOINT inside an explicit repository transaction. The advisory
    lock on an offline receipt key serializes simultaneous replay requests before
    either request applies the operation.
    """

    def __init__(self, connect):
        self._connect = connect
        self._active: ContextVar[Connection | None] = ContextVar(f"field_pg_connection_{id(self)}", default=None)
        self._in_transaction: ContextVar[bool] = ContextVar(f"field_pg_transaction_{id(self)}", default=False)

    @contextmanager
    def _connection(self) -> Iterator[Connection]:
        active = self._active.get()
        try:
            if active is not None:
                with active.transaction():
                    yield active
                return
            with self._connect() as conn:
                # With PgConnectionFactory this is a savepoint when a service
                # transaction is active and a normal transaction otherwise.
                with conn.transaction():
                    yield conn
        except (FieldConflictError, FieldDependencyUnavailable, FieldNotFoundError, FieldRuleError):
            raise
        except (DatabaseConflictError, DatabaseReferenceError, DatabaseConstraintError,
                DatabaseUnavailableError, *_PSYCOPG_ERRORS) as error:
            self._raise_business_error(error)

    @contextmanager
    def transaction(self):
        """Run multiple calls atomically and let each repository call use a savepoint."""
        active = self._active.get()
        if active is not None:
            try:
                with active.transaction():
                    token = self._in_transaction.set(True)
                    try:
                        yield
                    finally:
                        self._in_transaction.reset(token)
            except _PSYCOPG_ERRORS as error:
                self._raise_business_error(error)
            return

        factory_transaction = getattr(self._connect, "transaction", None)
        if callable(factory_transaction):
            try:
                with factory_transaction():
                    token = self._in_transaction.set(True)
                    try:
                        yield
                    finally:
                        self._in_transaction.reset(token)
            except (DatabaseConflictError, DatabaseReferenceError, DatabaseConstraintError,
                    DatabaseUnavailableError, *_PSYCOPG_ERRORS) as error:
                self._raise_business_error(error)
            return

        try:
            with self._connect() as conn:
                token = self._active.set(conn)
                try:
                    with conn.transaction():
                        conn.execute("SET LOCAL lock_timeout = '5s'")
                        transaction_token = self._in_transaction.set(True)
                        try:
                            yield
                        finally:
                            self._in_transaction.reset(transaction_token)
                finally:
                    self._active.reset(token)
        except (DatabaseConflictError, DatabaseReferenceError, DatabaseConstraintError,
                DatabaseUnavailableError, *_PSYCOPG_ERRORS) as error:
            self._raise_business_error(error)

    @staticmethod
    def _raise_business_error(error: Exception) -> None:
        if isinstance(error, (DatabaseUnavailableError, DeadlockDetected, SerializationFailure,
                              LockNotAvailable, QueryCanceled, OperationalError, InterfaceError,
                              InternalError, ProgrammingError, InsufficientPrivilege)):
            retryable = isinstance(error, (DeadlockDetected, SerializationFailure, LockNotAvailable,
                                           QueryCanceled)) or (
                isinstance(error, DatabaseUnavailableError) and error.retryable
            )
            raise FieldDependencyUnavailable(
                "dịch vụ hiện trường tạm thời không khả dụng", retryable=retryable,
            ) from None
        if isinstance(error, (DatabaseConflictError, UniqueViolation, ExclusionViolation)):
            raise FieldConflictError("dữ liệu hiện trường đã tồn tại hoặc xung đột với khóa duy nhất") from None
        if isinstance(error, (DatabaseReferenceError, ForeignKeyViolation)):
            raise FieldRuleError("tham chiếu hiện trường không tồn tại hoặc không thuộc cơ sở") from None
        if isinstance(error, (DatabaseConstraintError, CheckViolation, NotNullViolation,
                              InvalidTextRepresentation, DataError, IntegrityError)):
            raise FieldRuleError("dữ liệu hiện trường không đáp ứng ràng buộc nghiệp vụ") from None
        raise error

    @staticmethod
    def _lock(conn: Connection, key: tuple[object, ...]) -> None:
        lock_id = int.from_bytes(sha256("\x1f".join(str(part) for part in key).encode("utf-8")).digest()[:8],
                                 "big", signed=True)
        conn.execute("select pg_advisory_xact_lock(%s)", (lock_id,))

    @staticmethod
    def _checkpoint(row) -> Checkpoint:
        return Checkpoint(row[0], row[1], row[2], row[3], row[4], row[5], row[6])

    @staticmethod
    def _checkin(row) -> FieldCheckin:
        return FieldCheckin(*row)

    @staticmethod
    def _evidence(row) -> FieldEvidence:
        return FieldEvidence(*row)

    @staticmethod
    def _inspection(row) -> FieldInspection:
        return FieldInspection(*row)

    @staticmethod
    def _receipt(row) -> SyncReceipt:
        return SyncReceipt(*row)

    def put_checkpoint(self, checkpoint: Checkpoint) -> None:
        with self._connection() as conn:
            row = conn.execute(
                "insert into mobile.checkpoints(id,site_id,zone_id,code,valid,state) "
                "values (%s,%s,%s,%s,tstzrange(%s,%s,'[)'),%s) "
                "on conflict (site_id,id) do update set code=excluded.code, "
                "valid=excluded.valid, state=excluded.state "
                "where mobile.checkpoints.site_id=excluded.site_id "
                "and mobile.checkpoints.zone_id=excluded.zone_id returning id",
                (checkpoint.id, checkpoint.site_id, checkpoint.zone_id, checkpoint.code,
                 checkpoint.valid_from, checkpoint.valid_to, checkpoint.state),
            ).fetchone()
        if row is None:
            raise FieldConflictError("mã QR không thể chuyển cơ sở hoặc vùng")

    def get_checkpoint_by_code(self, site_id: UUID, code: str) -> Checkpoint | None:
        with self._connection() as conn:
            row = conn.execute(
                f"select {_CHECKPOINT_COLUMNS} from mobile.checkpoints where site_id=%s and code=%s",
                (site_id, code),
            ).fetchone()
        return self._checkpoint(row) if row is not None else None

    def put_checkin(self, checkin: FieldCheckin) -> None:
        with self._connection() as conn:
            row = conn.execute(
                "insert into mobile.checkins(id,site_id,assignment_id,checkpoint_id,actor_user_id,device_id,method,at,received_at,ver) "
                "values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict do nothing returning id",
                (checkin.id, checkin.site_id, checkin.assignment_id, checkin.checkpoint_id,
                 checkin.actor_user_id, checkin.device_id, checkin.method, checkin.at,
                 checkin.received_at, checkin.ver),
            ).fetchone()
            if row is None:
                existing = conn.execute(
                    "select id from mobile.checkins where site_id=%s and assignment_id=%s and checkpoint_id=%s",
                    (checkin.site_id, checkin.assignment_id, checkin.checkpoint_id),
                ).fetchone()
                if existing is None:
                    raise FieldConflictError("mã check-in đã được dùng ở phạm vi khác")

    def find_checkin(self, site_id: UUID, assignment_id: UUID, checkpoint_id: UUID) -> FieldCheckin | None:
        with self._connection() as conn:
            row = conn.execute(
                f"select {_CHECKIN_COLUMNS} from mobile.checkins "
                "where site_id=%s and assignment_id=%s and checkpoint_id=%s",
                (site_id, assignment_id, checkpoint_id),
            ).fetchone()
        return self._checkin(row) if row is not None else None

    def list_checkins(self, site_id: UUID, assignment_id: UUID) -> list[FieldCheckin]:
        with self._connection() as conn:
            rows = conn.execute(
                f"select {_CHECKIN_COLUMNS} from mobile.checkins "
                "where site_id=%s and assignment_id=%s order by insert_seq",
                (site_id, assignment_id),
            )
            return [self._checkin(row) for row in rows]

    def put_evidence(self, evidence: FieldEvidence) -> None:
        with self._connection() as conn:
            row = conn.execute(
                "insert into mobile.evidence(id,site_id,assignment_id,zone_id,file_id,kind,captured_at,uploaded_by_id,"
                "digest,size_bytes,mime,idempotency_key,state,ver) "
                "values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict do nothing returning id",
                (evidence.id, evidence.site_id, evidence.assignment_id, evidence.zone_id, evidence.file_id,
                 evidence.kind, evidence.captured_at, evidence.uploaded_by_id, evidence.digest,
                 evidence.size_bytes, evidence.mime, evidence.idempotency_key, evidence.state, evidence.ver),
            ).fetchone()
            if row is None:
                existing = conn.execute(
                    "select id from mobile.evidence where site_id=%s and uploaded_by_id=%s and idempotency_key=%s",
                    (evidence.site_id, evidence.uploaded_by_id, evidence.idempotency_key),
                ).fetchone()
                duplicate_file = conn.execute(
                    "select id from mobile.evidence where site_id=%s and assignment_id=%s and file_id=%s and kind=%s",
                    (evidence.site_id, evidence.assignment_id, evidence.file_id, evidence.kind),
                ).fetchone()
                if existing is None and duplicate_file is None:
                    raise FieldConflictError("mã bằng chứng đã được dùng ở phạm vi khác")
                if existing is None:
                    raise FieldConflictError("tệp và loại bằng chứng đã tồn tại cho phần việc")

    def find_evidence_idempotent(self, site_id: UUID, actor_id: UUID, key: UUID) -> FieldEvidence | None:
        with self._connection() as conn:
            row = conn.execute(
                f"select {_EVIDENCE_COLUMNS} from mobile.evidence "
                "where site_id=%s and uploaded_by_id=%s and idempotency_key=%s",
                (site_id, actor_id, key),
            ).fetchone()
        return self._evidence(row) if row is not None else None

    def list_evidence(self, site_id: UUID, assignment_id: UUID) -> list[FieldEvidence]:
        with self._connection() as conn:
            rows = conn.execute(
                f"select {_EVIDENCE_COLUMNS} from mobile.evidence "
                "where site_id=%s and assignment_id=%s order by insert_seq",
                (site_id, assignment_id),
            )
            return [self._evidence(row) for row in rows]

    def put_inspection(self, inspection: FieldInspection) -> None:
        with self._connection() as conn:
            row = conn.execute(
                "insert into clean.inspections(id,site_id,order_id,attempt,inspector_id,verdict,checklist,at) "
                "values (%s,%s,%s,%s,%s,%s,%s,%s) on conflict do nothing returning id",
                (inspection.id, inspection.site_id, inspection.order_id, inspection.attempt,
                 inspection.inspector_id, inspection.verdict, Jsonb(inspection.checklist), inspection.at),
            ).fetchone()
            if row is None:
                existing = conn.execute(
                    "select id from clean.inspections where site_id=%s and id=%s",
                    (inspection.site_id, inspection.id),
                ).fetchone()
                duplicate_attempt = conn.execute(
                    "select id from clean.inspections where site_id=%s and order_id=%s and attempt=%s",
                    (inspection.site_id, inspection.order_id, inspection.attempt),
                ).fetchone()
                if duplicate_attempt is not None and duplicate_attempt[0] != inspection.id:
                    raise FieldConflictError("lần kiểm tra này đã được ghi nhận")
                if existing is None and duplicate_attempt is None:
                    raise FieldConflictError("mã kiểm tra đã được dùng ở phạm vi khác")

    def list_inspections(self, site_id: UUID, order_id: UUID) -> list[FieldInspection]:
        with self._connection() as conn:
            rows = conn.execute(
                f"select {_INSPECTION_COLUMNS} from clean.inspections "
                "where site_id=%s and order_id=%s order by attempt, created_at, id",
                (site_id, order_id),
            )
            return [self._inspection(row) for row in rows]

    def find_sync_receipt(self, key: tuple[UUID, UUID, UUID, UUID]) -> SyncReceipt | None:
        site_id, actor_id, client_id, op_id = key
        with self._connection() as conn:
            if self._in_transaction.get():
                self._lock(conn, ("field-sync", site_id, actor_id, client_id, op_id))
            row = conn.execute(
                f"select {_RECEIPT_COLUMNS} from mobile.sync_ops "
                "where site_id=%s and actor_id=%s and client_id=%s and op_id=%s",
                key,
            ).fetchone()
        return self._receipt(row) if row is not None else None

    def put_sync_receipt(self, key: tuple[UUID, UUID, UUID, UUID], receipt: SyncReceipt) -> None:
        if key != (receipt.site_id, receipt.actor_id, receipt.client_id, receipt.op_id):
            raise FieldRuleError("biên nhận đồng bộ không khớp cơ sở, tài khoản hoặc thiết bị")
        with self._connection() as conn:
            if self._in_transaction.get():
                self._lock(conn, ("field-sync", *key))
            conn.execute(
                "insert into mobile.sync_ops(site_id,actor_id,client_id,op_id,assignment_id,base_ver,kind,"
                "body_hash,happened_at,received_at,state,result) values "
                "(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict do nothing",
                (receipt.site_id, receipt.actor_id, receipt.client_id, receipt.op_id, receipt.assignment_id,
                 receipt.base_ver, receipt.kind, receipt.body_hash,
                 receipt.happened_at, receipt.received_at, receipt.state, Jsonb(receipt.result)),
            )

    def last_happened_at(self, site_id: UUID, assignment_id: UUID, actor_id: UUID, kind: str) -> datetime | None:
        with self._connection() as conn:
            key = ("field-activity", site_id, assignment_id, actor_id, kind)
            if self._in_transaction.get():
                self._lock(conn, key)
            row = conn.execute(
                "select last_happened_at from mobile.assignment_activity "
                "where site_id=%s and assignment_id=%s and actor_id=%s and kind=%s",
                (site_id, assignment_id, actor_id, kind),
            ).fetchone()
        return row[0] if row is not None else None

    def set_last_happened_at(
        self, site_id: UUID, assignment_id: UUID, actor_id: UUID, kind: str, happened_at: datetime,
    ) -> None:
        with self._connection() as conn:
            self._lock(conn, ("field-activity", site_id, assignment_id, actor_id, kind))
            row = conn.execute(
                "insert into mobile.assignment_activity(site_id,assignment_id,actor_id,kind,last_happened_at) "
                "values (%s,%s,%s,%s,%s) on conflict (site_id,assignment_id,actor_id,kind) do update "
                "set last_happened_at=greatest(mobile.assignment_activity.last_happened_at,excluded.last_happened_at), "
                "ver=mobile.assignment_activity.ver+1 "
                "where mobile.assignment_activity.site_id=excluded.site_id returning id",
                (site_id, assignment_id, actor_id, kind, happened_at),
            ).fetchone()
        if row is None:
            raise FieldRuleError("không thể chuyển hoạt động hiện trường giữa các cơ sở")

    def put_downloaded_assignment(
        self, site_id: UUID, actor_id: UUID, client_id: UUID, assignment_id: UUID, ver: int,
        generated_at: datetime | None = None,
    ) -> None:
        with self._connection() as conn:
            self._lock(conn, ("field-download", site_id, actor_id, client_id, assignment_id))
            row = conn.execute(
                "insert into mobile.downloaded_assignments(site_id,actor_id,client_id,assignment_id,assignment_ver,"
                "first_downloaded_at,last_downloaded_at) values (%s,%s,%s,%s,%s,coalesce(%s,now()),coalesce(%s,now())) "
                "on conflict (site_id,actor_id,client_id,assignment_id) do update set "
                "assignment_ver=excluded.assignment_ver, "
                "last_downloaded_at=case when %s::timestamptz is null then mobile.downloaded_assignments.last_downloaded_at else excluded.last_downloaded_at end, "
                "ver=mobile.downloaded_assignments.ver+1 "
                "where mobile.downloaded_assignments.site_id=excluded.site_id returning id",
                (site_id, actor_id, client_id, assignment_id, ver, generated_at, generated_at, generated_at),
            ).fetchone()
        if row is None:
            raise FieldRuleError("không thể chuyển gói ngoại tuyến giữa các cơ sở")

    def get_downloaded_assignment(
        self, site_id: UUID, actor_id: UUID, client_id: UUID, assignment_id: UUID,
    ) -> int | None:
        with self._connection() as conn:
            row = conn.execute(
                "select assignment_ver from mobile.downloaded_assignments "
                "where site_id=%s and actor_id=%s and client_id=%s and assignment_id=%s",
                (site_id, actor_id, client_id, assignment_id),
            ).fetchone()
        return row[0] if row is not None else None

    def get_downloaded_assignment_at(
        self, site_id: UUID, actor_id: UUID, client_id: UUID, assignment_id: UUID,
    ) -> datetime | None:
        with self._connection() as conn:
            row = conn.execute(
                "select first_downloaded_at from mobile.downloaded_assignments "
                "where site_id=%s and actor_id=%s and client_id=%s and assignment_id=%s",
                (site_id, actor_id, client_id, assignment_id),
            ).fetchone()
        return row[0] if row is not None else None

    def get_last_downloaded_assignment_at(
        self, site_id: UUID, actor_id: UUID, client_id: UUID, assignment_id: UUID,
    ) -> datetime | None:
        with self._connection() as conn:
            row = conn.execute(
                "select last_downloaded_at from mobile.downloaded_assignments "
                "where site_id=%s and actor_id=%s and client_id=%s and assignment_id=%s",
                (site_id, actor_id, client_id, assignment_id),
            ).fetchone()
        return row[0] if row is not None else None

"""Small psycopg connection and transaction helpers shared by repositories."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

import psycopg
from psycopg import Connection, IsolationLevel
from psycopg.errors import CheckViolation, ForeignKeyViolation, UniqueViolation


class DatabaseConflictError(RuntimeError):
    """A unique key or business constraint prevented a write."""


class DatabaseReferenceError(RuntimeError):
    """A referenced row is missing or belongs to another scope."""


class DatabaseConstraintError(RuntimeError):
    """A database check constraint rejected the value."""


def _raise_safe_integrity_error(error: Exception) -> None:
    if isinstance(error, UniqueViolation):
        raise DatabaseConflictError("Dữ liệu đã tồn tại hoặc xung đột với khóa duy nhất") from None
    if isinstance(error, ForeignKeyViolation):
        raise DatabaseReferenceError("Tham chiếu dữ liệu không tồn tại hoặc không thuộc phạm vi hợp lệ") from None
    if isinstance(error, CheckViolation):
        raise DatabaseConstraintError("Dữ liệu không đáp ứng ràng buộc nghiệp vụ") from None
    raise error


class PgConnectionFactory:
    """Open short lived connections and reuse one connection inside transaction().

    A ContextVar keeps the transaction local to the current request/task while
    allowing repository methods to keep using ``with connect()``. Nested
    transactions use psycopg savepoints. Connections use READ COMMITTED.
    """

    def __init__(self, dsn: str):
        if dsn.startswith("postgresql+psycopg://"):
            dsn = "postgresql://" + dsn.removeprefix("postgresql+psycopg://")
        self.dsn = dsn
        self._active: ContextVar[Connection | None] = ContextVar(f"pg_connection_{id(self)}", default=None)

    def __call__(self):
        return self.connection()

    @contextmanager
    def connection(self) -> Iterator[Connection]:
        active = self._active.get()
        if active is not None:
            yield active
            return
        try:
            with psycopg.connect(self.dsn) as conn:
                conn.isolation_level = IsolationLevel.READ_COMMITTED
                yield conn
        except (UniqueViolation, ForeignKeyViolation, CheckViolation) as error:
            _raise_safe_integrity_error(error)

    @contextmanager
    def transaction(self) -> Iterator[Connection]:
        active = self._active.get()
        if active is not None:
            try:
                with active.transaction():
                    yield active
            except (UniqueViolation, ForeignKeyViolation, CheckViolation) as error:
                _raise_safe_integrity_error(error)
            return

        try:
            with psycopg.connect(self.dsn) as conn:
                conn.isolation_level = IsolationLevel.READ_COMMITTED
                token = self._active.set(conn)
                try:
                    with conn.transaction():
                        yield conn
                finally:
                    self._active.reset(token)
        except (UniqueViolation, ForeignKeyViolation, CheckViolation) as error:
            _raise_safe_integrity_error(error)


def connect_from_dsn(dsn: str) -> PgConnectionFactory:
    """Create a callable ``connect`` compatible with repository constructors."""
    return PgConnectionFactory(dsn)

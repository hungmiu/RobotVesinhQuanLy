import pytest
from psycopg.errors import (
    CheckViolation,
    DataError,
    DeadlockDetected,
    ExclusionViolation,
    ForeignKeyViolation,
    InsufficientPrivilege,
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

from app.core.pg import (
    DatabaseConflictError,
    DatabaseConstraintError,
    DatabaseReferenceError,
    DatabaseUnavailableError,
    _raise_safe_integrity_error,
)
from app.modules.field.repository_pg import PgFieldRepository
from app.modules.field.service import FieldConflictError, FieldDependencyUnavailable, FieldRuleError


@pytest.mark.parametrize("error", [UniqueViolation("private"), ExclusionViolation("private")])
def test_unique_database_errors_map_to_field_conflict_without_details(error):
    with pytest.raises(FieldConflictError) as mapped:
        PgFieldRepository._raise_business_error(error)
    assert "private" not in str(mapped.value)


@pytest.mark.parametrize(
    "error",
    [ForeignKeyViolation("private"), CheckViolation("private"), NotNullViolation("private"),
     InvalidTextRepresentation("private"), DataError("private")],
)
def test_reference_and_value_database_errors_map_to_field_rule_without_details(error):
    with pytest.raises(FieldRuleError) as mapped:
        PgFieldRepository._raise_business_error(error)
    assert "private" not in str(mapped.value)


@pytest.mark.parametrize(
    ("error", "retryable"),
    [
        (DeadlockDetected("private"), True),
        (SerializationFailure("private"), True),
        (LockNotAvailable("private"), True),
        (QueryCanceled("private"), True),
        (OperationalError("private"), False),
        (InterfaceError("private"), False),
        (InternalError("private"), False),
        (ProgrammingError("private"), False),
        (InsufficientPrivilege("private"), False),
    ],
)
def test_database_availability_errors_are_503_safe_and_not_retried_without_policy(error, retryable):
    with pytest.raises(FieldDependencyUnavailable) as mapped:
        PgFieldRepository._raise_business_error(error)
    assert mapped.value.retryable is retryable
    assert "private" not in str(mapped.value)


def test_shared_postgres_error_helper_maps_field_failure_classes():
    with pytest.raises(DatabaseConflictError):
        _raise_safe_integrity_error(UniqueViolation("private"))
    with pytest.raises(DatabaseReferenceError):
        _raise_safe_integrity_error(ForeignKeyViolation("private"))
    with pytest.raises(DatabaseConstraintError):
        _raise_safe_integrity_error(NotNullViolation("private"))
    with pytest.raises(DatabaseUnavailableError) as unavailable:
        _raise_safe_integrity_error(InterfaceError("private"))
    assert unavailable.value.retryable is False

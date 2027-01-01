import pytest
from psycopg.errors import (
    CheckViolation, DataError, DeadlockDetected, ExclusionViolation, ForeignKeyViolation,
    InsufficientPrivilege, IntegrityError, InterfaceError, InternalError, InvalidTextRepresentation,
    LockNotAvailable, NotNullViolation, OperationalError, ProgrammingError, QueryCanceled,
    SerializationFailure, UniqueViolation,
)

from app.core.pg import (
    DatabaseConflictError, DatabaseConstraintError, DatabaseReferenceError, DatabaseUnavailableError,
    _raise_safe_integrity_error,
)
from app.modules.contracts.domain import ContractsDependencyUnavailable, ContractsRuleError
from app.modules.contracts.repository_pg import PgContractsRepository


@pytest.mark.parametrize("error", [UniqueViolation("private"), ExclusionViolation("private")])
def test_conflict_errors_map_to_safe_contract_rule(error):
    with pytest.raises(ContractsRuleError) as mapped:
        PgContractsRepository._raise_business_error(error)
    assert "private" not in str(mapped.value)


@pytest.mark.parametrize(
    "error",
    [ForeignKeyViolation("private"), CheckViolation("private"), NotNullViolation("private"),
     InvalidTextRepresentation("private"), DataError("private"), IntegrityError("private")],
)
def test_reference_and_value_errors_map_to_safe_contract_rule(error):
    with pytest.raises(ContractsRuleError) as mapped:
        PgContractsRepository._raise_business_error(error)
    assert "private" not in str(mapped.value)


@pytest.mark.parametrize(
    "error",
    [DeadlockDetected("private"), SerializationFailure("private"), LockNotAvailable("private"),
     QueryCanceled("private"), OperationalError("private"), InterfaceError("private"),
     InternalError("private"), ProgrammingError("private"), InsufficientPrivilege("private")],
)
def test_database_availability_errors_map_to_safe_dependency_unavailable(error):
    with pytest.raises(ContractsDependencyUnavailable) as mapped:
        PgContractsRepository._raise_business_error(error)
    assert "private" not in str(mapped.value)


def test_shared_postgres_error_classes_keep_business_categories():
    with pytest.raises(DatabaseConflictError):
        _raise_safe_integrity_error(UniqueViolation("private"))
    with pytest.raises(DatabaseReferenceError):
        _raise_safe_integrity_error(ForeignKeyViolation("private"))
    with pytest.raises(DatabaseConstraintError):
        _raise_safe_integrity_error(CheckViolation("private"))
    with pytest.raises(DatabaseUnavailableError):
        _raise_safe_integrity_error(InterfaceError("private"))

import pytest
from psycopg.errors import (
    DataError,
    DeadlockDetected,
    InvalidTextRepresentation,
    NotNullViolation,
    OperationalError,
    SerializationFailure,
)

from app.core.pg import DatabaseConstraintError, DatabaseUnavailableError, _raise_safe_integrity_error
from app.modules.inventory.domain import InventoryRuleError
from app.modules.inventory.repository_pg import PgInventoryRepository
from app.modules.inventory.service import InventoryUnavailableError


@pytest.mark.parametrize(
    "error",
    [NotNullViolation("private not-null detail"), InvalidTextRepresentation("private cast detail"),
     DataError("private numeric overflow detail")],
)
def test_postgres_data_errors_become_safe_inventory_rule_errors(error):
    with pytest.raises(InventoryRuleError) as mapped:
        PgInventoryRepository._raise_business_error(error)
    assert "private" not in str(mapped.value)


@pytest.mark.parametrize(
    ("error", "retryable"),
    [
        (DeadlockDetected("private deadlock detail"), True),
        (SerializationFailure("private serialization detail"), True),
        (OperationalError("private connection detail"), False),
    ],
)
def test_postgres_transient_errors_become_safe_unavailable_errors(error, retryable):
    with pytest.raises(InventoryUnavailableError) as mapped:
        PgInventoryRepository._raise_business_error(error)
    assert mapped.value.retryable is retryable
    assert "private" not in str(mapped.value)


def test_shared_postgres_helper_maps_data_and_transient_errors():
    with pytest.raises(DatabaseConstraintError):
        _raise_safe_integrity_error(NotNullViolation("private"))
    with pytest.raises(DatabaseUnavailableError) as deadlock:
        _raise_safe_integrity_error(DeadlockDetected("private"))
    assert deadlock.value.retryable is True
    with pytest.raises(DatabaseUnavailableError) as outage:
        _raise_safe_integrity_error(OperationalError("private"))
    assert outage.value.retryable is False



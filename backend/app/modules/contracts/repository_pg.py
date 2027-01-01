"""PostgreSQL repository for contracts, obligations and customer settlements."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from hashlib import sha256
from typing import Iterator
from uuid import UUID, NAMESPACE_URL, uuid5

import psycopg
from psycopg import Connection
from psycopg.errors import (
    CheckViolation, DataError, DeadlockDetected, ExclusionViolation, ForeignKeyViolation,
    InsufficientPrivilege, IntegrityError, InterfaceError, InternalError,
    InvalidTextRepresentation, LockNotAvailable, NotNullViolation, OperationalError,
    ProgrammingError, QueryCanceled, SerializationFailure, UniqueViolation,
)
from psycopg.types.json import Jsonb

from app.core.pg import (
    DatabaseConflictError, DatabaseConstraintError, DatabaseReferenceError, DatabaseUnavailableError,
)
from app.modules.cleaning.domain import Cadence

from .domain import (
    Confirmation, Contract, ContractsDependencyUnavailable, ContractsRuleError, Customer,
    Obligation, ObligationState, Occurrence, OccurrenceState, Settlement, SettlementLine,
    SettlementState, Term, TermState, ZoneVersionRef,
)


def _numeric_18_4(value: Decimal, label: str) -> None:
    maximum = Decimal("99999999999999.9999")
    try:
        valid_scale = value.is_finite() and value == value.quantize(Decimal("0.0001"))
    except Exception:
        valid_scale = False
    if not valid_scale or abs(value) > maximum:
        raise ContractsRuleError(f"{label} không biểu diễn được chính xác trong numeric(18,4)")


def _cadence_json(cadence: Cadence) -> dict[str, object]:
    return {
        "freq": cadence.freq,
        "times": [item.isoformat() for item in cadence.times],
        "duration_seconds": int(cadence.duration.total_seconds()),
        "weekdays": list(cadence.weekdays),
    }


def _cadence_from_json(value: dict[str, object]) -> Cadence:
    return Cadence(
        str(value["freq"]), tuple(time.fromisoformat(str(item)) for item in value["times"]),
        timedelta(seconds=int(value["duration_seconds"])), tuple(int(item) for item in value.get("weekdays", ())),
    )


def _range_bounds(value) -> tuple[datetime | None, datetime | None]:
    return value.lower, value.upper


def _settlement_bounds(value) -> tuple[date, date]:
    return value.lower, value.upper - timedelta(days=1)


class PgContractsRepository:
    """Maps contracts domain rows to schema ``contract``.

    Repository calls use their own SAVEPOINT inside an enclosing service transaction.
    Reads are ordinary reads unless the service explicitly asks for a locked row.
    """

    def __init__(self, connect):
        self._connect = connect
        self._active: ContextVar[Connection | None] = ContextVar(f"contracts_pg_{id(self)}", default=None)

    @staticmethod
    def _raise_business_error(error: Exception) -> None:
        if isinstance(error, ContractsDependencyUnavailable):
            raise error
        if isinstance(error, (DatabaseUnavailableError, DeadlockDetected, SerializationFailure,
                              LockNotAvailable, QueryCanceled, OperationalError, InterfaceError,
                              InternalError, ProgrammingError, InsufficientPrivilege)):
            raise ContractsDependencyUnavailable("cơ sở dữ liệu hợp đồng tạm thời không khả dụng") from None
        if isinstance(error, (DatabaseConflictError, UniqueViolation, ExclusionViolation)):
            raise ContractsRuleError("dữ liệu hợp đồng đã tồn tại hoặc xung đột với bản ghi khác") from None
        if isinstance(error, (DatabaseReferenceError, ForeignKeyViolation)):
            raise ContractsRuleError("tham chiếu hợp đồng, cơ sở hoặc người dùng không thuộc phạm vi hợp lệ") from None
        if isinstance(error, (DatabaseConstraintError, CheckViolation, NotNullViolation,
                              InvalidTextRepresentation, DataError, IntegrityError)):
            raise ContractsRuleError("dữ liệu hợp đồng không đáp ứng ràng buộc nghiệp vụ") from None
        raise error

    @contextmanager
    def _connection(self, *, savepoint: bool = False) -> Iterator[Connection]:
        active = self._active.get()
        try:
            if active is not None:
                if savepoint:
                    with active.transaction():
                        yield active
                else:
                    yield active
                return
            with self._connect() as conn:
                if savepoint:
                    with conn.transaction():
                        yield conn
                else:
                    yield conn
        except (DatabaseConflictError, DatabaseConstraintError, DatabaseReferenceError,
                DatabaseUnavailableError, UniqueViolation, ExclusionViolation, ForeignKeyViolation,
                CheckViolation, NotNullViolation, InvalidTextRepresentation, DataError, IntegrityError,
                DeadlockDetected, SerializationFailure, LockNotAvailable, QueryCanceled, OperationalError,
                InterfaceError, InternalError, ProgrammingError, InsufficientPrivilege) as error:
            self._raise_business_error(error)

    @contextmanager
    def atomic(self):
        transaction_factory = getattr(self._connect, "transaction", None)
        if callable(transaction_factory):
            try:
                with transaction_factory():
                    yield
            except (DatabaseConflictError, DatabaseConstraintError, DatabaseReferenceError,
                    DatabaseUnavailableError, UniqueViolation, ExclusionViolation, ForeignKeyViolation,
                    CheckViolation, NotNullViolation, InvalidTextRepresentation, DataError, IntegrityError,
                    DeadlockDetected, SerializationFailure, LockNotAvailable, QueryCanceled, OperationalError,
                    InterfaceError, InternalError, ProgrammingError, InsufficientPrivilege) as error:
                self._raise_business_error(error)
            return
        active = self._active.get()
        if active is not None:
            with active.transaction():
                yield
            return
        try:
            with self._connect() as conn:
                token = self._active.set(conn)
                try:
                    with conn.transaction():
                        yield
                finally:
                    self._active.reset(token)
        except (DatabaseConflictError, DatabaseConstraintError, DatabaseReferenceError,
                DatabaseUnavailableError, UniqueViolation, ExclusionViolation, ForeignKeyViolation,
                CheckViolation, NotNullViolation, InvalidTextRepresentation, DataError, IntegrityError,
                DeadlockDetected, SerializationFailure, LockNotAvailable, QueryCanceled, OperationalError,
                InterfaceError, InternalError, ProgrammingError, InsufficientPrivilege) as error:
            self._raise_business_error(error)

    @staticmethod
    def _lock(conn: Connection, key: str) -> None:
        lock_id = int.from_bytes(sha256(key.encode("utf-8")).digest()[:8], "big", signed=True)
        conn.execute("select pg_advisory_xact_lock(%s)", (lock_id,))

    def lock_customer(self, org_id: UUID, customer_id: UUID) -> None:
        with self._connection(savepoint=True) as conn:
            self._lock(conn, f"contracts:customer:{org_id}:{customer_id}")

    def lock_contract_terms(self, site_id: UUID, contract_id: UUID) -> None:
        with self._connection(savepoint=True) as conn:
            self._lock(conn, f"contracts:terms:{site_id}:{contract_id}")

    def lock_settlement_contract(self, site_id: UUID, contract_id: UUID) -> None:
        with self._connection(savepoint=True) as conn:
            self._lock(conn, f"contracts:settlement:{site_id}:{contract_id}")

    def lock_occurrence_slot(self, site_id: UUID, obligation_id: UUID, slot_at: datetime) -> None:
        with self._connection(savepoint=True) as conn:
            self._lock(conn, f"contracts:occurrence:{site_id}:{obligation_id}:{slot_at.isoformat()}")

    @staticmethod
    def _customer(row) -> Customer:
        return Customer(*row)

    def get_customer(self, org_id: UUID, customer_id: UUID) -> Customer | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id,org_id,code,name from contract.customers where org_id=%s and id=%s",
                (org_id, customer_id),
            ).fetchone()
        return self._customer(row) if row else None

    def get_customer_by_code(self, org_id: UUID, code: str) -> Customer | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id,org_id,code,name from contract.customers where org_id=%s and code=%s",
                (org_id, code),
            ).fetchone()
        return self._customer(row) if row else None

    def list_customers(self, org_id: UUID) -> list[Customer]:
        with self._connection() as conn:
            rows = conn.execute(
                "select id,org_id,code,name from contract.customers where org_id=%s order by insert_seq",
                (org_id,),
            )
            return [self._customer(row) for row in rows]

    def put_customer(self, org_id: UUID, customer: Customer) -> None:
        if customer.org_id != org_id:
            raise ContractsRuleError("khách hàng không thuộc tổ chức hiện tại")
        with self._connection(savepoint=True) as conn:
            row = conn.execute(
                "insert into contract.customers(id,org_id,code,name) values (%s,%s,%s,%s) "
                "on conflict(id) do update set code=excluded.code,name=excluded.name "
                "where contract.customers.org_id=excluded.org_id returning id",
                (customer.id, org_id, customer.code, customer.name),
            ).fetchone()
        if row is None:
            raise ContractsRuleError("không thể chuyển khách hàng giữa các tổ chức")

    @staticmethod
    def _contract(row, site_id: UUID) -> Contract:
        return Contract(row[0], row[1], row[2], row[3], row[4], row[5], frozenset({site_id}))

    def get_contract(self, site_id: UUID, contract_id: UUID) -> Contract | None:
        with self._connection() as conn:
            row = conn.execute(
                "select c.id,c.customer_id,c.code,c.start,c.\"end\",c.state "
                "from contract.contracts c join contract.contract_sites cs on cs.contract_id=c.id "
                "where cs.site_id=%s and c.id=%s",
                (site_id, contract_id),
            ).fetchone()
        return self._contract(row, site_id) if row else None

    def get_contract_by_code(self, org_id: UUID, site_id: UUID, customer_id: UUID, code: str) -> Contract | None:
        with self._connection() as conn:
            row = conn.execute(
                "select c.id,c.customer_id,c.code,c.start,c.\"end\",c.state "
                "from contract.contracts c join contract.contract_sites cs on cs.contract_id=c.id "
                "where c.org_id=%s and c.customer_id=%s and c.code=%s and cs.site_id=%s",
                (org_id, customer_id, code, site_id),
            ).fetchone()
        return self._contract(row, site_id) if row else None

    def list_contracts(self, org_id: UUID, site_id: UUID) -> list[Contract]:
        with self._connection() as conn:
            rows = conn.execute(
                "select c.id,c.customer_id,c.code,c.start,c.\"end\",c.state "
                "from contract.contracts c join contract.contract_sites cs on cs.contract_id=c.id "
                "where c.org_id=%s and cs.site_id=%s order by cs.insert_seq",
                (org_id, site_id),
            )
            return [self._contract(row, site_id) for row in rows]

    def put_contract(self, org_id: UUID, contract: Contract) -> None:
        if not contract.site_ids:
            raise ContractsRuleError("hợp đồng phải gắn với ít nhất một cơ sở")
        with self._connection(savepoint=True) as conn:
            current = conn.execute(
                "select org_id,customer_id from contract.contracts where id=%s for update", (contract.id,),
            ).fetchone()
            if current is not None:
                if current != (org_id, contract.customer_id):
                    raise ContractsRuleError("không thể chuyển hợp đồng sang khách hàng hoặc tổ chức khác")
                current_sites = {
                    row[0] for row in conn.execute(
                        "select site_id from contract.contract_sites where contract_id=%s order by site_id for update",
                        (contract.id,),
                    )
                }
                if current_sites and current_sites != set(contract.site_ids):
                    raise ContractsRuleError("không thể chuyển hợp đồng sang cơ sở khác")
            row = conn.execute(
                "insert into contract.contracts(id,org_id,customer_id,code,start,\"end\",state) "
                "values (%s,%s,%s,%s,%s,%s,%s) on conflict(id) do update set code=excluded.code, "
                "start=excluded.start,\"end\"=excluded.\"end\",state=excluded.state "
                "where contract.contracts.org_id=excluded.org_id "
                "and contract.contracts.customer_id=excluded.customer_id returning id",
                (contract.id, org_id, contract.customer_id, contract.code, contract.start, contract.end, contract.state),
            ).fetchone()
            if row is None:
                raise ContractsRuleError("không thể chuyển hợp đồng sang khách hàng hoặc tổ chức khác")
            for site_id in sorted(contract.site_ids, key=str):
                valid_site = conn.execute(
                    "select 1 from org.sites s join org.site_groups g on g.id=s.group_id "
                    "where s.id=%s and g.org_id=%s", (site_id, org_id),
                ).fetchone()
                if valid_site is None:
                    raise ContractsRuleError("cơ sở của hợp đồng không thuộc tổ chức khách hàng")
                conn.execute(
                    "insert into contract.contract_sites(org_id,site_id,contract_id) values (%s,%s,%s) "
                    "on conflict(site_id,contract_id) do update set org_id=excluded.org_id "
                    "where contract.contract_sites.org_id=excluded.org_id",
                    (org_id, site_id, contract.id),
                )

    @staticmethod
    def _term(row) -> Term:
        start, end = _range_bounds(row[3])
        return Term(row[0], row[1], row[2], start, end, row[4], TermState(row[5]), row[6], row[7])

    def get_term(self, site_id: UUID, term_id: UUID) -> Term | None:
        with self._connection() as conn:
            row = conn.execute(
                "select t.id,t.contract_id,t.revision,t.valid,t.file_id,t.state,t.maker_id,t.approved_by_id "
                "from contract.terms t join contract.term_sites ts on ts.contract_id=t.contract_id and ts.term_id=t.id "
                "where ts.site_id=%s and t.id=%s", (site_id, term_id),
            ).fetchone()
        return self._term(row) if row else None

    def get_term_for_update(self, site_id: UUID, term_id: UUID) -> Term | None:
        with self._connection() as conn:
            row = conn.execute(
                "select t.id,t.contract_id,t.revision,t.valid,t.file_id,t.state,t.maker_id,t.approved_by_id "
                "from contract.terms t join contract.term_sites ts on ts.contract_id=t.contract_id and ts.term_id=t.id "
                "where ts.site_id=%s and t.id=%s for update of t", (site_id, term_id),
            ).fetchone()
        return self._term(row) if row else None

    def list_terms(self, site_id: UUID, contract_id: UUID) -> list[Term]:
        with self._connection() as conn:
            rows = conn.execute(
                "select t.id,t.contract_id,t.revision,t.valid,t.file_id,t.state,t.maker_id,t.approved_by_id "
                "from contract.terms t join contract.term_sites ts on ts.contract_id=t.contract_id and ts.term_id=t.id "
                "where ts.site_id=%s and t.contract_id=%s order by t.insert_seq", (site_id, contract_id),
            )
            return [self._term(row) for row in rows]

    def put_term(self, site_id: UUID, term: Term) -> None:
        with self._connection(savepoint=True) as conn:
            contract_site = conn.execute(
                "select 1 from contract.contract_sites where site_id=%s and contract_id=%s",
                (site_id, term.contract_id),
            ).fetchone()
            if contract_site is None:
                raise ContractsRuleError("phụ lục không thuộc hợp đồng tại cơ sở")
            row = conn.execute(
                "insert into contract.terms(id,contract_id,revision,valid,file_id,state,maker_id,approved_by_id) "
                "values (%s,%s,%s,tstzrange(%s,%s,'[)'),%s,%s,%s,%s) on conflict(id) do update "
                "set valid=excluded.valid,file_id=excluded.file_id,state=excluded.state,"
                "maker_id=excluded.maker_id,approved_by_id=excluded.approved_by_id "
                "where contract.terms.contract_id=excluded.contract_id "
                "and contract.terms.revision=excluded.revision returning id",
                (term.id, term.contract_id, term.revision, term.valid_from, term.valid_to, term.file_id,
                 term.state.value, term.maker_id, term.approved_by_id),
            ).fetchone()
            if row is None:
                raise ContractsRuleError("không thể chuyển phụ lục giữa các hợp đồng")
            conn.execute(
                "insert into contract.term_sites(site_id,contract_id,term_id) "
                "select cs.site_id,cs.contract_id,%s from contract.contract_sites cs "
                "where cs.contract_id=%s on conflict(site_id,term_id) do nothing",
                (term.id, term.contract_id),
            )

    def get_zone_version(self, site_id: UUID, zone_version_id: UUID) -> ZoneVersionRef | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id,site_id,lower(valid),upper(valid) from org.zone_versions "
                "where site_id=%s and id=%s", (site_id, zone_version_id),
            ).fetchone()
        return ZoneVersionRef(*row) if row else None

    def put_zone_version(self, site_id: UUID, zone_version: ZoneVersionRef) -> None:
        raise ContractsRuleError("phiên bản vùng chỉ được ghi qua CleaningService")

    @staticmethod
    def _obligation(row) -> Obligation:
        return Obligation(row[0], row[1], row[2], row[3], row[4], row[5], row[6], row[7],
                          _cadence_from_json(row[8]), row[9], row[10], ObligationState(row[11]), row[12])

    def _get_obligation(self, site_id: UUID, obligation_id: UUID, *, for_update: bool) -> Obligation | None:
        sql = (
            "select id,site_id,term_id,zone_ver_id,service_id,code,unit,qty,cadence,criteria,maker_id,state,approved_by_id "
            "from contract.obligations where site_id=%s and id=%s"
        )
        if for_update:
            sql += " for update"
        with self._connection() as conn:
            row = conn.execute(sql, (site_id, obligation_id)).fetchone()
        return self._obligation(row) if row else None

    def get_obligation(self, site_id: UUID, obligation_id: UUID) -> Obligation | None:
        return self._get_obligation(site_id, obligation_id, for_update=False)

    def get_obligation_for_update(self, site_id: UUID, obligation_id: UUID) -> Obligation | None:
        return self._get_obligation(site_id, obligation_id, for_update=True)

    def list_obligations(self, site_id: UUID) -> list[Obligation]:
        with self._connection() as conn:
            rows = conn.execute(
                "select id,site_id,term_id,zone_ver_id,service_id,code,unit,qty,cadence,criteria,maker_id,state,approved_by_id "
                "from contract.obligations where site_id=%s order by insert_seq", (site_id,),
            )
            return [self._obligation(row) for row in rows]

    def put_obligation(self, site_id: UUID, obligation: Obligation) -> None:
        if site_id != obligation.site_id:
            raise ContractsRuleError("nghĩa vụ không thuộc cơ sở hiện tại")
        _numeric_18_4(obligation.qty, "định mức nghĩa vụ")
        approval_id = uuid5(NAMESPACE_URL, f"contracts:obligation:{site_id}:{obligation.id}")
        with self._connection(savepoint=True) as conn:
            old = conn.execute(
                "select approval_id from contract.obligations where site_id=%s and id=%s",
                (site_id, obligation.id),
            ).fetchone()
            if old:
                approval_id = old[0]
            decision = "approved" if obligation.state is ObligationState.APPROVED else "pending"
            conn.execute(
                "insert into iam.approvals(id,site_id,kind,target_type,target_id,revision,maker_id,reviewer_id,decision,decided_at) "
                "values (%s,%s,'contract_obligation','obligation',%s,1,%s,%s,%s,case when %s='approved' then now() else null end) "
                "on conflict(id) do update set maker_id=excluded.maker_id,reviewer_id=excluded.reviewer_id,"
                "decision=excluded.decision,decided_at=excluded.decided_at "
                "where iam.approvals.site_id=excluded.site_id and iam.approvals.target_id=excluded.target_id",
                (approval_id, site_id, obligation.id, obligation.maker_id, obligation.approved_by_id,
                 decision, decision),
            )
            row = conn.execute(
                "insert into contract.obligations(id,site_id,term_id,zone_ver_id,service_id,code,unit,qty,cadence,criteria,approval_id,"
                "maker_id,approved_by_id,state) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                "on conflict(id) do update set zone_ver_id=excluded.zone_ver_id,service_id=excluded.service_id,"
                "code=excluded.code,unit=excluded.unit,qty=excluded.qty,cadence=excluded.cadence,criteria=excluded.criteria,"
                "approved_by_id=excluded.approved_by_id,state=excluded.state,approval_id=excluded.approval_id "
                "where contract.obligations.site_id=excluded.site_id and contract.obligations.term_id=excluded.term_id "
                "and contract.obligations.maker_id=excluded.maker_id returning id",
                (obligation.id, site_id, obligation.term_id, obligation.zone_version_id, obligation.service_id,
                 obligation.code, obligation.unit, obligation.qty, Jsonb(_cadence_json(obligation.cadence)),
                 Jsonb(obligation.criteria), approval_id, obligation.maker_id, obligation.approved_by_id,
                 obligation.state.value),
            ).fetchone()
            if row is None:
                raise ContractsRuleError("không thể chuyển nghĩa vụ giữa cơ sở, phụ lục hoặc người lập")

    @staticmethod
    def _occurrence(row) -> Occurrence:
        return Occurrence(row[0], row[1], row[2], row[3], row[4], row[5], OccurrenceState(row[6]))

    def get_occurrence(self, site_id: UUID, occurrence_id: UUID) -> Occurrence | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id,site_id,obligation_id,slot_at,due_at,qty,state from contract.occurrences "
                "where site_id=%s and id=%s", (site_id, occurrence_id),
            ).fetchone()
        return self._occurrence(row) if row else None

    def list_occurrences(self, site_id: UUID, contract_id: UUID | None = None) -> list[Occurrence]:
        sql = "select o.id,o.site_id,o.obligation_id,o.slot_at,o.due_at,o.qty,o.state from contract.occurrences o where o.site_id=%s"
        params: tuple = (site_id,)
        if contract_id is not None:
            sql += " and exists (select 1 from contract.obligations ob join contract.term_sites ts " \
                   "on ts.site_id=ob.site_id and ts.term_id=ob.term_id where ob.site_id=o.site_id " \
                   "and ob.id=o.obligation_id and ts.contract_id=%s)"
            params += (contract_id,)
        sql += " order by o.insert_seq"
        with self._connection() as conn:
            rows = conn.execute(sql, params)
            return [self._occurrence(row) for row in rows]

    def put_occurrence(self, site_id: UUID, occurrence: Occurrence) -> bool:
        if occurrence.site_id != site_id:
            raise ContractsRuleError("lần dự kiến không thuộc cơ sở hiện tại")
        _numeric_18_4(occurrence.qty, "định mức lần dự kiến")
        with self._connection(savepoint=True) as conn:
            self._lock(conn, f"contracts:occurrence:{site_id}:{occurrence.obligation_id}:{occurrence.slot_at.isoformat()}")
            current = conn.execute(
                "select obligation_id,slot_at from contract.occurrences where site_id=%s and id=%s",
                (site_id, occurrence.id),
            ).fetchone()
            if current is not None:
                row = conn.execute(
                    "update contract.occurrences set due_at=%s,qty=%s,state=%s where site_id=%s and id=%s "
                    "and obligation_id=%s and slot_at=%s returning id",
                    (occurrence.due_at, occurrence.qty, occurrence.state.value, site_id, occurrence.id,
                     occurrence.obligation_id, occurrence.slot_at),
                ).fetchone()
                return row is not None
            row = conn.execute(
                "insert into contract.occurrences(id,site_id,obligation_id,slot_at,due_at,qty,state) "
                "values (%s,%s,%s,%s,%s,%s,%s) on conflict do nothing returning id",
                (occurrence.id, site_id, occurrence.obligation_id, occurrence.slot_at, occurrence.due_at,
                 occurrence.qty, occurrence.state.value),
            ).fetchone()
        return row is not None

    def replace_occurrence(self, site_id: UUID, occurrence: Occurrence) -> None:
        if occurrence.site_id != site_id:
            raise ContractsRuleError("lần dự kiến không thuộc cơ sở hiện tại")
        with self._connection(savepoint=True) as conn:
            conn.execute(
                "update contract.occurrences set due_at=%s,qty=%s,state=%s where site_id=%s and id=%s "
                "and obligation_id=%s and slot_at=%s",
                (occurrence.due_at, occurrence.qty, occurrence.state.value, site_id, occurrence.id,
                 occurrence.obligation_id, occurrence.slot_at),
            )

    def delete_occurrence(self, site_id: UUID, occurrence_id: UUID) -> None:
        with self._connection(savepoint=True) as conn:
            conn.execute("delete from contract.occurrences where site_id=%s and id=%s", (site_id, occurrence_id))

    @staticmethod
    def _settlement(row) -> Settlement:
        start, end = _settlement_bounds(row[3])
        return Settlement(row[0], row[1], row[2], start, end, row[4], SettlementState(row[5]), row[6],
                          row[7], row[8], row[9], row[10], row[11])

    def _get_settlement(self, site_id: UUID, settlement_id: UUID, *, for_update: bool) -> Settlement | None:
        sql = (
            "select id,site_id,contract_id,period,revision,state,maker_id,submitted_by_id,previous_id,"
            "reopened_by_id,reopen_reason,last_edited_by_id from contract.settlements where site_id=%s and id=%s"
        )
        if for_update:
            sql += " for update"
        with self._connection() as conn:
            row = conn.execute(sql, (site_id, settlement_id)).fetchone()
        return self._settlement(row) if row else None

    def get_settlement(self, site_id: UUID, settlement_id: UUID) -> Settlement | None:
        return self._get_settlement(site_id, settlement_id, for_update=False)

    def get_settlement_for_update(self, site_id: UUID, settlement_id: UUID) -> Settlement | None:
        return self._get_settlement(site_id, settlement_id, for_update=True)

    def list_settlements(self, site_id: UUID, contract_id: UUID | None = None) -> list[Settlement]:
        sql = (
            "select id,site_id,contract_id,period,revision,state,maker_id,submitted_by_id,previous_id,"
            "reopened_by_id,reopen_reason,last_edited_by_id from contract.settlements where site_id=%s"
        )
        params: tuple = (site_id,)
        if contract_id is not None:
            sql += " and contract_id=%s"
            params += (contract_id,)
        sql += " order by insert_seq"
        with self._connection() as conn:
            return [self._settlement(row) for row in conn.execute(sql, params)]

    def put_settlement(
        self, site_id: UUID, settlement: Settlement, *, expected_state: SettlementState | None = None,
        expected_revision: int | None = None,
    ) -> bool:
        if settlement.site_id != site_id:
            raise ContractsRuleError("kỳ đối soát không thuộc cơ sở hiện tại")
        with self._connection(savepoint=True) as conn:
            if expected_state is None and expected_revision is None:
                row = conn.execute(
                    "insert into contract.settlements(id,site_id,contract_id,period,revision,state,maker_id,submitted_by_id,"
                    "previous_id,reopened_by_id,reopen_reason,last_edited_by_id) "
                    "values (%s,%s,%s,daterange(%s,%s+1,'[)'),%s,%s,%s,%s,%s,%s,%s,%s) "
                    "on conflict(id) do nothing returning id",
                    (settlement.id, site_id, settlement.contract_id, settlement.period_start, settlement.period_end,
                     settlement.revision, settlement.state.value, settlement.maker_id, settlement.submitted_by_id,
                     settlement.previous_id, settlement.reopened_by_id, settlement.reopen_reason,
                     settlement.last_edited_by_id),
                ).fetchone()
                return row is not None
            row = conn.execute(
                "update contract.settlements set state=%s,submitted_by_id=%s,reopened_by_id=%s,reopen_reason=%s,"
                "last_edited_by_id=%s where site_id=%s and id=%s and contract_id=%s and revision=%s "
                "and period=daterange(%s,%s+1,'[)') and state=%s and revision=%s returning id",
                (settlement.state.value, settlement.submitted_by_id, settlement.reopened_by_id,
                 settlement.reopen_reason, settlement.last_edited_by_id, site_id, settlement.id,
                 settlement.contract_id, settlement.revision, settlement.period_start, settlement.period_end,
                 expected_state.value if expected_state else settlement.state.value,
                 expected_revision if expected_revision is not None else settlement.revision),
            ).fetchone()
        return row is not None

    @staticmethod
    def _line(row) -> SettlementLine:
        return SettlementLine(*row)

    def get_settlement_lines(self, site_id: UUID, settlement_id: UUID) -> list[SettlementLine]:
        with self._connection() as conn:
            rows = conn.execute(
                "select l.id,l.settlement_id,l.occurrence_id,l.due_qty,l.accepted_qty,l.unit,l.basis,l.reason "
                "from contract.settlement_lines l join contract.settlements s on s.site_id=l.site_id "
                "and s.id=l.settlement_id where l.site_id=%s and l.settlement_id=%s order by l.insert_seq",
                (site_id, settlement_id),
            )
            return [self._line(row) for row in rows]

    def put_settlement_lines(self, site_id: UUID, settlement_id: UUID, lines: list[SettlementLine]) -> None:
        if any(line.settlement_id != settlement_id for line in lines):
            raise ContractsRuleError("dòng đối soát không thuộc kỳ hiện tại")
        for line in lines:
            _numeric_18_4(line.due_qty, "khối lượng đến hạn")
            _numeric_18_4(line.accepted_qty, "khối lượng được chấp nhận")
        with self._connection(savepoint=True) as conn:
            row = conn.execute(
                "select contract_id,state from contract.settlements where site_id=%s and id=%s for update",
                (site_id, settlement_id),
            ).fetchone()
            if row is None:
                raise ContractsRuleError("không tìm thấy kỳ đối soát tại cơ sở")
            contract_id, state = row
            if state in {SettlementState.CONFIRMED.value, SettlementState.SUPERSEDED.value}:
                raise ContractsRuleError("kỳ đối soát đã chốt hoặc được thay thế, không thể sửa dòng")
            if lines:
                invalid_occurrence = conn.execute(
                    "select requested.id from unnest(%s::uuid[]) as requested(id) "
                    "left join contract.occurrences occurrence on occurrence.site_id=%s and occurrence.id=requested.id "
                    "left join contract.obligations obligation on obligation.site_id=occurrence.site_id "
                    "and obligation.id=occurrence.obligation_id "
                    "left join contract.terms term on term.id=obligation.term_id "
                    "where occurrence.id is null or term.contract_id is distinct from %s limit 1",
                    ([line.occurrence_id for line in lines], site_id, contract_id),
                ).fetchone()
                if invalid_occurrence is not None:
                    raise ContractsRuleError("dòng đối soát phải thuộc cùng hợp đồng và cơ sở")
            conn.execute("delete from contract.settlement_lines where site_id=%s and settlement_id=%s",
                         (site_id, settlement_id))
            for line in lines:
                conn.execute(
                    "insert into contract.settlement_lines(id,site_id,settlement_id,occurrence_id,due_qty,accepted_qty,unit,basis,reason) "
                    "values (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (line.id, site_id, settlement_id, line.occurrence_id, line.due_qty, line.accepted_qty,
                     line.unit, Jsonb(line.basis), line.reason),
                )

    @staticmethod
    def _confirmation(row) -> Confirmation:
        return Confirmation(*row)

    def get_confirmation(self, site_id: UUID, settlement_id: UUID, side: str) -> Confirmation | None:
        with self._connection() as conn:
            row = conn.execute(
                "select c.id,c.settlement_id,c.side,c.signer_id,c.revision,c.decision,c.at,c.reason "
                "from contract.confirmations c join contract.settlements s on s.site_id=c.site_id "
                "and s.id=c.settlement_id where c.site_id=%s and c.settlement_id=%s and c.side=%s",
                (site_id, settlement_id, side),
            ).fetchone()
        return self._confirmation(row) if row else None

    def list_confirmations(self, site_id: UUID, settlement_id: UUID) -> list[Confirmation]:
        with self._connection() as conn:
            rows = conn.execute(
                "select c.id,c.settlement_id,c.side,c.signer_id,c.revision,c.decision,c.at,c.reason "
                "from contract.confirmations c join contract.settlements s on s.site_id=c.site_id "
                "and s.id=c.settlement_id where c.site_id=%s and c.settlement_id=%s order by c.insert_seq",
                (site_id, settlement_id),
            )
            return [self._confirmation(row) for row in rows]

    def put_confirmation(self, site_id: UUID, confirmation: Confirmation) -> bool:
        mandate_id = uuid5(
            NAMESPACE_URL,
            f"contracts:confirmation:{site_id}:{confirmation.settlement_id}:{confirmation.revision}:{confirmation.side}",
        )
        with self._connection(savepoint=True) as conn:
            settlement = conn.execute(
                "select state,revision from contract.settlements where site_id=%s and id=%s for update",
                (site_id, confirmation.settlement_id),
            ).fetchone()
            if settlement is None:
                raise ContractsRuleError("không tìm thấy kỳ đối soát tại cơ sở")
            if settlement[0] != SettlementState.SUBMITTED.value:
                raise ContractsRuleError("chỉ kỳ đã trình mới được xác nhận")
            if settlement[1] != confirmation.revision:
                raise ContractsRuleError("revision xác nhận không khớp với kỳ đối soát")
            conn.execute(
                "insert into iam.approvals(id,site_id,kind,target_type,target_id,revision,maker_id,decision) "
                "values (%s,%s,'contract_confirmation_self_asserted','settlement',%s,%s,%s,'self_asserted') "
                "on conflict(id) do nothing",
                (mandate_id, site_id, confirmation.settlement_id, confirmation.revision * 2 + (confirmation.side == "provider"),
                 confirmation.actor_id),
            )
            row = conn.execute(
                "insert into contract.confirmations(id,site_id,settlement_id,side,signer_id,decision,at,mandate_id,revision,reason) "
                "values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict(settlement_id,side) do nothing returning id",
                (confirmation.id, site_id, confirmation.settlement_id, confirmation.side, confirmation.actor_id,
                 confirmation.decision, confirmation.at, mandate_id, confirmation.revision, confirmation.reason),
            ).fetchone()
        return row is not None

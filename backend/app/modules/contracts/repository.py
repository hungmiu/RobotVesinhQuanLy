"""Contracts persistence contract and isolated in-memory adapter."""

from __future__ import annotations

from copy import deepcopy
from contextlib import contextmanager
from decimal import Decimal
from threading import RLock
from typing import Protocol
from uuid import UUID

from .domain import (
    Confirmation, Contract, ContractsRuleError, Customer, Obligation, Occurrence, Settlement, SettlementLine,
    SettlementState, Term, ZoneVersionRef,
)


def _check_numeric_18_4(value: Decimal, label: str) -> None:
    maximum = Decimal("99999999999999.9999")
    try:
        valid = value.is_finite() and value == value.quantize(Decimal("0.0001")) and abs(value) <= maximum
    except Exception:
        valid = False
    if not valid:
        raise ContractsRuleError(f"{label} không biểu diễn được chính xác trong numeric(18,4)")


class ContractsRepository(Protocol):
    def atomic(self): ...
    def lock_customer(self, org_id: UUID, customer_id: UUID) -> None: ...
    def lock_contract_terms(self, site_id: UUID, contract_id: UUID) -> None: ...
    def lock_settlement_contract(self, site_id: UUID, contract_id: UUID) -> None: ...
    def lock_occurrence_slot(self, site_id: UUID, obligation_id: UUID, slot_at) -> None: ...
    def get_customer(self, org_id: UUID, customer_id: UUID) -> Customer | None: ...
    def get_customer_by_code(self, org_id: UUID, code: str) -> Customer | None: ...
    def list_customers(self, org_id: UUID) -> list[Customer]: ...
    def put_customer(self, org_id: UUID, customer: Customer) -> None: ...

    def get_contract(self, site_id: UUID, contract_id: UUID) -> Contract | None: ...
    def get_contract_by_code(self, org_id: UUID, site_id: UUID, customer_id: UUID, code: str) -> Contract | None: ...
    def list_contracts(self, org_id: UUID, site_id: UUID) -> list[Contract]: ...
    def put_contract(self, org_id: UUID, contract: Contract) -> None: ...

    def get_term(self, site_id: UUID, term_id: UUID) -> Term | None: ...
    def get_term_for_update(self, site_id: UUID, term_id: UUID) -> Term | None: ...
    def list_terms(self, site_id: UUID, contract_id: UUID) -> list[Term]: ...
    def put_term(self, site_id: UUID, term: Term) -> None: ...

    def get_zone_version(self, site_id: UUID, zone_version_id: UUID) -> ZoneVersionRef | None: ...
    def put_zone_version(self, site_id: UUID, zone_version: ZoneVersionRef) -> None: ...

    def get_obligation(self, site_id: UUID, obligation_id: UUID) -> Obligation | None: ...
    def get_obligation_for_update(self, site_id: UUID, obligation_id: UUID) -> Obligation | None: ...
    def list_obligations(self, site_id: UUID) -> list[Obligation]: ...
    def put_obligation(self, site_id: UUID, obligation: Obligation) -> None: ...

    def get_occurrence(self, site_id: UUID, occurrence_id: UUID) -> Occurrence | None: ...
    def list_occurrences(self, site_id: UUID, contract_id: UUID | None = None) -> list[Occurrence]: ...
    def put_occurrence(self, site_id: UUID, occurrence: Occurrence) -> bool: ...
    def delete_occurrence(self, site_id: UUID, occurrence_id: UUID) -> None: ...
    def replace_occurrence(self, site_id: UUID, occurrence: Occurrence) -> None: ...

    def get_settlement(self, site_id: UUID, settlement_id: UUID) -> Settlement | None: ...
    def get_settlement_for_update(self, site_id: UUID, settlement_id: UUID) -> Settlement | None: ...
    def list_settlements(self, site_id: UUID, contract_id: UUID | None = None) -> list[Settlement]: ...
    def put_settlement(
        self, site_id: UUID, settlement: Settlement, *, expected_state: SettlementState | None = None,
        expected_revision: int | None = None,
    ) -> bool: ...
    def get_settlement_lines(self, site_id: UUID, settlement_id: UUID) -> list[SettlementLine]: ...
    def put_settlement_lines(self, site_id: UUID, settlement_id: UUID, lines: list[SettlementLine]) -> None: ...
    def get_confirmation(self, site_id: UUID, settlement_id: UUID, side: str) -> Confirmation | None: ...
    def list_confirmations(self, site_id: UUID, settlement_id: UUID) -> list[Confirmation]: ...
    def put_confirmation(self, site_id: UUID, confirmation: Confirmation) -> bool: ...


class InMemoryContractsRepository:
    """Test adapter with the same tenant filters and insert ordering as PostgreSQL."""

    def __init__(self) -> None:
        self._lock = RLock()
        self.customers: dict[UUID, Customer] = {}
        self._site_orgs: dict[UUID, UUID] = {}
        self.contracts: dict[UUID, Contract] = {}
        self.terms: dict[UUID, Term] = {}
        self.zone_versions: dict[UUID, ZoneVersionRef] = {}
        self.obligations: dict[UUID, Obligation] = {}
        self.occurrences: dict[UUID, Occurrence] = {}
        self.settlements: dict[UUID, Settlement] = {}
        self.settlement_lines: dict[UUID, list[SettlementLine]] = {}
        self.confirmations: dict[tuple[UUID, str], Confirmation] = {}

    @contextmanager
    def atomic(self):
        with self._lock:
            snapshot = tuple(deepcopy(getattr(self, name)) for name in (
                "customers", "contracts", "terms", "zone_versions", "obligations", "occurrences",
                "settlements", "settlement_lines", "confirmations",
            ))
            try:
                yield
            except Exception:
                for name, value in zip((
                    "customers", "contracts", "terms", "zone_versions", "obligations", "occurrences",
                    "settlements", "settlement_lines", "confirmations",
                ), snapshot):
                    setattr(self, name, value)
                raise

    def lock_customer(self, org_id: UUID, customer_id: UUID) -> None:
        return None

    def lock_contract_terms(self, site_id: UUID, contract_id: UUID) -> None:
        return None

    def lock_settlement_contract(self, site_id: UUID, contract_id: UUID) -> None:
        return None

    def lock_occurrence_slot(self, site_id: UUID, obligation_id: UUID, slot_at) -> None:
        return None

    def bind_site_org(self, site_id: UUID, org_id: UUID) -> None:
        current = self._site_orgs.get(site_id)
        if current is not None and current != org_id:
            raise ContractsRuleError("cơ sở đã thuộc một tổ chức khác")
        self._site_orgs[site_id] = org_id

    def get_customer(self, org_id: UUID, customer_id: UUID) -> Customer | None:
        row = self.customers.get(customer_id)
        return row if row is not None and row.org_id == org_id else None

    def get_customer_by_code(self, org_id: UUID, code: str) -> Customer | None:
        return next((row for row in self.customers.values() if row.org_id == org_id and row.code == code), None)

    def list_customers(self, org_id: UUID) -> list[Customer]:
        return [row for row in self.customers.values() if row.org_id == org_id]

    def put_customer(self, org_id: UUID, customer: Customer) -> None:
        if customer.org_id != org_id:
            return
        current = self.customers.get(customer.id)
        if current is not None and current.org_id != org_id:
            return
        self.customers[customer.id] = customer

    def get_contract(self, site_id: UUID, contract_id: UUID) -> Contract | None:
        row = self.contracts.get(contract_id)
        if row is None or site_id not in row.site_ids:
            return None
        return Contract(row.id, row.customer_id, row.code, row.start, row.end, row.state, frozenset({site_id}))

    def get_contract_by_code(self, org_id: UUID, site_id: UUID, customer_id: UUID, code: str) -> Contract | None:
        customer = self.get_customer(org_id, customer_id)
        if customer is None:
            return None
        row = next((row for row in self.contracts.values()
                    if row.customer_id == customer_id and row.code == code and site_id in row.site_ids), None)
        if row is None:
            return None
        return Contract(row.id, row.customer_id, row.code, row.start, row.end, row.state, frozenset({site_id}))

    def list_contracts(self, org_id: UUID, site_id: UUID) -> list[Contract]:
        return [Contract(row.id, row.customer_id, row.code, row.start, row.end, row.state, frozenset({site_id}))
                for row in self.contracts.values() if site_id in row.site_ids
                and (customer := self.customers.get(row.customer_id)) is not None and customer.org_id == org_id]

    def put_contract(self, org_id: UUID, contract: Contract) -> None:
        customer = self.get_customer(org_id, contract.customer_id)
        current = self.contracts.get(contract.id)
        if customer is None or any(
            site_id in self._site_orgs and self._site_orgs[site_id] != org_id for site_id in contract.site_ids
        ) or current is not None and (
            current.customer_id != contract.customer_id or current.site_ids != contract.site_ids
        ):
            return
        for site_id in contract.site_ids:
            self._site_orgs.setdefault(site_id, org_id)
        self.contracts[contract.id] = contract

    def get_term(self, site_id: UUID, term_id: UUID) -> Term | None:
        row = self.terms.get(term_id)
        contract = self.contracts.get(row.contract_id) if row else None
        return row if contract is not None and site_id in contract.site_ids else None

    def get_term_for_update(self, site_id: UUID, term_id: UUID) -> Term | None:
        return self.get_term(site_id, term_id)

    def list_terms(self, site_id: UUID, contract_id: UUID) -> list[Term]:
        contract = self.contracts.get(contract_id)
        if contract is None or site_id not in contract.site_ids:
            return []
        return [row for row in self.terms.values() if row.contract_id == contract_id]

    def put_term(self, site_id: UUID, term: Term) -> None:
        if self.get_contract(site_id, term.contract_id) is None:
            return
        current = self.terms.get(term.id)
        if current is not None and current.contract_id != term.contract_id:
            return
        self.terms[term.id] = term

    def get_zone_version(self, site_id: UUID, zone_version_id: UUID) -> ZoneVersionRef | None:
        row = self.zone_versions.get(zone_version_id)
        return row if row is not None and row.site_id == site_id else None

    def put_zone_version(self, site_id: UUID, zone_version: ZoneVersionRef) -> None:
        if zone_version.site_id != site_id:
            return
        current = self.zone_versions.get(zone_version.id)
        if current is None or current.site_id == site_id:
            self.zone_versions[zone_version.id] = zone_version

    def get_obligation(self, site_id: UUID, obligation_id: UUID) -> Obligation | None:
        row = self.obligations.get(obligation_id)
        return row if row is not None and row.site_id == site_id else None

    def get_obligation_for_update(self, site_id: UUID, obligation_id: UUID) -> Obligation | None:
        return self.get_obligation(site_id, obligation_id)

    def list_obligations(self, site_id: UUID) -> list[Obligation]:
        return [row for row in self.obligations.values() if row.site_id == site_id]

    def put_obligation(self, site_id: UUID, obligation: Obligation) -> None:
        if site_id != obligation.site_id or self.get_term(site_id, obligation.term_id) is None:
            return
        _check_numeric_18_4(obligation.qty, "định mức nghĩa vụ")
        current = self.obligations.get(obligation.id)
        if current is not None and current.site_id != site_id:
            return
        self.obligations[obligation.id] = obligation

    def get_occurrence(self, site_id: UUID, occurrence_id: UUID) -> Occurrence | None:
        row = self.occurrences.get(occurrence_id)
        return row if row is not None and row.site_id == site_id else None

    def list_occurrences(self, site_id: UUID, contract_id: UUID | None = None) -> list[Occurrence]:
        obligation_ids = None
        if contract_id is not None:
            term_ids = {term.id for term in self.list_terms(site_id, contract_id)}
            obligation_ids = {row.id for row in self.obligations.values()
                              if row.site_id == site_id and row.term_id in term_ids}
        return [row for row in self.occurrences.values() if row.site_id == site_id
                and (obligation_ids is None or row.obligation_id in obligation_ids)]

    def put_occurrence(self, site_id: UUID, occurrence: Occurrence) -> bool:
        with self.atomic():
            if occurrence.site_id != site_id or self.get_obligation(site_id, occurrence.obligation_id) is None:
                return False
            _check_numeric_18_4(occurrence.qty, "định mức lần dự kiến")
            if any(row.site_id == site_id and row.obligation_id == occurrence.obligation_id
                   and row.slot_at == occurrence.slot_at for row in self.occurrences.values()):
                return False
            current = self.occurrences.get(occurrence.id)
            if current is not None:
                return current.site_id == site_id and current == occurrence
            self.occurrences[occurrence.id] = occurrence
            return True

    def replace_occurrence(self, site_id: UUID, occurrence: Occurrence) -> None:
        with self.atomic():
            current = self.occurrences.get(occurrence.id)
            if current is None or current.site_id != site_id or occurrence.site_id != site_id:
                return
            self.occurrences[occurrence.id] = occurrence

    def delete_occurrence(self, site_id: UUID, occurrence_id: UUID) -> None:
        with self.atomic():
            current = self.occurrences.get(occurrence_id)
            if current is not None and current.site_id == site_id:
                del self.occurrences[occurrence_id]

    def get_settlement(self, site_id: UUID, settlement_id: UUID) -> Settlement | None:
        row = self.settlements.get(settlement_id)
        return row if row is not None and row.site_id == site_id else None

    def get_settlement_for_update(self, site_id: UUID, settlement_id: UUID) -> Settlement | None:
        return self.get_settlement(site_id, settlement_id)

    def list_settlements(self, site_id: UUID, contract_id: UUID | None = None) -> list[Settlement]:
        return [row for row in self.settlements.values() if row.site_id == site_id
                and (contract_id is None or row.contract_id == contract_id)]

    def put_settlement(
        self, site_id: UUID, settlement: Settlement, *, expected_state: SettlementState | None = None,
        expected_revision: int | None = None,
    ) -> bool:
        with self.atomic():
            if settlement.site_id != site_id:
                return False
            contract = self.contracts.get(settlement.contract_id)
            if contract is None or site_id not in contract.site_ids:
                raise ContractsRuleError("hợp đồng không thuộc cơ sở của kỳ đối soát")
            current = self.settlements.get(settlement.id)
            if current is not None and current.site_id != site_id:
                return False
            if expected_state is None and expected_revision is None:
                if current is not None:
                    return False
            elif (current is None or current.site_id != site_id
                  or (expected_state is not None and current.state is not expected_state)
                  or (expected_revision is not None and current.revision != expected_revision)):
                return False
            self.settlements[settlement.id] = settlement
            return True

    def get_settlement_lines(self, site_id: UUID, settlement_id: UUID) -> list[SettlementLine]:
        if self.get_settlement(site_id, settlement_id) is None:
            return []
        return list(self.settlement_lines.get(settlement_id, ()))

    def put_settlement_lines(self, site_id: UUID, settlement_id: UUID, lines: list[SettlementLine]) -> None:
        with self.atomic():
            if self.get_settlement(site_id, settlement_id) is None:
                return
            for line in lines:
                _check_numeric_18_4(line.due_qty, "khối lượng đến hạn")
                _check_numeric_18_4(line.accepted_qty, "khối lượng được chấp nhận")
                if line.settlement_id != settlement_id or self.get_occurrence(site_id, line.occurrence_id) is None:
                    raise ContractsRuleError("dòng đối soát tham chiếu lần dự kiến ngoài cơ sở hoặc kỳ hiện tại")
            if any(line.settlement_id != settlement_id for line in lines):
                return
            self.settlement_lines[settlement_id] = list(lines)

    def get_confirmation(self, site_id: UUID, settlement_id: UUID, side: str) -> Confirmation | None:
        if self.get_settlement(site_id, settlement_id) is None:
            return None
        return self.confirmations.get((settlement_id, side))

    def list_confirmations(self, site_id: UUID, settlement_id: UUID) -> list[Confirmation]:
        if self.get_settlement(site_id, settlement_id) is None:
            return []
        return [row for (owner, _), row in self.confirmations.items() if owner == settlement_id]

    def put_confirmation(self, site_id: UUID, confirmation: Confirmation) -> bool:
        with self.atomic():
            settlement = self.settlements.get(confirmation.settlement_id)
            if settlement is None or settlement.site_id != site_id:
                return False
            key = (confirmation.settlement_id, confirmation.side)
            if key in self.confirmations:
                return False
            self.confirmations[key] = confirmation
            return True

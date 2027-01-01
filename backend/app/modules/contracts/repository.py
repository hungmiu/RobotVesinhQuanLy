"""Repository protocol and isolated in-memory adapter for contract tests."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date
from threading import RLock
from typing import Protocol
from uuid import UUID

from .domain import (
    Confirmation, Contract, Customer, Obligation, Occurrence, Settlement, SettlementLine,
    SettlementState, Term, ZoneVersionRef,
)


class ContractsRepository(Protocol):
    def atomic(self): ...
    def get_customer(self, customer_id: UUID) -> Customer | None: ...
    def get_customer_by_code(self, org_id: UUID, code: str) -> Customer | None: ...
    def list_customers(self, org_id: UUID) -> list[Customer]: ...
    def put_customer(self, customer: Customer) -> None: ...

    def get_contract(self, contract_id: UUID) -> Contract | None: ...
    def get_contract_by_code(self, customer_id: UUID, code: str) -> Contract | None: ...
    def list_contracts(self) -> list[Contract]: ...
    def put_contract(self, contract: Contract) -> None: ...

    def get_term(self, term_id: UUID) -> Term | None: ...
    def list_terms(self, contract_id: UUID) -> list[Term]: ...
    def put_term(self, term: Term) -> None: ...

    def get_zone_version(self, zone_version_id: UUID) -> ZoneVersionRef | None: ...
    def put_zone_version(self, zone_version: ZoneVersionRef) -> None: ...

    def get_obligation(self, site_id: UUID, obligation_id: UUID) -> Obligation | None: ...
    def list_obligations(self, site_id: UUID) -> list[Obligation]: ...
    def put_obligation(self, obligation: Obligation) -> None: ...

    def get_occurrence(self, site_id: UUID, occurrence_id: UUID) -> Occurrence | None: ...
    def list_occurrences(self, site_id: UUID, contract_id: UUID | None = None) -> list[Occurrence]: ...
    def put_occurrence(self, occurrence: Occurrence) -> bool: ...
    def delete_occurrence(self, site_id: UUID, occurrence_id: UUID) -> None: ...
    def replace_occurrence(self, occurrence: Occurrence) -> None: ...

    def get_settlement(self, site_id: UUID, settlement_id: UUID) -> Settlement | None: ...
    def list_settlements(self, site_id: UUID, contract_id: UUID | None = None) -> list[Settlement]: ...
    def put_settlement(
        self, settlement: Settlement, *, expected_state: SettlementState | None = None,
        expected_revision: int | None = None,
    ) -> bool: ...
    def get_settlement_lines(self, settlement_id: UUID) -> list[SettlementLine]: ...
    def put_settlement_lines(self, settlement_id: UUID, lines: list[SettlementLine]) -> None: ...
    def get_confirmation(self, settlement_id: UUID, side: str) -> Confirmation | None: ...
    def list_confirmations(self, settlement_id: UUID) -> list[Confirmation]: ...
    def put_confirmation(self, confirmation: Confirmation) -> bool: ...


class InMemoryContractsRepository:
    """Small test adapter. Production persistence is intentionally injected by the owner."""

    def __init__(self) -> None:
        self._lock = RLock()
        self.customers: dict[UUID, Customer] = {}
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
        """Serialize compound service operations in this in-memory adapter."""
        with self._lock:
            yield

    def get_customer(self, customer_id: UUID) -> Customer | None:
        return self.customers.get(customer_id)

    def get_customer_by_code(self, org_id: UUID, code: str) -> Customer | None:
        return next((row for row in self.customers.values() if row.org_id == org_id and row.code == code), None)

    def list_customers(self, org_id: UUID) -> list[Customer]:
        return sorted((row for row in self.customers.values() if row.org_id == org_id), key=lambda row: row.code)

    def put_customer(self, customer: Customer) -> None:
        self.customers[customer.id] = customer

    def get_contract(self, contract_id: UUID) -> Contract | None:
        return self.contracts.get(contract_id)

    def get_contract_by_code(self, customer_id: UUID, code: str) -> Contract | None:
        return next((row for row in self.contracts.values() if row.customer_id == customer_id and row.code == code), None)

    def list_contracts(self) -> list[Contract]:
        return list(self.contracts.values())

    def put_contract(self, contract: Contract) -> None:
        self.contracts[contract.id] = contract

    def get_term(self, term_id: UUID) -> Term | None:
        return self.terms.get(term_id)

    def list_terms(self, contract_id: UUID) -> list[Term]:
        return sorted((row for row in self.terms.values() if row.contract_id == contract_id), key=lambda row: row.revision)

    def put_term(self, term: Term) -> None:
        self.terms[term.id] = term

    def get_zone_version(self, zone_version_id: UUID) -> ZoneVersionRef | None:
        return self.zone_versions.get(zone_version_id)

    def put_zone_version(self, zone_version: ZoneVersionRef) -> None:
        self.zone_versions[zone_version.id] = zone_version

    def get_obligation(self, site_id: UUID, obligation_id: UUID) -> Obligation | None:
        row = self.obligations.get(obligation_id)
        return row if row is not None and row.site_id == site_id else None

    def list_obligations(self, site_id: UUID) -> list[Obligation]:
        return [row for row in self.obligations.values() if row.site_id == site_id]

    def put_obligation(self, obligation: Obligation) -> None:
        self.obligations[obligation.id] = obligation

    def get_occurrence(self, site_id: UUID, occurrence_id: UUID) -> Occurrence | None:
        row = self.occurrences.get(occurrence_id)
        return row if row is not None and row.site_id == site_id else None

    def list_occurrences(self, site_id: UUID, contract_id: UUID | None = None) -> list[Occurrence]:
        obligation_ids = None
        if contract_id is not None:
            term_ids = {term.id for term in self.terms.values() if term.contract_id == contract_id}
            obligation_ids = {row.id for row in self.obligations.values() if row.term_id in term_ids}
        return sorted(
            (row for row in self.occurrences.values() if row.site_id == site_id
             and (obligation_ids is None or row.obligation_id in obligation_ids)),
            key=lambda row: (row.slot_at, str(row.id)),
        )

    def put_occurrence(self, occurrence: Occurrence) -> bool:
        with self.atomic():
            if any(row.obligation_id == occurrence.obligation_id and row.slot_at == occurrence.slot_at
                   for row in self.occurrences.values()):
                return False
            self.occurrences[occurrence.id] = occurrence
            return True

    def replace_occurrence(self, occurrence: Occurrence) -> None:
        with self.atomic():
            current = self.occurrences.get(occurrence.id)
            if current is None or current.site_id != occurrence.site_id:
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

    def list_settlements(self, site_id: UUID, contract_id: UUID | None = None) -> list[Settlement]:
        return sorted(
            (row for row in self.settlements.values() if row.site_id == site_id
             and (contract_id is None or row.contract_id == contract_id)),
            key=lambda row: (row.period_start, row.revision),
        )

    def put_settlement(
        self, settlement: Settlement, *, expected_state: SettlementState | None = None,
        expected_revision: int | None = None,
    ) -> bool:
        """Insert once or compare-and-set an existing settlement state/version."""
        with self.atomic():
            current = self.settlements.get(settlement.id)
            if expected_state is None and expected_revision is None:
                if current is not None:
                    return False
            elif (current is None
                  or (expected_state is not None and current.state is not expected_state)
                  or (expected_revision is not None and current.revision != expected_revision)):
                return False
            self.settlements[settlement.id] = settlement
            return True

    def get_settlement_lines(self, settlement_id: UUID) -> list[SettlementLine]:
        return list(self.settlement_lines.get(settlement_id, ()))

    def put_settlement_lines(self, settlement_id: UUID, lines: list[SettlementLine]) -> None:
        with self.atomic():
            self.settlement_lines[settlement_id] = list(lines)

    def get_confirmation(self, settlement_id: UUID, side: str) -> Confirmation | None:
        return self.confirmations.get((settlement_id, side))

    def list_confirmations(self, settlement_id: UUID) -> list[Confirmation]:
        return [row for (owner, _), row in self.confirmations.items() if owner == settlement_id]

    def put_confirmation(self, confirmation: Confirmation) -> bool:
        with self.atomic():
            key = (confirmation.settlement_id, confirmation.side)
            if key in self.confirmations:
                return False
            self.confirmations[key] = confirmation
            return True

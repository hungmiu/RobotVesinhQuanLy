"""Use-case orchestration for contract records, terms and obligations."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Callable
from uuid import UUID, uuid4

from app.modules.cleaning.domain import Cadence

from .domain import (
    Contract, ContractsNotFoundError, ContractsRuleError, Customer, Obligation,
    ObligationState, Term, TermState, validate_contract_dates, validate_obligation,
    validate_term_approval, validate_term_window,
)
from .repository import ContractsRepository


class ContractsService:
    def __init__(
        self,
        repository: ContractsRepository,
        *,
        site_timezone: Callable[[UUID], str] | None = None,
        slot_publisher=None,
        order_result_provider=None,
    ) -> None:
        self.repository = repository
        self.site_timezone = site_timezone
        self.slot_publisher = slot_publisher
        self.order_result_provider = order_result_provider

    def create_customer(self, *, org_id: UUID, code: str, name: str) -> Customer:
        code, name = code.strip(), name.strip()
        if not code or not name:
            raise ContractsRuleError("mã và tên khách hàng là bắt buộc")
        if self.repository.get_customer_by_code(org_id, code):
            raise ContractsRuleError("mã khách hàng đã tồn tại trong tổ chức")
        customer = Customer(uuid4(), org_id, code, name)
        self.repository.put_customer(customer)
        return customer

    def get_customer(self, customer_id: UUID) -> Customer:
        customer = self.repository.get_customer(customer_id)
        if customer is None:
            raise ContractsNotFoundError("không tìm thấy khách hàng")
        return customer

    def list_customers(self, org_id: UUID) -> list[Customer]:
        return self.repository.list_customers(org_id)

    def create_contract(
        self, *, customer_id: UUID, code: str, start: date, end: date, site_ids: frozenset[UUID],
    ) -> Contract:
        customer = self.get_customer(customer_id)
        code = code.strip()
        validate_contract_dates(start, end)
        if not code or not site_ids:
            raise ContractsRuleError("mã hợp đồng và ít nhất một cơ sở là bắt buộc")
        if self.repository.get_contract_by_code(customer_id, code):
            raise ContractsRuleError("mã hợp đồng đã tồn tại với khách hàng")
        contract = Contract(uuid4(), customer.id, code, start, end, "active", site_ids)
        self.repository.put_contract(contract)
        return contract

    def get_contract(self, contract_id: UUID) -> Contract:
        contract = self.repository.get_contract(contract_id)
        if contract is None:
            raise ContractsNotFoundError("không tìm thấy hợp đồng")
        return contract

    def list_contracts(self, *, org_id: UUID, site_id: UUID) -> list[Contract]:
        customer_ids = {customer.id for customer in self.repository.list_customers(org_id)}
        return sorted(
            (contract for contract in self.repository.list_contracts()
             if contract.customer_id in customer_ids and site_id in contract.site_ids),
            key=lambda contract: contract.code,
        )

    def add_term(
        self, *, contract_id: UUID, file_id: UUID, valid_from: datetime,
        valid_to: datetime | None, maker_id: UUID,
    ) -> Term:
        contract = self.get_contract(contract_id)
        terms = self.repository.list_terms(contract_id)
        term = Term(uuid4(), contract_id, max((row.revision for row in terms), default=0) + 1,
                    valid_from, valid_to, file_id, TermState.DRAFT, maker_id)
        validate_term_window(contract, term)
        self.repository.put_term(term)
        return term

    def approve_term(self, *, contract_id: UUID, term_id: UUID, approver_id: UUID) -> Term:
        contract = self.get_contract(contract_id)
        term = self.repository.get_term(term_id)
        if term is None or term.contract_id != contract_id:
            raise ContractsNotFoundError("không tìm thấy phụ lục của hợp đồng")
        validate_term_window(contract, term)
        validate_term_approval(term, self.repository.list_terms(contract_id))
        approved = replace(term, state=TermState.APPROVED, approved_by_id=approver_id)
        self.repository.put_term(approved)
        return approved

    def list_terms(self, contract_id: UUID) -> list[Term]:
        self.get_contract(contract_id)
        return self.repository.list_terms(contract_id)

    def term_at(self, contract_id: UUID, at: datetime) -> Term | None:
        from .domain import term_at

        contract = self.get_contract(contract_id)
        return term_at(contract, self.repository.list_terms(contract_id), at)

    def create_obligation(
        self, *, site_id: UUID, term_id: UUID, zone_version_id: UUID, service_id: UUID,
        code: str, unit: str, qty: Decimal, cadence: Cadence, criteria: dict[str, object], maker_id: UUID,
    ) -> Obligation:
        term = self.repository.get_term(term_id)
        if term is None:
            raise ContractsNotFoundError("không tìm thấy phụ lục")
        contract = self.get_contract(term.contract_id)
        zone_version = self.repository.get_zone_version(zone_version_id)
        if zone_version is None or zone_version.site_id != site_id:
            raise ContractsNotFoundError("không tìm thấy phiên bản vùng tại cơ sở")
        if site_id not in contract.site_ids:
            raise ContractsNotFoundError("không tìm thấy hợp đồng tại cơ sở")
        obligation = Obligation(
            uuid4(), site_id, term_id, zone_version_id, service_id, code.strip(), unit.strip(),
            qty, cadence, dict(criteria), maker_id,
        )
        validate_obligation(
            obligation, term=term, zone_version=zone_version, contract=contract,
            existing=self.repository.list_obligations(site_id),
        )
        self.repository.put_obligation(obligation)
        return obligation

    def get_obligation(self, site_id: UUID, obligation_id: UUID) -> Obligation:
        obligation = self.repository.get_obligation(site_id, obligation_id)
        if obligation is None:
            raise ContractsNotFoundError("không tìm thấy nghĩa vụ tại cơ sở")
        return obligation

    def list_obligations(self, site_id: UUID) -> list[Obligation]:
        return self.repository.list_obligations(site_id)

    def approve_obligation(self, *, site_id: UUID, obligation_id: UUID, reviewer_id: UUID) -> Obligation:
        obligation = self.get_obligation(site_id, obligation_id)
        if obligation.state is not ObligationState.DRAFT:
            raise ContractsRuleError("nghĩa vụ đã được quyết định")
        if reviewer_id == obligation.maker_id:
            raise ContractsRuleError("người lập không được tự duyệt nghĩa vụ")
        approved = replace(obligation, state=ObligationState.APPROVED, approved_by_id=reviewer_id)
        self.repository.put_obligation(approved)
        return approved

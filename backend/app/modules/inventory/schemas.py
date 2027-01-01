"""Pydantic API contracts for the inventory module."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .domain import DocumentKind


class ApiModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class MaterialCreate(ApiModel):
    code: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=240)
    base_unit: str = Field(min_length=1, max_length=40)
    compatible: frozenset[str] = frozenset()


class MaterialRead(MaterialCreate):
    id: UUID


class LotCreate(ApiModel):
    material_id: UUID
    code: str = Field(min_length=1, max_length=100)
    expires_on: date | None = None


class LotRead(LotCreate):
    id: UUID


class ConversionCreate(ApiModel):
    pack: str = Field(min_length=1, max_length=80)
    factor: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    valid_from: datetime
    valid_to: datetime | None = None


class ConversionRead(ConversionCreate):
    id: UUID
    material_id: UUID


class DocumentCreate(ApiModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    warehouse_id: UUID
    code: str = Field(min_length=1, max_length=100)
    kind: Literal[DocumentKind.RECEIPT, DocumentKind.ISSUE]
    lot_id: UUID
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    unit: str = Field(min_length=1, max_length=80)
    recipient_id: UUID | None = None
    team_id: UUID | None = None
    robot_id: UUID | None = None


class ReturnCreate(ApiModel):
    warehouse_id: UUID
    code: str = Field(min_length=1, max_length=100)
    original_line_id: UUID
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)


class TransferCreate(ApiModel):
    id: UUID
    from_warehouse_id: UUID
    to_warehouse_id: UUID
    lot_id: UUID
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)


class TransferReceiptCreate(ApiModel):
    code: str = Field(min_length=1, max_length=100)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)


class ConsumptionCreate(ApiModel):
    issue_line_id: UUID
    used: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    held: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    source: str = Field(min_length=1, max_length=160)


class CountCreate(ApiModel):
    warehouse_id: UUID
    lot_id: UUID
    actual: Decimal = Field(ge=0, max_digits=18, decimal_places=4)


class CountDecision(ApiModel):
    approve: bool
    reason: str | None = Field(default=None, max_length=500)


class ReplenishmentCreate(ApiModel):
    warehouse_id: UUID
    material_id: UUID
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)


class BalanceRead(ApiModel):
    site_id: UUID
    warehouse_id: UUID
    lot_id: UUID
    on_hand: Decimal
    reserved: Decimal
    available: Decimal
    minimum: Decimal
    version: int
    material_id: UUID
    warehouse_code: str
    warehouse_name: str
    material_code: str
    material_name: str
    base_unit: str
    lot_code: str
    expires_on: date | None
    low_stock: bool


class MinimumStockUpdate(ApiModel):
    warehouse_id: UUID
    minimum: Decimal = Field(ge=0, max_digits=18, decimal_places=4)


class MinimumStockRead(ApiModel):
    site_id: UUID
    warehouse_id: UUID
    warehouse_code: str
    warehouse_name: str
    material_id: UUID
    material_code: str
    material_name: str
    base_unit: str
    minimum: Decimal
    available: Decimal
    lot_count: int
    low_stock: bool


class LowStockAlertRead(ApiModel):
    site_id: UUID
    warehouse_id: UUID
    warehouse_code: str
    warehouse_name: str
    material_id: UUID
    material_code: str
    material_name: str
    base_unit: str
    minimum: Decimal
    available: Decimal
    lot_count: int


class DocumentLineRead(ApiModel):
    id: UUID
    lot_id: UUID
    quantity: Decimal
    factor: Decimal
    base_quantity: Decimal
    original_id: UUID | None


class DocumentRead(ApiModel):
    id: UUID
    site_id: UUID
    warehouse_id: UUID
    code: str
    kind: DocumentKind
    state: str
    actor_id: UUID
    lines: tuple[DocumentLineRead, ...]
    recipient_id: UUID | None
    team_id: UUID | None
    robot_id: UUID | None
    posted_at: datetime | None


class TransferRead(ApiModel):
    id: UUID
    from_warehouse_id: UUID
    to_warehouse_id: UUID
    lot_id: UUID
    shipped: Decimal
    received: Decimal
    in_transit: Decimal
    state: str
    sender_id: UUID | None
    sender_confirmed_by_id: UUID | None
    receiver_confirmed_by_id: UUID | None


class ConsumptionRead(ApiModel):
    id: UUID
    issue_id: UUID
    used: Decimal | None
    held: Decimal | None
    returned: Decimal
    source: str
    recorded_by: UUID
    at: datetime
    status: str


class CountRead(ApiModel):
    id: UUID
    warehouse_id: UUID
    lot_id: UUID
    expected: Decimal
    actual: Decimal
    difference: Decimal
    counted_by: UUID
    balance_version: int
    state: str
    approved_by: UUID | None
    before: Decimal | None
    after: Decimal | None
    adjustment_id: UUID | None
    decision_reason: str | None


class ReplenishmentRead(ApiModel):
    id: UUID
    site_id: UUID
    warehouse_id: UUID
    material_id: UUID
    quantity: Decimal
    maker_id: UUID
    state: str

"""Lắp ráp ứng dụng với PostgreSQL thật: một factory kết nối dùng chung, các repository Pg, service và cầu nối liên module.

Chỉ chạy khi có VCLEAN_DATABASE_URL (xem main.create_app_from_env). Thiếu thành phần nào thì truyền None để router
tương ứng tiếp tục fail closed 503 thay vì chạy với cấu hình đoán.
"""
from collections.abc import Callable
from decimal import Decimal
from uuid import UUID

from fastapi import FastAPI

from app.adapters.contracts_cleaning import (CleaningOrderResultProvider, CleaningSlotPublisher,
                                             CleaningZoneVersionProvider)
from app.adapters.operations_sources import (
    CleaningWorkSummaryProvider, InventorySummaryAdapter, ResourcesReadAdapter, ResourcesRobotSummaryAdapter,
)
from app.core.auth_pg import PgAuthRepository
from app.core.pg import connect_from_dsn
from app.core.sessions import IdentityVerifier
from app.modules.admin.repository_pg import PgAdminRepository
from app.modules.admin.service import AdminService
from app.modules.cleaning.repository_pg import PgCleaningRepository
from app.modules.cleaning.service import CleaningService
from app.modules.contracts.repository_pg import PgContractsRepository
from app.modules.contracts.service import ContractsService
from app.modules.field.repository_pg import PgFieldRepository
from app.modules.field.service import FieldService
from app.modules.inventory.repository_pg import PgInventoryRepository
from app.modules.inventory.service import InventoryService
from app.modules.operations.repository_pg import PgOperationsRepository
from app.modules.operations.service import OperationsService
from app.modules.resources.repository_pg import PgResourcesRepository
from app.modules.resources.service import ResourcesService


def site_timezone_lookup(connect) -> Callable[[UUID], str]:
    """Múi giờ của cơ sở từ org.sites; không có cơ sở thì lỗi rõ ràng (không đoán múi giờ)."""

    def lookup(site_id: UUID) -> str:
        with connect() as conn:
            row = conn.execute("select timezone from org.sites where id = %s", (site_id,)).fetchone()
        if row is None:
            raise LookupError("site not found")
        return row[0]

    return lookup


def build_services(database_url: str, *, identity_verifier: IdentityVerifier | None = None,
                   system_actor_id: UUID | None = None) -> dict:
    connect = connect_from_dsn(database_url)
    auth = PgAuthRepository(connect)
    tz = site_timezone_lookup(connect)

    cleaning = CleaningService(PgCleaningRepository(connect), tz)
    contracts_repo = PgContractsRepository(connect)
    box: dict[str, ContractsService] = {}

    def zone_version_of(site_id: UUID, occurrence) -> UUID:
        obligation = box["svc"].get_obligation(site_id, occurrence.obligation_id)
        if obligation is None:
            raise LookupError("obligation not found")
        if cleaning.zone_version(site_id, obligation.zone_version_id) is None:
            raise LookupError("zone version not found at site")
        return obligation.zone_version_id

    def qty_of(site_id: UUID, occurrence_id: UUID) -> Decimal:
        occurrence = contracts_repo.get_occurrence(site_id, occurrence_id)
        if occurrence is None:
            raise LookupError("occurrence not found")
        return occurrence.qty

    publisher = (CleaningSlotPublisher(cleaning, zone_version_of, system_actor_id)
                 if system_actor_id is not None else None)  # thiếu tài khoản hệ thống: contracts không công bố lịch (503)
    contracts = ContractsService(
        contracts_repo, site_timezone=tz, zone_version_provider=CleaningZoneVersionProvider(cleaning),
        slot_publisher=publisher, order_result_provider=CleaningOrderResultProvider(cleaning, qty_of))
    box["svc"] = contracts

    inventory = InventoryService(PgInventoryRepository(connect))
    resources = ResourcesService(PgResourcesRepository(connect))  # lệnh robot tắt (commands_enabled=False)
    operations = OperationsService(
        PgOperationsRepository(connect),
        work_summary=CleaningWorkSummaryProvider(cleaning, tz),
        inventory_summary=InventorySummaryAdapter(inventory, tz),
        robot_summary=ResourcesRobotSummaryAdapter(resources),
        resources=ResourcesReadAdapter(resources),
    )

    return {
        "auth_repo": auth,
        "session_store": auth,
        "identity_verifier": identity_verifier,
        "inventory_service": inventory,
        "cleaning_service": cleaning,
        "resources_service": resources,
        "operations_service": operations,
        "field_service": FieldService(PgFieldRepository(connect)),  # P01 chưa có đủ user/employee mapping và ghi inspection qua service
        "contracts_service": contracts,
        "admin_service": AdminService(PgAdminRepository(connect)),
    }


def build_app(database_url: str, *, identity_verifier: IdentityVerifier | None = None,
              system_actor_id: UUID | None = None) -> FastAPI:
    from app.main import create_app

    return create_app(**build_services(database_url, identity_verifier=identity_verifier,
                                       system_actor_id=system_actor_id))

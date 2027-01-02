import logging
import os
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from app.core.auth import AuthError, AuthRepository, resolve_access
from app.core.auth_router import router as auth_router
from app.core.pg import DatabaseUnavailableError
from app.core.sessions import IdentityVerifier, SessionStore
from app.modules.admin.domain import ROLE_PERMISSIONS, is_allowed
from app.modules.admin.router import AdminAccessContext
from app.modules.admin.router import router as admin_router
from app.modules.admin.service import AdminService
from app.modules.cleaning.router import CleaningAccessContext
from app.modules.contracts.router import ContractsAccessContext
from app.modules.contracts.router import router as contracts_router
from app.modules.contracts.service import ContractsService
from app.modules.field.domain import FieldAccessContext
from app.modules.field.router import router as field_router
from app.modules.field.service import FieldService
from app.modules.operations.router import OperationsAccessContext
from app.modules.operations.router import router as operations_router
from app.modules.operations.service import OperationsService
from app.modules.resources.router import ResourcesAccessContext
from app.modules.resources.router import router as resources_router
from app.modules.resources.service import ResourcesService
from app.modules.cleaning.router import router as cleaning_router
from app.modules.cleaning.service import CleaningService
from app.modules.inventory.router import InventoryAccessContext
from app.modules.inventory.router import router as inventory_router
from app.modules.inventory.service import InventoryService

logger = logging.getLogger(__name__)
api = APIRouter(prefix="/api")


@api.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def _access(request: Request):
    """Tải AccessContext từ phiên máy chủ; định danh và vai trò không bao giờ lấy từ header do client tự khai."""
    repo: AuthRepository | None = getattr(request.app.state, "auth_repo", None)
    if repo is None:
        raise HTTPException(status_code=503, detail="auth repository is not configured")
    try:
        return resolve_access(repo, request.headers.get("Authorization"), request.headers.get("X-Site-Id"),
                              datetime.now(timezone.utc))
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    except HTTPException:
        raise
    except Exception as exc:  # lỗi hạ tầng (DB/kết nối) phải fail closed bằng 503, không lộ chi tiết
        logger.exception("auth backend unavailable")
        raise HTTPException(status_code=503, detail="auth backend unavailable") from exc


@api.get("/auth/me")
def me(request: Request) -> dict:
    """Danh tính + quyền hiệu lực của phiên tại cơ sở X-Site-Id (để UI ẩn/hiện thao tác; máy chủ vẫn kiểm tra từng lệnh).

    permissions = quyền ở cấp toàn cơ sở (đã áp quyền có điều kiện, deny và loại trừ); scoped_permissions = quyền chỉ hiệu lực trên một tài nguyên cụ thể
    (hợp đồng/khu vực/...), để UI không ẩn nhầm thao tác; máy chủ vẫn kiểm tra từng tài nguyên.
    """
    ctx = _access(request)
    roles = sorted({g.role.value for g in ctx.grants if g.site_id == ctx.site_id and g.user_id == ctx.user_id
                    and g.state == "active" and (g.valid_to is None or g.valid_to > ctx.now) and g.valid_from <= ctx.now})
    candidates = {p for g in ctx.grants if g.site_id == ctx.site_id for p in ROLE_PERMISSIONS[g.role]}
    permissions = sorted(p for p in candidates if is_allowed(ctx.grants, ctx.user_id, ctx.site_id, p, ctx.now))
    candidates_scoped = {(p, kind, str(target))  # tập hợp: grant trùng phạm vi không tạo mục lặp
                         for g in ctx.grants if g.site_id == ctx.site_id and g.user_id == ctx.user_id
                         and g.state == "active" for kind, target in g.scopes if kind != "site" and target is not None
                         for p in ROLE_PERMISSIONS[g.role] if p not in permissions}
    scoped = [{"permission": p, "scope_kind": kind, "scope_id": target} for p, kind, target in sorted(candidates_scoped)
              if is_allowed(ctx.grants, ctx.user_id, ctx.site_id, p, ctx.now, (kind, UUID(target)))]
    return {"user_id": str(ctx.user_id), "site_id": str(ctx.site_id), "roles": roles, "permissions": permissions,
            "scoped_permissions": scoped, "site_ids": sorted(str(s) for s in ctx.session_site_ids)}


def _inventory_context(request: Request) -> InventoryAccessContext:
    ctx = _access(request)
    return InventoryAccessContext(ctx.user_id, ctx.site_id, ctx.grants, ctx.now, ctx.org_id)


def _cleaning_context(request: Request) -> CleaningAccessContext:
    ctx = _access(request)
    return CleaningAccessContext(ctx.user_id, ctx.site_id, ctx.grants, ctx.now)


def _resources_context(request: Request) -> ResourcesAccessContext:
    ctx = _access(request)
    return ResourcesAccessContext(ctx.user_id, ctx.site_id, ctx.grants, ctx.now, ctx.org_id)


def _operations_context(request: Request) -> OperationsAccessContext:
    ctx = _access(request)
    return OperationsAccessContext(ctx.user_id, ctx.site_id, ctx.grants, ctx.now, ctx.org_id, ctx.session_site_ids)


def _contracts_context(request: Request) -> ContractsAccessContext:
    ctx = _access(request)
    return ContractsAccessContext(ctx.user_id, ctx.site_id, ctx.grants, ctx.now, ctx.org_id)


def _admin_context(request: Request) -> AdminAccessContext:
    ctx = _access(request)
    return AdminAccessContext(ctx.user_id, ctx.site_id, ctx.grants, ctx.now, ctx.org_id)


def _device_id(request: Request) -> UUID | None:
    """Mã bản cài đặt ngoại tuyến do client khai (UUID). KHÔNG dùng để cấp quyền: định danh và quyền luôn lấy từ
    phiên máy chủ; mã này chỉ tách hàng đợi/idempotency theo (cơ sở, người dùng, thiết bị)."""
    raw = request.headers.get("X-Device-Id")
    if raw is None:
        return None
    try:
        return UUID(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="X-Device-Id không hợp lệ") from exc


def _field_context(request: Request) -> FieldAccessContext:
    ctx = _access(request)
    return FieldAccessContext(ctx.user_id, ctx.site_id, ctx.grants, ctx.now, ctx.session_site_ids, ctx.org_id,
                              _device_id(request))


def create_app(auth_repo: AuthRepository | None = None, inventory_service: InventoryService | None = None,
               cleaning_service: CleaningService | None = None, resources_service: ResourcesService | None = None,
               operations_service: OperationsService | None = None,
               field_service: FieldService | None = None, contracts_service: ContractsService | None = None,
               session_store: SessionStore | None = None,
               identity_verifier: IdentityVerifier | None = None,
               admin_service: AdminService | None = None) -> FastAPI:
    app = FastAPI(title="T10 V-CLEAN")

    @app.exception_handler(DatabaseUnavailableError)
    def _database_unavailable(request: Request, exc: DatabaseUnavailableError) -> JSONResponse:
        # Lưới an toàn: lỗi hạ tầng DB lọt từ service (vd tra múi giờ) là 503, không phải 500 và không lộ chi tiết.
        logger.warning("database unavailable on %s", request.url.path)
        headers = {"Retry-After": "5"} if getattr(exc, "retryable", False) else None
        return JSONResponse(status_code=503, content={"detail": "dịch vụ dữ liệu tạm thời không khả dụng"}, headers=headers)

    app.state.auth_repo = auth_repo
    app.state.inventory_service = inventory_service
    app.state.inventory_access_context_provider = _inventory_context
    app.state.session_store = session_store
    app.state.identity_verifier = identity_verifier
    app.include_router(api)
    app.include_router(auth_router)
    app.include_router(inventory_router)
    app.state.cleaning_service = cleaning_service
    app.state.cleaning_access_context_provider = _cleaning_context
    app.include_router(cleaning_router)
    app.state.resources_service = resources_service
    app.state.resources_access_context_provider = _resources_context
    app.include_router(resources_router)
    app.state.operations_service = operations_service
    app.state.operations_access_context_provider = _operations_context
    app.include_router(operations_router)
    app.state.field_service = field_service
    app.state.field_access_context_provider = _field_context
    app.include_router(field_router)
    app.state.contracts_service = contracts_service
    app.state.contracts_access_context_provider = _contracts_context
    app.include_router(contracts_router)
    app.state.admin_service = admin_service
    app.state.admin_access_context_provider = _admin_context
    app.include_router(admin_router)
    return app


def create_app_from_env() -> FastAPI:
    """Có VCLEAN_DATABASE_URL: nối PostgreSQL thật (app.bootstrap); không có: khung rỗng, các router fail closed 503."""
    dsn = os.environ.get("VCLEAN_DATABASE_URL")
    if not dsn:
        return create_app()
    from app.bootstrap import build_app

    raw_actor = os.environ.get("VCLEAN_SYSTEM_ACTOR_ID")
    verifier = None
    secret = os.environ.get("VCLEAN_DEV_LOGIN_SECRET")
    if secret and os.environ.get("VCLEAN_ENV") == "dev":  # đăng nhập dev: chỉ khi env=dev VÀ có secret
        from app.core.dev_login import DevIdentityVerifier

        verifier = DevIdentityVerifier(secret)
    return build_app(dsn, identity_verifier=verifier, system_actor_id=UUID(raw_actor) if raw_actor else None)


app = create_app_from_env()

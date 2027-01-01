from datetime import datetime, timezone

from fastapi import APIRouter, FastAPI, HTTPException, Request

from app.core.auth import AuthError, AuthRepository, resolve_access
from app.modules.cleaning.router import CleaningAccessContext
from app.modules.cleaning.router import router as cleaning_router
from app.modules.cleaning.service import CleaningService
from app.modules.inventory.router import InventoryAccessContext
from app.modules.inventory.router import router as inventory_router
from app.modules.inventory.service import InventoryService

api = APIRouter(prefix="/api")


@api.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def _inventory_context(request: Request) -> InventoryAccessContext:
    repo: AuthRepository | None = getattr(request.app.state, "auth_repo", None)
    if repo is None:
        raise HTTPException(status_code=503, detail="auth repository is not configured")
    try:
        ctx = resolve_access(repo, request.headers.get("Authorization"), request.headers.get("X-Site-Id"),
                             datetime.now(timezone.utc))
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return InventoryAccessContext(ctx.user_id, ctx.site_id, ctx.grants, ctx.now, ctx.org_id)


def _cleaning_context(request: Request) -> CleaningAccessContext:
    inv = _inventory_context(request)
    return CleaningAccessContext(inv.user_id, inv.site_id, inv.grants, inv.now)


def create_app(auth_repo: AuthRepository | None = None, inventory_service: InventoryService | None = None,
               cleaning_service: CleaningService | None = None) -> FastAPI:
    app = FastAPI(title="T10 V-CLEAN")
    app.state.auth_repo = auth_repo
    app.state.inventory_service = inventory_service
    app.state.inventory_access_context_provider = _inventory_context
    app.include_router(api)
    app.include_router(inventory_router)
    app.state.cleaning_service = cleaning_service
    app.state.cleaning_access_context_provider = _cleaning_context
    app.include_router(cleaning_router)
    return app


app = create_app()

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.admin.router import router as admin_router
from app.ai_gateway.router import router as ai_router
from app.approvals.router import router as approvals_router
from app.auth.dependencies import Principal, get_current_principal
from app.auth.jwks import SupabaseIdentityProvider
from app.core.config import get_settings
from app.core.db import dispose_engine
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestContextAndSecurityMiddleware
from app.core.redis import UpstashRestRedisClient
from app.finance.router import router as finance_router
from app.lifecycle.router import router as lifecycle_router
from app.mcp.router import router as mcp_router


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    yield
    await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="Personal Finance Platform API",
        version="0.4.0",
        lifespan=_lifespan,
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/v1/docs" if settings.app_env != "production" else None,
        redoc_url=None,
    )
    app.include_router(finance_router)
    app.include_router(ai_router)
    app.include_router(mcp_router)
    app.include_router(approvals_router)
    app.include_router(admin_router)
    app.include_router(lifecycle_router)

    app.add_middleware(RequestContextAndSecurityMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-Request-ID",
            "Idempotency-Key",
            "If-Match",
            "X-Admin-Reason",
            "X-CSRF-Token",
        ],
    )
    register_exception_handlers(app)

    @app.get("/health/live", tags=["health"])
    async def health_live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready", tags=["health"])
    async def health_ready() -> dict[str, object]:
        cfg = get_settings()
        redis_client = UpstashRestRedisClient(
            cfg.upstash_redis_rest_url, cfg.upstash_redis_rest_token
        )
        redis_ok = False
        if redis_client.is_configured:
            try:
                redis_ok = await redis_client.ping()
            except Exception:
                redis_ok = False

        auth_provider = SupabaseIdentityProvider(
            jwks_url=cfg.supabase_jwks_url,
            audience=cfg.supabase_jwt_audience,
        )
        auth_ok = False
        try:
            auth_ok = await auth_provider.check_health()
        except Exception:
            auth_ok = False

        overall = "ready" if (redis_ok and auth_ok) else "degraded"
        return {
            "status": overall,
            "checks": {
                "redis_upstash": "ok" if redis_ok else "unreachable",
                "supabase_auth_jwks": "ok" if auth_ok else "unreachable",
            },
        }

    @app.get("/api/v1/meta", tags=["system"])
    async def api_meta() -> dict[str, object]:
        cfg = get_settings()
        return {
            "service": cfg.app_name,
            "version": "0.1.0",
            "default_currency": cfg.default_currency,
            "financial_year_start_month": cfg.default_fy_start_month,
            "environment": cfg.app_env,
        }

    @app.get("/api/v1/auth/me", tags=["auth"])
    async def auth_me(principal: Principal = Depends(get_current_principal)) -> dict[str, object]:
        return {
            "user_id": principal.user_id,
            "principal_type": principal.principal_type,
            "mfa_verified": principal.mfa_verified,
        }

    return app


app = create_app()

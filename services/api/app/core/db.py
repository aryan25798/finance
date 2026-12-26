from __future__ import annotations

from collections.abc import AsyncGenerator
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings

if TYPE_CHECKING:
    from app.auth.dependencies import Principal

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_async_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        settings = get_settings()
        if not settings.database_url:
            raise RuntimeError("DATABASE_URL is not configured.")
        _engine = create_async_engine(
            settings.database_url,
            pool_size=5,
            max_overflow=5,
            pool_pre_ping=True,
            connect_args={"statement_cache_size": 0},  # Required for PgBouncer transaction pooler
        )
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=get_async_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
        )
    return _session_factory


async def dispose_engine() -> None:
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None


async def get_db_session() -> AsyncGenerator[AsyncSession]:
    factory = get_session_factory()
    async with factory() as session:
        yield session


async def set_rls_context(
    session: AsyncSession,
    *,
    user_id: str,
    principal_type: str = "USER",
    request_id: str = "unknown",
) -> None:
    """Set transaction-local RLS context so values clear on commit/rollback."""
    await session.execute(
        text(
            "SELECT set_config('app.current_user_id', :uid, true), "
            "set_config('app.current_principal', :ptype, true), "
            "set_config('app.request_id', :req_id, true)"
        ),
        {"uid": user_id, "ptype": principal_type, "req_id": request_id},
    )


async def ensure_user_profile(session: AsyncSession, principal: Principal) -> UUID:
    """Idempotently maps a verified auth subject to finance.user_profiles.id."""
    settings = get_settings()
    row = (
        await session.execute(
            text(
                """
                INSERT INTO finance.user_profiles
                    (auth_subject, email, default_currency, fy_start_month)
                VALUES
                    (:sub, :email, :currency, :fy_month)
                ON CONFLICT (auth_subject) DO UPDATE
                    SET updated_at = finance.user_profiles.updated_at
                RETURNING id
                """
            ),
            {
                "sub": principal.user_id,
                "email": principal.email,
                "currency": settings.default_currency,
                "fy_month": settings.default_fy_start_month,
            },
        )
    ).first()
    assert row is not None
    return UUID(str(row[0]))

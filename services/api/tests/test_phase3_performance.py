"""Phase 3 performance & bounded-query verification tests."""

from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.auth.dependencies import Principal, get_current_principal
from app.core.config import get_settings
from app.core.db import dispose_engine
from app.main import create_app


@pytest.mark.asyncio
async def test_transactions_rejects_unbounded_page_limit() -> None:
    app = create_app()
    app.dependency_overrides[get_current_principal] = lambda: Principal(
        user_id=str(uuid4()), email="perf@test.local"
    )
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get("/api/v1/transactions?limit=500")
            assert resp.status_code == 422
            assert resp.json()["error"]["code"] == "VALIDATION_ERROR"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_phase3_list_endpoints_live() -> None:
    if not get_settings().database_url:
        pytest.skip("DATABASE_URL not configured")

    sub = str(uuid4())
    app = create_app()
    app.dependency_overrides[get_current_principal] = lambda: Principal(
        user_id=sub, email="perf2@test.local"
    )
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            for endpoint in (
                "/api/v1/dashboard/spending-by-category",
                "/api/v1/budgets",
                "/api/v1/goals",
                "/api/v1/subscriptions",
                "/api/v1/loans",
            ):
                resp = await client.get(endpoint)
                assert resp.status_code == 200, f"{endpoint} returned {resp.status_code}"
                assert resp.json()["items"] == []
    finally:
        app.dependency_overrides.clear()
        from sqlalchemy import text

        from app.core.db import get_session_factory

        async with get_session_factory()() as session:
            await session.execute(
                text("DELETE FROM finance.user_profiles WHERE auth_subject = :sub"),
                {"sub": sub},
            )
            await session.commit()
        await dispose_engine()

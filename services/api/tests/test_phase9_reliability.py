"""Phase 9 reliability tests: Redis failure degradation & deep cursor pagination integrity."""

from datetime import date
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.auth.dependencies import Principal, get_current_principal
from app.core.config import get_settings
from app.core.db import dispose_engine, get_session_factory
from app.core.redis import UpstashRestRedisClient
from app.finance import service as finance_service
from app.main import create_app


@pytest.mark.asyncio
async def test_phase9_graceful_degradation_and_deep_cursor_integrity() -> None:
    if not get_settings().database_url:
        pytest.skip("DATABASE_URL not configured")

    sub = str(uuid4())
    app = create_app()
    app.dependency_overrides[get_current_principal] = lambda: Principal(
        user_id=sub, email="rel9@test.local"
    )
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            acc = await client.post(
                "/api/v1/accounts",
                headers={"Idempotency-Key": f"rel-{uuid4()}"},
                json={"name": "Rel Bank", "account_type": "BANK", "opening_balance": "50000.00"},
            )
            assert acc.status_code == 201
            aid = acc.json()["id"]

            async with get_session_factory()() as session:
                uid_row = (
                    await session.execute(
                        text("SELECT id FROM finance.user_profiles WHERE auth_subject = :sub"),
                        {"sub": sub},
                    )
                ).first()
                assert uid_row is not None
                uid = uid_row[0]

                # Graceful degradation when Redis is unreachable
                broken_redis = UpstashRestRedisClient(
                    "https://invalid.local.example", "bad-token", timeout_s=0.5
                )
                dash = await finance_service.get_dashboard_summary(
                    session, user_id=uid, currency="INR", redis=broken_redis
                )
                assert dash["currency"] == "INR"
                assert dash["cache_hit"] is False

                # Seed 35 transactions for deep pagination integrity check
                await session.execute(
                    text(
                        """
                        INSERT INTO finance.transactions
                            (user_id, account_id, txn_type, amount, signed_amount,
                             currency, txn_date, description, status)
                        SELECT CAST(:uid AS uuid), CAST(:aid AS uuid), 'EXPENSE',
                               50.0000, -50.0000, 'INR', :tdate,
                               'Rel txn ' || g::text, 'POSTED'
                        FROM generate_series(1, 35) AS g
                        """
                    ),
                    {"uid": str(uid), "aid": aid, "tdate": date.today()},
                )
                await session.commit()

            seen: set[str] = set()
            cursor: str | None = None
            while True:
                params = {"limit": "10"}
                if cursor:
                    params["cursor"] = cursor
                resp = await client.get("/api/v1/transactions", params=params)
                assert resp.status_code == 200
                body = resp.json()
                for item in body["items"]:
                    assert item["id"] not in seen
                    seen.add(item["id"])
                if not body["has_more"]:
                    break
                cursor = body["next_cursor"]
            assert len(seen) == 35
    finally:
        app.dependency_overrides.clear()
        async with get_session_factory()() as session:
            uid_row = (
                await session.execute(
                    text("SELECT id FROM finance.user_profiles WHERE auth_subject = :sub"),
                    {"sub": sub},
                )
            ).first()
            if uid_row is not None:
                uid = str(uid_row[0])
                await session.execute(
                    text("DELETE FROM finance.transactions WHERE user_id = :uid"), {"uid": uid}
                )
                await session.execute(
                    text("DELETE FROM finance.account_balances WHERE user_id = :uid"), {"uid": uid}
                )
                await session.execute(
                    text("DELETE FROM finance.accounts WHERE user_id = :uid"), {"uid": uid}
                )
                await session.execute(
                    text("DELETE FROM security.idempotency_keys WHERE user_id = :uid"), {"uid": uid}
                )
                await session.execute(
                    text("DELETE FROM finance.user_profiles WHERE id = :uid"), {"uid": uid}
                )
                await session.commit()
        await dispose_engine()

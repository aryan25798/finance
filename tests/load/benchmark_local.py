"""Real async smoke benchmark measuring p50/p95/p99 against live Supabase + Upstash."""

import asyncio
import statistics
import time
from datetime import date
from uuid import uuid4

from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.auth.dependencies import Principal, get_current_principal
from app.core.db import dispose_engine, get_session_factory
from app.main import create_app


def _pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, int(round((p / 100.0) * (len(ordered) - 1))))
    return round(ordered[idx], 2)


async def run_benchmark() -> None:
    sub = str(uuid4())
    app = create_app()
    app.dependency_overrides[get_current_principal] = lambda: Principal(
        user_id=sub, email="bench@test.local"
    )
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Burst 30 concurrent /api/v1/meta requests
            async def hit_meta() -> float:
                t0 = time.perf_counter()
                r = await client.get("/api/v1/meta")
                assert r.status_code == 200
                return (time.perf_counter() - t0) * 1000

            meta_ms = await asyncio.gather(*[hit_meta() for _ in range(30)])
            print(
                f"[meta x30 concurrent] p50={_pct(meta_ms, 50)}ms "
                f"p95={_pct(meta_ms, 95)}ms p99={_pct(meta_ms, 99)}ms errors=0"
            )

            # 2. Seed 1 account + 60 transactions directly inside one SQL batch
            acc = await client.post(
                "/api/v1/accounts",
                headers={"Idempotency-Key": f"bench-{uuid4()}"},
                json={"name": "Bench", "account_type": "BANK", "opening_balance": "100000.00"},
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
                uid = str(uid_row[0])
                await session.execute(
                    text(
                        """
                        INSERT INTO finance.transactions
                            (user_id, account_id, txn_type, amount, signed_amount,
                             currency, txn_date, description, status)
                        SELECT CAST(:uid AS uuid), CAST(:aid AS uuid), 'EXPENSE',
                               100.0000, -100.0000, 'INR', :tdate,
                               'Bench txn ' || g::text, 'POSTED'
                        FROM generate_series(1, 60) AS g
                        """
                    ),
                    {"uid": uid, "aid": aid, "tdate": date.today()},
                )
                await session.commit()

            # 3. Cold vs warm Upstash Redis dashboard summary
            t0 = time.perf_counter()
            d_cold = await client.get("/api/v1/dashboard/summary")
            cold_ms = round((time.perf_counter() - t0) * 1000, 2)
            assert d_cold.status_code == 200

            t0 = time.perf_counter()
            d_warm = await client.get("/api/v1/dashboard/summary")
            warm_ms = round((time.perf_counter() - t0) * 1000, 2)
            assert d_warm.status_code == 200
            print(
                f"[dashboard] cold={cold_ms}ms (cache_hit={d_cold.json().get('cache_hit')}) "
                f"warm={warm_ms}ms (cache_hit={d_warm.json().get('cache_hit')})"
            )

            # 4. 6-page deep cursor pagination sweep (60 rows, limit=10)
            seen: set[str] = set()
            page_ms: list[float] = []
            cursor: str | None = None
            pages = 0
            while True:
                params = {"limit": "10"}
                if cursor:
                    params["cursor"] = cursor
                t0 = time.perf_counter()
                resp = await client.get("/api/v1/transactions", params=params)
                page_ms.append((time.perf_counter() - t0) * 1000)
                assert resp.status_code == 200
                body = resp.json()
                pages += 1
                for item in body["items"]:
                    assert item["id"] not in seen, "Duplicate row across cursor pages!"
                    seen.add(item["id"])
                if not body["has_more"]:
                    break
                cursor = body["next_cursor"]

            assert len(seen) == 60, f"Expected 60 unique rows, got {len(seen)}"
            print(
                f"[cursor sweep 60 rows / {pages} pages] "
                f"p50={_pct(page_ms, 50)}ms p95={_pct(page_ms, 95)}ms "
                f"avg={round(statistics.mean(page_ms), 2)}ms dupes=0 gaps=0"
            )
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


if __name__ == "__main__":
    asyncio.run(run_benchmark())

"""Live Supabase PostgreSQL Phase 2 integration tests.

Tests real accounts, double-entry ledger, transfer exclusion, splits, reversals,
idempotency, optimistic concurrency, cursor pagination, and cross-user isolation.
"""

from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.auth.dependencies import Principal, get_current_principal
from app.core.config import get_settings
from app.core.db import dispose_engine, get_session_factory
from app.main import create_app


async def _cleanup_test_user(auth_subject: str) -> None:
    factory = get_session_factory()
    async with factory() as session:
        row = (
            await session.execute(
                text("SELECT id FROM finance.user_profiles WHERE auth_subject = :sub"),
                {"sub": auth_subject},
            )
        ).first()
        if row is None:
            return
        uid = str(row[0])
        # Ledger immutability trigger forbids DELETE; disable ONLY inside test cleanup txn
        await session.execute(
            text("ALTER TABLE finance.ledger_entries DISABLE TRIGGER trg_ledger_entries_immutable")
        )
        await session.execute(
            text("DELETE FROM finance.ledger_entries WHERE user_id = :uid"), {"uid": uid}
        )
        await session.execute(
            text("ALTER TABLE finance.ledger_entries ENABLE TRIGGER trg_ledger_entries_immutable")
        )
        for tbl in (
            "finance.goal_contributions",
            "finance.savings_goals",
            "finance.subscriptions",
            "finance.loan_emi_schedules",
            "finance.loans",
            "finance.budget_categories",
            "finance.budgets",
            "finance.transaction_splits",
            "finance.transactions",
            "finance.account_balances",
            "finance.accounts",
            "security.idempotency_keys",
        ):
            await session.execute(text(f"DELETE FROM {tbl} WHERE user_id = :uid"), {"uid": uid})
        await session.execute(
            text("DELETE FROM finance.user_profiles WHERE id = :uid"), {"uid": uid}
        )
        await session.commit()


@pytest.mark.asyncio
async def test_phase2_end_to_end_finance_invariants() -> None:
    if not get_settings().database_url:
        pytest.skip("DATABASE_URL not configured")

    sub_a = str(uuid4())
    sub_b = str(uuid4())
    active_principal = Principal(user_id=sub_a, email="usera@test.local")

    app = create_app()
    app.dependency_overrides[get_current_principal] = lambda: active_principal

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            today = date.today()

            # 1. Create two accounts for User A (with idempotency replay check)
            acc_key = f"acc-{uuid4()}"
            r1 = await client.post(
                "/api/v1/accounts",
                headers={"Idempotency-Key": acc_key},
                json={
                    "name": "HDFC Savings",
                    "account_type": "SAVINGS",
                    "currency": "INR",
                    "opening_balance": "10000.00",
                },
            )
            assert r1.status_code == 201
            acc_a1 = r1.json()

            # Exact replay returns identical account
            r1_replay = await client.post(
                "/api/v1/accounts",
                headers={"Idempotency-Key": acc_key},
                json={
                    "name": "HDFC Savings",
                    "account_type": "SAVINGS",
                    "currency": "INR",
                    "opening_balance": "10000.00",
                },
            )
            assert r1_replay.status_code == 201
            assert r1_replay.json()["id"] == acc_a1["id"]

            # Conflicting payload with same key -> 409
            r1_conflict = await client.post(
                "/api/v1/accounts",
                headers={"Idempotency-Key": acc_key},
                json={
                    "name": "DIFFERENT",
                    "account_type": "SAVINGS",
                    "currency": "INR",
                    "opening_balance": "999.00",
                },
            )
            assert r1_conflict.status_code == 409

            r2 = await client.post(
                "/api/v1/accounts",
                headers={"Idempotency-Key": f"acc-{uuid4()}"},
                json={
                    "name": "ICICI Bank",
                    "account_type": "BANK",
                    "currency": "INR",
                    "opening_balance": "5000.00",
                },
            )
            assert r2.status_code == 201
            acc_a2 = r2.json()

            # 2. Optimistic concurrency check on account update
            bad_upd = await client.patch(
                f"/api/v1/accounts/{acc_a1['id']}",
                json={"name": "Stale", "version": 99},
            )
            assert bad_upd.status_code == 409

            # 3. Record INCOME (+50000), EXPENSE (-2000 with split), and TRANSFER (3000)
            inc = await client.post(
                "/api/v1/transactions",
                headers={"Idempotency-Key": f"txn-{uuid4()}"},
                json={
                    "account_id": acc_a1["id"],
                    "txn_type": "INCOME",
                    "amount": "50000.00",
                    "txn_date": str(today),
                    "description": "Monthly Salary",
                },
            )
            assert inc.status_code == 201

            exp = await client.post(
                "/api/v1/transactions",
                headers={"Idempotency-Key": f"txn-{uuid4()}"},
                json={
                    "account_id": acc_a1["id"],
                    "txn_type": "EXPENSE",
                    "amount": "2000.00",
                    "txn_date": str(today),
                    "description": "Groceries and snacks",
                    "splits": [
                        {"amount": "1500.00", "notes": "Groceries"},
                        {"amount": "500.00", "notes": "Snacks"},
                    ],
                },
            )
            assert exp.status_code == 201
            exp_id = exp.json()["id"]

            # Invalid split sum rejected
            bad_split = await client.post(
                "/api/v1/transactions",
                headers={"Idempotency-Key": f"txn-{uuid4()}"},
                json={
                    "account_id": acc_a1["id"],
                    "txn_type": "EXPENSE",
                    "amount": "100.00",
                    "txn_date": str(today),
                    "splits": [{"amount": "80.00"}],
                },
            )
            assert bad_split.status_code == 400

            # Internal TRANSFER (must NOT affect dashboard income/expense)
            xfer = await client.post(
                "/api/v1/transactions",
                headers={"Idempotency-Key": f"txn-{uuid4()}"},
                json={
                    "account_id": acc_a1["id"],
                    "destination_account_id": acc_a2["id"],
                    "txn_type": "TRANSFER",
                    "amount": "3000.00",
                    "txn_date": str(today),
                    "description": "Move to ICICI",
                },
            )
            assert xfer.status_code == 201
            assert xfer.json()["transfer_pair_id"]

            # 4. Dashboard excludes TRANSFER!
            dash = await client.get("/api/v1/dashboard/summary")
            assert dash.status_code == 200
            d = dash.json()
            assert Decimal(d["total_balance"]) == Decimal("63000.0000")
            assert Decimal(d["total_income"]) == Decimal("50000.0000")
            assert Decimal(d["total_expense"]) == Decimal("2000.0000")
            assert Decimal(d["net_savings"]) == Decimal("48000.0000")

            # 5. Cursor pagination returns zero duplicates across pages
            p1 = await client.get("/api/v1/transactions?limit=2")
            assert p1.status_code == 200
            body1 = p1.json()
            assert len(body1["items"]) == 2
            assert body1["has_more"] is True
            p2 = await client.get(f"/api/v1/transactions?limit=2&cursor={body1['next_cursor']}")
            assert p2.status_code == 200
            body2 = p2.json()
            ids1 = {x["id"] for x in body1["items"]}
            ids2 = {x["id"] for x in body2["items"]}
            assert ids1.isdisjoint(ids2)

            # 6. Immutable reversal restores balance
            rev = await client.post(
                f"/api/v1/transactions/{exp_id}/reverse",
                headers={"Idempotency-Key": f"rev-{uuid4()}"},
                json={"reason": "Duplicate entry"},
            )
            assert rev.status_code == 200
            dash_after = (await client.get("/api/v1/dashboard/summary")).json()
            assert Decimal(dash_after["total_balance"]) == Decimal("65000.0000")

            # 7. Budgets, Subscriptions, Goals, Loans, Indian FY
            budget = await client.post(
                "/api/v1/budgets",
                json={
                    "name": "December Budget",
                    "period_type": "MONTHLY",
                    "period_start": str(today.replace(day=1)),
                    "period_end": str(today),
                    "total_limit": "10000.00",
                },
            )
            assert budget.status_code == 201
            util = await client.get(f"/api/v1/budgets/{budget.json()['id']}/utilization")
            assert util.status_code == 200

            sub = await client.post(
                "/api/v1/subscriptions",
                json={
                    "name": "Cloud Storage",
                    "billing_cycle": "MONTHLY",
                    "amount": "199.00",
                    "next_renewal_date": str(today + timedelta(days=10)),
                },
            )
            assert sub.status_code == 201
            upcoming = await client.get("/api/v1/subscriptions/upcoming?days=30")
            assert len(upcoming.json()["items"]) == 1

            goal = await client.post(
                "/api/v1/goals",
                json={"name": "Emergency Fund", "target_amount": "100000.00"},
            )
            assert goal.status_code == 201
            contrib = await client.post(
                f"/api/v1/goals/{goal.json()['id']}/contributions",
                json={"amount": "10000.00"},
            )
            assert Decimal(contrib.json()["current_amount"]) == Decimal("10000.0000")

            loan = await client.post(
                "/api/v1/loans",
                json={
                    "lender_name": "Test Bank",
                    "principal": "120000.00",
                    "interest_rate": "10.0",
                    "tenure_months": 12,
                    "start_date": str(today),
                },
            )
            assert loan.status_code == 201
            assert loan.json()["installments_generated"] == 12

            fy = await client.get("/api/v1/reports/financial-year")
            assert fy.status_code == 200
            assert fy.json()["financial_year"].startswith("FY")

            # 8. Cross-user isolation: User B CANNOT access User A's data
            active_principal = Principal(user_id=sub_b, email="userb@test.local")
            b_txns = await client.get("/api/v1/transactions")
            assert b_txns.status_code == 200
            assert b_txns.json()["items"] == []

            b_get_a = await client.get(f"/api/v1/transactions/{exp_id}")
            assert b_get_a.status_code == 404

            b_post_to_a = await client.post(
                "/api/v1/transactions",
                headers={"Idempotency-Key": f"evil-{uuid4()}"},
                json={
                    "account_id": acc_a1["id"],
                    "txn_type": "EXPENSE",
                    "amount": "1.00",
                    "txn_date": str(today),
                },
            )
            assert b_post_to_a.status_code == 404
    finally:
        app.dependency_overrides.clear()
        await _cleanup_test_user(sub_a)
        await _cleanup_test_user(sub_b)
        await dispose_engine()

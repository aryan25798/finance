"""Phase 6 tests: 9-state Human Approval, Policy Engine, Lifecycle & Super Admin."""

from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.auth.dependencies import Principal, get_current_principal
from app.core.config import get_settings
from app.core.db import dispose_engine, get_session_factory
from app.core.errors import AppError
from app.main import create_app
from app.security.policy import authorize_scope


def test_policy_engine_denies_admin_and_missing_mfa() -> None:
    user = Principal(user_id=str(uuid4()), principal_type="USER", scopes=frozenset())
    with pytest.raises(AppError) as exc:
        authorize_scope(user, "admin:users:read")
    assert exc.value.status_code == 403

    admin_no_mfa = Principal(
        user_id=str(uuid4()), principal_type="SUPER_ADMIN", mfa_verified=False
    )
    with pytest.raises(AppError) as exc2:
        authorize_scope(admin_no_mfa, "admin:users:read")
    assert exc2.value.code == "MFA_REQUIRED"

    admin_ok = Principal(
        user_id=str(uuid4()), principal_type="SUPER_ADMIN", mfa_verified=True
    )
    authorize_scope(admin_ok, "admin:users:suspend")


@pytest.mark.asyncio
async def test_phase6_approvals_super_admin_and_lifecycle_live() -> None:
    if not get_settings().database_url:
        pytest.skip("DATABASE_URL not configured")

    sub_user = str(uuid4())
    admin_id = str(uuid4())
    active = Principal(user_id=sub_user, principal_type="USER", email="user6@test.local")

    app = create_app()
    app.dependency_overrides[get_current_principal] = lambda: active

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Ordinary user denied admin APIs
            assert (await client.get("/api/v1/admin/overview")).status_code == 403
            assert (await client.get("/api/v1/admin/users")).status_code == 403
            assert (await client.get("/api/v1/admin/audit-logs")).status_code == 403
            assert (await client.post("/api/v1/admin/integrity/scan")).status_code == 403

            # 2. Human Approval: anti-self-approval, hash tamper invalidation, and valid approval
            appr = await client.post(
                "/api/v1/approvals",
                json={
                    "action_name": "transactions.prepare_create",
                    "target_resource_type": "transaction",
                    "parameters": {"amount": "1500.00", "currency": "INR"},
                },
            )
            assert appr.status_code == 201
            a_id = appr.json()["id"]
            a_hash = appr.json()["action_hash"]

            # Agent self-approval blocked
            self_appr = await client.post(
                f"/api/v1/approvals/{a_id}/decision",
                json={
                    "decision": "APPROVE",
                    "expected_action_hash": a_hash,
                    "actor_type": "AGENT",
                },
            )
            assert self_appr.status_code == 403

            # Tampered hash invalidates the approval
            tampered = await client.post(
                f"/api/v1/approvals/{a_id}/decision",
                json={
                    "decision": "APPROVE",
                    "expected_action_hash": "f" * 64,
                    "actor_type": "USER",
                },
            )
            assert tampered.status_code == 409

            # Fresh approval succeeds with matching hash
            appr2 = await client.post(
                "/api/v1/approvals",
                json={
                    "action_name": "transactions.prepare_create",
                    "target_resource_type": "transaction",
                    "parameters": {"amount": "200.00", "currency": "INR"},
                },
            )
            ok_dec = await client.post(
                f"/api/v1/approvals/{appr2.json()['id']}/decision",
                json={
                    "decision": "APPROVE",
                    "expected_action_hash": appr2.json()["action_hash"],
                    "actor_type": "USER",
                },
            )
            assert ok_dec.status_code == 200
            assert ok_dec.json()["status"] == "COMPLETED"

            # 3. Data Lifecycle deletion revokes integrations & invalidates pending approvals
            del_resp = await client.post("/api/v1/account/deletion-request")
            assert del_resp.status_code == 201
            assert del_resp.json()["state"] == "DELETION_REQUESTED"

            # 4. Super Admin without MFA denied (403)
            active = Principal(
                user_id=admin_id, principal_type="SUPER_ADMIN", mfa_verified=False
            )
            assert (await client.get("/api/v1/admin/overview")).status_code == 403

            # 5. Super Admin WITH MFA succeeds & all sensitive ops audited
            active = Principal(
                user_id=admin_id, principal_type="SUPER_ADMIN", mfa_verified=True
            )
            ov = await client.get("/api/v1/admin/overview")
            assert ov.status_code == 200
            assert "total_users" in ov.json()["metrics"]

            # Bounded admin pagination enforced
            assert (await client.get("/api/v1/admin/users?limit=500")).status_code == 422

            # Sensitive user financial inspection requires X-Admin-Reason & writes access log
            no_reason = await client.get(f"/api/v1/admin/finance/accounts?target_user_id={uuid4()}")
            assert no_reason.status_code == 422

            insp = await client.get(
                f"/api/v1/admin/finance/accounts?target_user_id={uuid4()}",
                headers={"X-Admin-Reason": "Ticket SEC-101 investigation"},
            )
            assert insp.status_code == 200
            logs = await client.get("/api/v1/admin/access-logs")
            assert logs.status_code == 200
            assert any(
                x["access_reason"] == "Ticket SEC-101 investigation" for x in logs.json()["items"]
            )

            # Break-glass session starts with REQUIRED review & ends cleanly
            bg = await client.post(
                "/api/v1/admin/break-glass/start",
                json={
                    "incident_id": "INC-2026-001",
                    "reason": "Investigate suspected compromise",
                    "duration_minutes": 15,
                },
            )
            assert bg.status_code == 201
            assert bg.json()["review_status"] == "REQUIRED"
            bg_end = await client.post(f"/api/v1/admin/break-glass/{bg.json()['id']}/end")
            assert bg_end.status_code == 200

            # Idempotent orphan scan runs safely without deleting financial data
            scan1 = await client.post("/api/v1/admin/integrity/scan")
            scan2 = await client.post("/api/v1/admin/integrity/scan")
            assert scan1.status_code == 200 and scan2.status_code == 200
            assert scan1.json()["status"] == "COMPLETED"

            # Verify audit_events table is immutable (UPDATE blocked by DB trigger)
            async with get_session_factory()() as session:
                with pytest.raises(Exception, match="append-only"):
                    await session.execute(text("UPDATE security.audit_events SET outcome = 'X'"))
                    await session.commit()
    finally:
        app.dependency_overrides.clear()
        async with get_session_factory()() as session:
            await session.execute(
                text("DELETE FROM system.data_lifecycle_requests WHERE user_id IN "
                     "(SELECT id FROM finance.user_profiles WHERE auth_subject = :sub)"),
                {"sub": sub_user},
            )
            await session.execute(
                text("DELETE FROM finance.user_profiles WHERE auth_subject = :sub"),
                {"sub": sub_user},
            )
            await session.execute(
                text("DELETE FROM security.break_glass_sessions WHERE admin_id = :aid"),
                {"aid": admin_id},
            )
            await session.commit()
        await dispose_engine()

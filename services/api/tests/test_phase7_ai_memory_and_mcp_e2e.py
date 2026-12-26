"""Phase 7 tests: Isolated AI Memory & end-to-end live MCP tool wiring."""

from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.ai_gateway.memory import assert_no_secrets_in_memory
from app.auth.dependencies import Principal, get_current_principal
from app.core.config import get_settings
from app.core.db import dispose_engine, get_session_factory
from app.core.errors import AppError
from app.main import create_app


def test_ai_memory_blocks_secrets() -> None:
    for bad in (
        "My UPI PIN is 123456",
        "OTP: 984210",
        "password=SuperSecret123",
        "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.abc.def",
        "sb_secret_abcdef1234567890",
    ):
        with pytest.raises(AppError) as exc:
            assert_no_secrets_in_memory(bad)
        assert exc.value.code == "SECRET_CONTENT_FORBIDDEN"

    assert_no_secrets_in_memory("Prefers monthly summaries in INR.")


@pytest.mark.asyncio
async def test_phase7_live_mcp_tool_audit_and_memory_isolation() -> None:
    if not get_settings().database_url:
        pytest.skip("DATABASE_URL not configured")

    sub_a = str(uuid4())
    sub_b = str(uuid4())
    active = Principal(user_id=sub_a, email="p7a@test.local")

    app = create_app()
    app.dependency_overrides[get_current_principal] = lambda: active

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. End-to-end run invokes live Internal Finance MCP tool and records audit
            conv = await client.post("/api/v1/ai/conversations", json={"title": "Summary Check"})
            assert conv.status_code == 201
            cid = conv.json()["id"]

            run = await client.post(
                f"/api/v1/ai/conversations/{cid}/runs",
                json={"prompt": "Show me my financial summary this month"},
            )
            assert run.status_code == 201
            body = run.json()
            assert body["target_agent"] == "finance_analyst"
            assert body["tool_calls_count"] == 1
            assert body["verified_tool_results"][0]["tool_name"] == "finance.get_summary"

            ex = await client.get(f"/api/v1/ai/executions/{body['execution_id']}")
            assert ex.status_code == 200
            assert ex.json()["tool_calls_count"] == 1
            assert ex.json()["tool_invocations"][0]["tool_name"] == "finance.get_summary"

            # 2. Isolated AI Memory: reject secrets, create preference, list, delete, isolate
            bad_mem = await client.post(
                "/api/v1/ai/memory",
                json={"memory_type": "PREFERENCE", "content": "My UPI PIN is 998877"},
            )
            assert bad_mem.status_code == 400

            good_mem = await client.post(
                "/api/v1/ai/memory",
                json={"memory_type": "PREFERENCE", "content": "Show totals in INR"},
            )
            assert good_mem.status_code == 201
            mid = good_mem.json()["id"]

            # User B cannot read or delete User A's memory
            active = Principal(user_id=sub_b, email="p7b@test.local")
            assert (await client.get("/api/v1/ai/memory")).json()["items"] == []
            assert (await client.delete(f"/api/v1/ai/memory/{mid}")).status_code == 404

            # User A deletes own memory
            active = Principal(user_id=sub_a, email="p7a@test.local")
            assert (await client.delete(f"/api/v1/ai/memory/{mid}")).status_code == 200
    finally:
        app.dependency_overrides.clear()
        async with get_session_factory()() as session:
            for s in (sub_a, sub_b):
                await session.execute(
                    text("DELETE FROM finance.user_profiles WHERE auth_subject = :sub"),
                    {"sub": s},
                )
            await session.commit()
        await dispose_engine()

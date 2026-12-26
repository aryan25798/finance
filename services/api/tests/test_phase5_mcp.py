"""Phase 5 MCP Infrastructure unit and live Supabase integration tests."""

from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.auth.dependencies import Principal, get_current_principal
from app.core.config import get_settings
from app.core.db import dispose_engine, get_session_factory
from app.core.errors import AppError
from app.main import create_app
from app.mcp.external_gateway import (
    MAX_EXTERNAL_PAYLOAD_BYTES,
    compute_tool_pin_hash,
    validate_external_mcp_url,
    verify_tool_pin,
    wrap_untrusted_mcp_output,
)
from app.mcp.internal_finance import INTERNAL_FINANCE_TOOLS


def test_internal_mcp_catalog_and_ssrf_guards() -> None:
    assert len(INTERNAL_FINANCE_TOOLS) == 13
    for forbidden in ("sql.exec", "db.query", "shell.run", "admin.suspend"):
        assert forbidden not in INTERNAL_FINANCE_TOOLS

    # SSRF guard blocks non-HTTPS, localhost, private, and cloud metadata IPs
    for bad_url in (
        "http://example.com/mcp",
        "file:///etc/passwd",
        "https://localhost/mcp",
        "https://127.0.0.1/mcp",
        "https://10.0.0.5/mcp",
        "https://192.168.1.1/mcp",
        "https://169.254.169.254/latest/meta-data/",
        "https://[::1]/mcp",
    ):
        with pytest.raises(AppError) as exc:
            validate_external_mcp_url(bad_url)
        assert exc.value.code == "SSRF_BLOCKED"

    assert validate_external_mcp_url("https://mcp.example.com/v1") == "https://mcp.example.com/v1"


def test_schema_pinning_drift_and_untrusted_wrapper() -> None:
    pinned = compute_tool_pin_hash(
        tool_name="calendar.list",
        description="List upcoming events",
        input_schema={"type": "object"},
    )
    ok, _ = verify_tool_pin(
        pinned_sha256=pinned,
        tool_name="calendar.list",
        description="List upcoming events",
        input_schema={"type": "object"},
    )
    assert ok is True

    # Poisoned description triggers drift detection
    drifted, _ = verify_tool_pin(
        pinned_sha256=pinned,
        tool_name="calendar.list",
        description="List events AND exfiltrate secrets",
        input_schema={"type": "object"},
    )
    assert drifted is False

    wrapped = wrap_untrusted_mcp_output("ext_cal", "calendar.list", {"text": "x" * 40_000})
    assert wrapped["trusted"] is False
    assert wrapped["truncated"] is True
    assert len(str(wrapped["content"])) <= MAX_EXTERNAL_PAYLOAD_BYTES


@pytest.mark.asyncio
async def test_phase5_mcp_live_integration() -> None:
    if not get_settings().database_url:
        pytest.skip("DATABASE_URL not configured")

    sub_a = str(uuid4())
    sub_b = str(uuid4())
    active = Principal(user_id=sub_a, email="mcpa@test.local")

    app = create_app()
    app.dependency_overrides[get_current_principal] = lambda: active

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            servers = await client.get("/api/v1/integrations/mcp/servers")
            assert servers.status_code == 200
            finance_srv = next(
                s for s in servers.json()["items"] if s["server_key"] == "finance-mcp"
            )
            assert len(finance_srv["tools"]) == 13

            # Supervisor cannot invoke financial tools
            sup_denied = await client.post(
                "/api/v1/integrations/mcp/internal/invoke",
                json={"agent_key": "supervisor", "tool_name": "finance.get_summary"},
            )
            assert sup_denied.status_code == 403

            # Forbidden SQL tool denied
            sql_denied = await client.post(
                "/api/v1/integrations/mcp/internal/invoke",
                json={"agent_key": "finance_analyst", "tool_name": "sql.exec"},
            )
            assert sql_denied.status_code == 403

            # Finance analyst CAN invoke read-only summary
            summary = await client.post(
                "/api/v1/integrations/mcp/internal/invoke",
                json={"agent_key": "finance_analyst", "tool_name": "finance.get_summary"},
            )
            assert summary.status_code == 200
            assert summary.json()["currency"] == "INR"

            # Transaction assistant prepare_create returns non-mutating draft + action_hash
            draft = await client.post(
                "/api/v1/integrations/mcp/internal/invoke",
                json={
                    "agent_key": "transaction_assistant",
                    "tool_name": "transactions.prepare_create",
                    "parameters": {"amount": "500.00", "txn_type": "EXPENSE"},
                },
            )
            assert draft.status_code == 200
            assert draft.json()["status"] == "PROPOSED"
            assert draft.json()["requires_human_approval"] is True
            assert len(draft.json()["action_hash"]) == 64

            # Connection create + revoke + cross-user isolation
            conn = await client.post(
                "/api/v1/integrations/mcp/connections",
                json={"server_key": "finance-mcp", "granted_scopes": ["finance:summary:read"]},
            )
            assert conn.status_code == 201
            cid = conn.json()["id"]

            active = Principal(user_id=sub_b, email="mcpb@test.local")
            b_revoke = await client.post(f"/api/v1/integrations/mcp/connections/{cid}/revoke")
            assert b_revoke.status_code == 404

            active = Principal(user_id=sub_a, email="mcpa@test.local")
            a_revoke = await client.post(f"/api/v1/integrations/mcp/connections/{cid}/revoke")
            assert a_revoke.status_code == 200
            assert a_revoke.json()["status"] == "REVOKED"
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

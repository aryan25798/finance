"""Phase 4 AI Foundation unit and live Supabase integration tests."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.ai_gateway.envelope import AgentTaskEnvelope
from app.ai_gateway.orchestrator import route_intent
from app.ai_gateway.provider import CircuitBreaker
from app.ai_gateway.registry import AGENT_REGISTRY, validate_agent_scopes
from app.auth.dependencies import Principal, get_current_principal
from app.core.config import get_settings
from app.core.db import dispose_engine, get_session_factory
from app.main import create_app


def test_agent_registry_least_privilege_invariants() -> None:
    assert len(AGENT_REGISTRY) == 7
    assert AGENT_REGISTRY["supervisor"].allowed_tools == frozenset()
    for key, spec in AGENT_REGISTRY.items():
        for scope in spec.allowed_scopes:
            assert not scope.startswith("admin:"), f"Agent {key} cannot hold admin scope {scope}"
    # Finance analyst strictly read-only
    for tool in AGENT_REGISTRY["finance_analyst"].allowed_tools:
        assert "prepare_" not in tool and "delete" not in tool and "write" not in tool

    # Privilege escalation blocked
    with pytest.raises(PermissionError):
        validate_agent_scopes("finance_analyst", ["admin:users:manage"])
    with pytest.raises(PermissionError):
        validate_agent_scopes("budget_planner", ["finance:budgets:apply"])


def test_task_envelope_and_routing() -> None:
    target, ttype = route_intent("How is my monthly budget doing?")
    assert target == "budget_planner" and ttype == "ANALYZE_BUDGET"

    env = AgentTaskEnvelope(
        execution_id=uuid4(),
        task_id=uuid4(),
        source_agent="supervisor",
        target_agent=target,
        task_type=ttype,
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )
    assert env.is_expired() is True


def test_circuit_breaker_opens_on_failures() -> None:
    cb = CircuitBreaker(failure_threshold=2, reset_timeout_s=60.0)
    assert cb.is_open is False
    cb.record_failure()
    assert cb.is_open is False
    cb.record_failure()
    assert cb.is_open is True
    cb.record_success()
    assert cb.is_open is False


@pytest.mark.asyncio
async def test_phase4_ai_conversations_runs_and_isolation_live() -> None:
    if not get_settings().database_url:
        pytest.skip("DATABASE_URL not configured")

    sub_a = str(uuid4())
    sub_b = str(uuid4())
    active = Principal(user_id=sub_a, email="aia@test.local")

    app = create_app()
    app.dependency_overrides[get_current_principal] = lambda: active

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            agents_resp = await client.get("/api/v1/ai/agents")
            assert agents_resp.status_code == 200
            assert len(agents_resp.json()["items"]) == 7

            # Create conversation & execute two multi-agent runs
            c_resp = await client.post("/api/v1/ai/conversations", json={"title": "Budget Check"})
            assert c_resp.status_code == 201
            cid = c_resp.json()["id"]

            r1 = await client.post(
                f"/api/v1/ai/conversations/{cid}/runs",
                json={"prompt": "Check my monthly budget limit"},
            )
            assert r1.status_code == 201
            run1 = r1.json()
            assert run1["target_agent"] == "budget_planner"
            assert run1["status"] == "COMPLETED"
            assert run1["degraded"] is True  # Safe fallback without external LLM key

            r2 = await client.post(
                f"/api/v1/ai/conversations/{cid}/runs",
                json={"prompt": "List my upcoming subscription renewals"},
            )
            assert r2.status_code == 201
            assert r2.json()["target_agent"] == "subscription_manager"

            # Upward message pagination returns zero duplicates
            m1 = await client.get(f"/api/v1/ai/conversations/{cid}/messages?limit=2")
            assert m1.status_code == 200
            b1 = m1.json()
            assert len(b1["items"]) == 2
            assert b1["has_more"] is True
            m2 = await client.get(
                f"/api/v1/ai/conversations/{cid}/messages?limit=2&cursor={b1['next_cursor']}"
            )
            assert m2.status_code == 200
            b2 = m2.json()
            assert {x["id"] for x in b1["items"]}.isdisjoint({x["id"] for x in b2["items"]})

            # Unbounded limit rejected
            bad_limit = await client.get(f"/api/v1/ai/conversations/{cid}/messages?limit=500")
            assert bad_limit.status_code == 422

            # Execution checkpoint persisted
            ex = await client.get(f"/api/v1/ai/executions/{run1['execution_id']}")
            assert ex.status_code == 200
            assert ex.json()["checkpoint"]["state"] == "COMPLETED"

            # Permission escalation blocked with 403
            esc = await client.patch(
                "/api/v1/ai/permissions",
                json={
                    "agent_key": "finance_analyst",
                    "is_enabled": True,
                    "granted_scopes": ["admin:users:manage"],
                },
            )
            assert esc.status_code == 403

            # Cross-user isolation: User B cannot read User A's conversation or execution
            active = Principal(user_id=sub_b, email="aib@test.local")
            b_convs = await client.get("/api/v1/ai/conversations")
            assert b_convs.status_code == 200
            assert b_convs.json()["items"] == []

            b_msgs = await client.get(f"/api/v1/ai/conversations/{cid}/messages")
            assert b_msgs.status_code == 404

            b_exec = await client.get(f"/api/v1/ai/executions/{run1['execution_id']}")
            assert b_exec.status_code == 404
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

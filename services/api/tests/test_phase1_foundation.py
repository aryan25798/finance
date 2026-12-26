import hashlib
import json
import logging
from io import StringIO

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings
from app.core.logging import JsonRedactingFormatter, redact_value
from app.core.pagination import CursorCodec, clamp_limit, compute_query_hash
from app.core.redis import user_cache_key
from app.main import create_app
from app.security.audit import GENESIS_HASH, compute_audit_hash, verify_audit_chain


@pytest.mark.asyncio
async def test_health_live_and_meta() -> None:
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        live = await client.get("/health/live")
        assert live.status_code == 200
        assert live.json() == {"status": "ok"}
        assert "X-Request-ID" in live.headers
        assert live.headers["X-Content-Type-Options"] == "nosniff"
        assert live.headers["X-Frame-Options"] == "DENY"

        meta = await client.get("/api/v1/meta")
        assert meta.status_code == 200
        body = meta.json()
        assert body["default_currency"] == "INR"
        assert body["financial_year_start_month"] == 4


@pytest.mark.asyncio
async def test_health_ready_live_dependencies() -> None:
    settings = get_settings()
    if not (settings.upstash_redis_rest_url and settings.supabase_url):
        pytest.skip("Live Supabase/Upstash env not configured")

    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        ready = await client.get("/health/ready")
        assert ready.status_code == 200
        data = ready.json()
        assert data["checks"]["redis_upstash"] == "ok"
        assert data["checks"]["supabase_auth_jwks"] == "ok"
        assert data["status"] == "ready"


@pytest.mark.asyncio
async def test_auth_fails_closed_without_token() -> None:
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/v1/auth/me")
        assert resp.status_code == 401
        err = resp.json()["error"]
        assert err["code"] == "AUTHENTICATION_REQUIRED"
        assert err["request_id"] == resp.headers["X-Request-ID"]

        admin = await client.get("/api/v1/admin/overview")
        assert admin.status_code == 401


def test_secret_redaction_in_logs() -> None:
    raw = {
        "user_id": "u1",
        "password": "super-secret-password",
        "upi_pin": "123456",
        "authorization": "Bearer eyJhbGciOiJIUzI1NiJ9.abc.def",
        "msg": "Connected rediss://default:secretToken@host:6379/0",
    }
    redacted = redact_value(raw)
    assert redacted["password"] == "[REDACTED]"
    assert redacted["upi_pin"] == "[REDACTED]"
    assert redacted["authorization"] == "[REDACTED]"
    assert "secretToken" not in redacted["msg"]
    assert redacted["user_id"] == "u1"

    record = logging.LogRecord(
        name="test", level=logging.INFO, pathname=__file__, lineno=1,
        msg="Bearer eyJ12345.abc.def", args=(), exc_info=None,
    )
    formatted = json.loads(JsonRedactingFormatter().format(record))
    assert "eyJ12345" not in formatted["message"]
    assert "[REDACTED]" in formatted["message"]
    _ = StringIO()


def test_cursor_pagination_security() -> None:
    codec = CursorCodec("test-hmac-secret-at-least-32-bytes-long")
    qhash = compute_query_hash({"account_id": "acc_1", "txn_type": "EXPENSE"})
    token = codec.encode(
        user_id="user_a",
        query_hash=qhash,
        sort="txn_date:desc",
        key=["2026-12-26", "txn_99"],
    )
    decoded = codec.decode(
        token, expected_user_id="user_a", expected_query_hash=qhash, expected_sort="txn_date:desc"
    )
    assert decoded.key == ["2026-12-26", "txn_99"]

    # Tampered signature fails
    with pytest.raises(Exception, match="signature"):
        codec.decode(
            token[:-1] + ("A" if token[-1] != "A" else "B"),
            expected_user_id="user_a",
            expected_query_hash=qhash,
            expected_sort="txn_date:desc",
        )

    # Cross-user cursor reuse fails
    with pytest.raises(Exception, match="belong"):
        codec.decode(
            token,
            expected_user_id="user_b",
            expected_query_hash=qhash,
            expected_sort="txn_date:desc",
        )

    # Query mismatch fails
    with pytest.raises(Exception, match="filters"):
        codec.decode(
            token,
            expected_user_id="user_a",
            expected_query_hash=compute_query_hash({"account_id": "acc_2"}),
            expected_sort="txn_date:desc",
        )

    # Hard max limit clamping
    assert clamp_limit(None) == 30
    assert clamp_limit(500) == 100
    assert clamp_limit(25) == 25


def test_user_cache_key_isolation() -> None:
    assert user_cache_key("u1", "dash", "2026-12:INR") == "u:u1:dash:2026-12:INR"
    with pytest.raises(ValueError):
        user_cache_key("u1:evil", "dash", "k")


def test_audit_hash_chain_integrity() -> None:
    p1 = {"action": "USER_SUSPEND", "target": "u1"}
    h1 = compute_audit_hash(GENESIS_HASH, p1)
    p2 = {"action": "TXN_CORRECT", "target": "t1"}
    h2 = compute_audit_hash(h1, p2)

    assert verify_audit_chain([(GENESIS_HASH, h1, p1), (h1, h2, p2)]) is True
    assert verify_audit_chain([(GENESIS_HASH, h1, {"action": "TAMPERED"}), (h1, h2, p2)]) is False
    assert hashlib.sha256(b"x").hexdigest() != h1

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError


def compute_request_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


@dataclass(frozen=True)
class IdempotencyCheckResult:
    replayed: bool
    status_code: int | None = None
    response_body: dict[str, Any] | None = None


async def check_or_reserve_idempotency(
    session: AsyncSession,
    *,
    user_id: UUID,
    idempotency_key: str,
    request_hash: str,
    ttl_hours: int = 24,
) -> IdempotencyCheckResult:
    if not idempotency_key or len(idempotency_key) > 128:
        raise AppError(
            status_code=400,
            code="INVALID_IDEMPOTENCY_KEY",
            message="Idempotency-Key header is required (1-128 chars).",
        )

    expires_at = datetime.now(UTC) + timedelta(hours=ttl_hours)
    inserted = (
        await session.execute(
            text(
                """
                INSERT INTO security.idempotency_keys
                    (user_id, idempotency_key, request_hash, status, expires_at)
                VALUES
                    (:uid, :key, :rhash, 'IN_PROGRESS', :expires_at)
                ON CONFLICT (user_id, idempotency_key) DO NOTHING
                RETURNING idempotency_key
                """
            ),
            {
                "uid": str(user_id),
                "key": idempotency_key,
                "rhash": request_hash,
                "expires_at": expires_at,
            },
        )
    ).first()

    if inserted is not None:
        return IdempotencyCheckResult(replayed=False)

    existing = (
        await session.execute(
            text(
                """
                SELECT request_hash, status, status_code, response_body
                FROM security.idempotency_keys
                WHERE user_id = :uid AND idempotency_key = :key
                """
            ),
            {"uid": str(user_id), "key": idempotency_key},
        )
    ).mappings().first()

    if existing is None:
        return IdempotencyCheckResult(replayed=False)

    if existing["request_hash"] != request_hash:
        raise AppError(
            status_code=409,
            code="IDEMPOTENCY_KEY_CONFLICT",
            message="Idempotency-Key was already used with different request parameters.",
        )

    if existing["status"] == "COMPLETED" and existing["response_body"] is not None:
        return IdempotencyCheckResult(
            replayed=True,
            status_code=int(existing["status_code"] or 200),
            response_body=dict(existing["response_body"]),
        )

    raise AppError(
        status_code=409,
        code="REQUEST_IN_PROGRESS",
        message="A request with this Idempotency-Key is currently processing.",
    )


async def complete_idempotency(
    session: AsyncSession,
    *,
    user_id: UUID,
    idempotency_key: str,
    status_code: int,
    response_body: dict[str, Any],
) -> None:
    await session.execute(
        text(
            """
            UPDATE security.idempotency_keys
            SET status = 'COMPLETED',
                status_code = :status_code,
                response_body = CAST(:body AS jsonb)
            WHERE user_id = :uid AND idempotency_key = :key
            """
        ),
        {
            "uid": str(user_id),
            "key": idempotency_key,
            "status_code": status_code,
            "body": json.dumps(response_body, default=str),
        },
    )

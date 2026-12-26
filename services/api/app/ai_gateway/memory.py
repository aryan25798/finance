"""Isolated user-specific AI memory with secret blocking, TTL, and RLS isolation."""

import re
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError

MemoryType = Literal["CONVERSATION", "PREFERENCE", "DERIVED_INSIGHT"]

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)\b(upi[_\s-]*pin|bank[_\s-]*password|netbanking[_\s-]*password)\b"),
    re.compile(r"(?i)\b(otp|one[_\s-]*time[_\s-]*password)\s*[:=]?\s*\d{4,8}\b"),
    re.compile(r"(?i)\b(cvv|cvc)\s*[:=]?\s*\d{3,4}\b"),
    re.compile(r"(?i)\bpassword\s*[:=]\s*\S+"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9\-._~+/]+=*"),
    re.compile(r"sb_secret_[A-Za-z0-9_-]{12,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)


def assert_no_secrets_in_memory(content: str) -> None:
    """Blocks bank credentials, UPI PINs, OTPs, CVVs, and raw tokens from AI memory."""
    for pat in _SECRET_PATTERNS:
        if pat.search(content):
            raise AppError(
                status_code=400,
                code="SECRET_CONTENT_FORBIDDEN",
                message=(
                    "Sensitive credentials, OTPs, UPI PINs, or tokens "
                    "cannot be stored in AI memory."
                ),
            )


async def create_memory(
    session: AsyncSession,
    *,
    user_id: UUID,
    memory_type: MemoryType,
    content: str,
    source_ref: str | None = None,
    ttl_days: int | None = 90,
) -> dict[str, Any]:
    assert_no_secrets_in_memory(content)
    expires_at = datetime.now(UTC) + timedelta(days=ttl_days) if ttl_days else None
    row = (
        await session.execute(
            text(
                """
                INSERT INTO ai.ai_memories (user_id, memory_type, content, source_ref, expires_at)
                VALUES (:uid, :mtype, :content, :sref, :exp)
                RETURNING id, memory_type, content, source_ref, expires_at, created_at
                """
            ),
            {
                "uid": str(user_id),
                "mtype": memory_type,
                "content": content,
                "sref": source_ref,
                "exp": expires_at,
            },
        )
    ).mappings().one()
    return {
        "id": str(row["id"]),
        "memory_type": row["memory_type"],
        "content": row["content"],
        "source_ref": row["source_ref"],
        "expires_at": row["expires_at"].isoformat() if row["expires_at"] else None,
        "created_at": row["created_at"].isoformat(),
    }


async def list_memories(
    session: AsyncSession,
    *,
    user_id: UUID,
    memory_type: str | None = None,
    limit: int = 30,
) -> list[dict[str, Any]]:
    bounded = min(max(limit, 1), 100)
    where = "user_id = :uid AND (expires_at IS NULL OR expires_at > now())"
    params: dict[str, Any] = {"uid": str(user_id), "limit": bounded}
    if memory_type:
        where += " AND memory_type = :mtype"
        params["mtype"] = memory_type

    rows = (
        await session.execute(
            text(
                f"""
                SELECT id, memory_type, content, source_ref, expires_at, created_at
                FROM ai.ai_memories
                WHERE {where}
                ORDER BY created_at DESC, id DESC
                LIMIT :limit
                """
            ),
            params,
        )
    ).mappings().all()

    if rows:
        await session.execute(
            text(
                f"UPDATE ai.ai_memories SET last_accessed_at = now() WHERE {where}"
            ),
            {k: v for k, v in params.items() if k != "limit"},
        )

    return [
        {
            "id": str(r["id"]),
            "memory_type": r["memory_type"],
            "content": r["content"],
            "source_ref": r["source_ref"],
            "expires_at": r["expires_at"].isoformat() if r["expires_at"] else None,
            "created_at": r["created_at"].isoformat(),
        }
        for r in rows
    ]


async def delete_memory(
    session: AsyncSession, *, user_id: UUID, memory_id: UUID
) -> dict[str, Any]:
    row = (
        await session.execute(
            text(
                "DELETE FROM ai.ai_memories WHERE id = :mid AND user_id = :uid RETURNING id"
            ),
            {"mid": str(memory_id), "uid": str(user_id)},
        )
    ).first()
    if row is None:
        raise AppError(status_code=404, code="MEMORY_NOT_FOUND", message="AI memory not found.")
    return {"id": str(row[0]), "deleted": True}

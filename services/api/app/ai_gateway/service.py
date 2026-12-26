from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_gateway.orchestrator import MultiAgentOrchestrator
from app.ai_gateway.registry import validate_agent_scopes
from app.core.errors import AppError
from app.core.pagination import CursorCodec, clamp_limit, compute_query_hash


async def list_agents(session: AsyncSession) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            text(
                """
                SELECT d.agent_key, d.display_name, d.description, d.is_enabled,
                       v.version, v.allowed_tools, v.allowed_scopes, v.limits
                FROM ai.agent_definitions d
                LEFT JOIN ai.agent_definition_versions v ON v.id = d.active_version_id
                ORDER BY d.agent_key
                LIMIT 50
                """
            )
        )
    ).mappings().all()
    return [
        {
            "agent_key": r["agent_key"],
            "display_name": r["display_name"],
            "description": r["description"],
            "is_enabled": bool(r["is_enabled"]),
            "version": int(r["version"] or 1),
            "allowed_tools": list(r["allowed_tools"] or []),
            "allowed_scopes": list(r["allowed_scopes"] or []),
            "limits": dict(r["limits"] or {}),
        }
        for r in rows
    ]


async def create_conversation(
    session: AsyncSession, *, user_id: UUID, title: str
) -> dict[str, Any]:
    row = (
        await session.execute(
            text(
                """
                INSERT INTO ai.conversations (user_id, title)
                VALUES (:uid, :title)
                RETURNING id, title, status, last_message_at, message_count, created_at
                """
            ),
            {"uid": str(user_id), "title": title},
        )
    ).mappings().one()
    return {
        "id": str(row["id"]),
        "title": row["title"],
        "status": row["status"],
        "last_message_at": row["last_message_at"].isoformat(),
        "message_count": int(row["message_count"]),
    }


async def list_conversations(
    session: AsyncSession,
    *,
    user_id: UUID,
    cursor_codec: CursorCodec,
    limit: int | None = None,
    cursor: str | None = None,
) -> dict[str, Any]:
    page_limit = clamp_limit(limit, default=25, max_limit=50)
    qhash = compute_query_hash({"scope": "conversations"})
    sort = "last_message_at:desc"
    clauses = ["user_id = :uid"]
    params: dict[str, Any] = {"uid": str(user_id), "fetch_limit": page_limit + 1}

    if cursor:
        decoded = cursor_codec.decode(
            cursor, expected_user_id=str(user_id), expected_query_hash=qhash, expected_sort=sort
        )
        clauses.append(
            "(last_message_at, id) < (CAST(:c_ts AS timestamptz), CAST(:c_id AS uuid))"
        )
        params["c_ts"] = datetime.fromisoformat(str(decoded.key[0]))
        params["c_id"] = str(decoded.key[1])

    rows = (
        await session.execute(
            text(
                f"""
                SELECT id, title, status, last_message_at, message_count
                FROM ai.conversations
                WHERE {" AND ".join(clauses)}
                ORDER BY last_message_at DESC, id DESC
                LIMIT :fetch_limit
                """
            ),
            params,
        )
    ).mappings().all()

    has_more = len(rows) > page_limit
    page_rows = rows[:page_limit]
    next_cursor = None
    if has_more and page_rows:
        last = page_rows[-1]
        next_cursor = cursor_codec.encode(
            user_id=str(user_id),
            query_hash=qhash,
            sort=sort,
            key=[last["last_message_at"].isoformat(), str(last["id"])],
        )

    return {
        "items": [
            {
                "id": str(r["id"]),
                "title": r["title"],
                "status": r["status"],
                "last_message_at": r["last_message_at"].isoformat(),
                "message_count": int(r["message_count"]),
            }
            for r in page_rows
        ],
        "next_cursor": next_cursor,
        "has_more": has_more,
        "limit": page_limit,
    }


async def list_messages(
    session: AsyncSession,
    *,
    user_id: UUID,
    conversation_id: UUID,
    cursor_codec: CursorCodec,
    limit: int | None = None,
    cursor: str | None = None,
) -> dict[str, Any]:
    exists = (
        await session.execute(
            text("SELECT id FROM ai.conversations WHERE id = :cid AND user_id = :uid"),
            {"cid": str(conversation_id), "uid": str(user_id)},
        )
    ).first()
    if exists is None:
        raise AppError(
            status_code=404, code="CONVERSATION_NOT_FOUND", message="Conversation not found."
        )

    page_limit = clamp_limit(limit, default=30, max_limit=100)
    qhash = compute_query_hash({"conversation_id": str(conversation_id)})
    sort = "created_at:desc"
    clauses = ["user_id = :uid", "conversation_id = :cid"]
    params: dict[str, Any] = {
        "uid": str(user_id),
        "cid": str(conversation_id),
        "fetch_limit": page_limit + 1,
    }

    if cursor:
        decoded = cursor_codec.decode(
            cursor, expected_user_id=str(user_id), expected_query_hash=qhash, expected_sort=sort
        )
        clauses.append("(created_at, id) < (CAST(:c_ts AS timestamptz), CAST(:c_id AS uuid))")
        params["c_ts"] = datetime.fromisoformat(str(decoded.key[0]))
        params["c_id"] = str(decoded.key[1])

    rows = (
        await session.execute(
            text(
                f"""
                SELECT id, role, content, execution_id, token_count, created_at
                FROM ai.messages
                WHERE {" AND ".join(clauses)}
                ORDER BY created_at DESC, id DESC
                LIMIT :fetch_limit
                """
            ),
            params,
        )
    ).mappings().all()

    has_more = len(rows) > page_limit
    page_rows = rows[:page_limit]
    next_cursor = None
    if has_more and page_rows:
        last = page_rows[-1]
        next_cursor = cursor_codec.encode(
            user_id=str(user_id),
            query_hash=qhash,
            sort=sort,
            key=[last["created_at"].isoformat(), str(last["id"])],
        )

    return {
        "items": [
            {
                "id": str(r["id"]),
                "role": r["role"],
                "content": r["content"],
                "execution_id": str(r["execution_id"]) if r["execution_id"] else None,
                "token_count": int(r["token_count"]),
                "created_at": r["created_at"].isoformat(),
            }
            for r in page_rows
        ],
        "next_cursor": next_cursor,
        "has_more": has_more,
        "limit": page_limit,
    }


async def run_conversation(
    session: AsyncSession,
    *,
    user_id: UUID,
    conversation_id: UUID,
    prompt: str,
    cursor_codec: CursorCodec | None = None,
) -> dict[str, Any]:
    exists = (
        await session.execute(
            text("SELECT id FROM ai.conversations WHERE id = :cid AND user_id = :uid"),
            {"cid": str(conversation_id), "uid": str(user_id)},
        )
    ).first()
    if exists is None:
        raise AppError(
            status_code=404, code="CONVERSATION_NOT_FOUND", message="Conversation not found."
        )
    return await MultiAgentOrchestrator().execute_run(
        session,
        user_id=user_id,
        conversation_id=conversation_id,
        prompt=prompt,
        cursor_codec=cursor_codec,
    )


async def get_execution(
    session: AsyncSession, *, user_id: UUID, execution_id: UUID
) -> dict[str, Any]:
    row = (
        await session.execute(
            text(
                """
                SELECT id, conversation_id, status, current_node, checkpoint_json,
                       tool_calls_count, tokens_used, cost_usd, started_at, completed_at
                FROM ai.agent_executions
                WHERE id = :eid AND user_id = :uid
                """
            ),
            {"eid": str(execution_id), "uid": str(user_id)},
        )
    ).mappings().first()
    if row is None:
        raise AppError(status_code=404, code="EXECUTION_NOT_FOUND", message="Execution not found.")
    invocations = (
        await session.execute(
            text(
                """
                SELECT tool_name, agent_key, result_status, duration_ms, created_at
                FROM ai.tool_invocations
                WHERE execution_id = :eid AND user_id = :uid
                ORDER BY created_at ASC
                LIMIT 50
                """
            ),
            {"eid": str(execution_id), "uid": str(user_id)},
        )
    ).mappings().all()
    return {
        "id": str(row["id"]),
        "conversation_id": str(row["conversation_id"]),
        "status": row["status"],
        "current_node": row["current_node"],
        "checkpoint": dict(row["checkpoint_json"] or {}),
        "tool_calls_count": int(row["tool_calls_count"]),
        "tool_invocations": [
            {
                "tool_name": i["tool_name"],
                "agent_key": i["agent_key"],
                "result_status": i["result_status"],
                "duration_ms": int(i["duration_ms"]),
                "created_at": i["created_at"].isoformat(),
            }
            for i in invocations
        ],
        "tokens_used": int(row["tokens_used"]),
        "cost_usd": str(row["cost_usd"]),
        "started_at": row["started_at"].isoformat(),
        "completed_at": row["completed_at"].isoformat() if row["completed_at"] else None,
    }


async def cancel_execution(
    session: AsyncSession, *, user_id: UUID, execution_id: UUID
) -> dict[str, Any]:
    row = (
        await session.execute(
            text(
                """
                UPDATE ai.agent_executions
                SET status = 'CANCELLED', completed_at = COALESCE(completed_at, now())
                WHERE id = :eid AND user_id = :uid
                  AND status IN ('QUEUED','RUNNING','WAITING_APPROVAL')
                RETURNING id, status
                """
            ),
            {"eid": str(execution_id), "uid": str(user_id)},
        )
    ).mappings().first()
    if row is None:
        exists = (
            await session.execute(
                text("SELECT status FROM ai.agent_executions WHERE id = :eid AND user_id = :uid"),
                {"eid": str(execution_id), "uid": str(user_id)},
            )
        ).first()
        if exists is None:
            raise AppError(
                status_code=404, code="EXECUTION_NOT_FOUND", message="Execution not found."
            )
        raise AppError(
            status_code=409,
            code="EXECUTION_TERMINAL",
            message="Execution is already in a terminal state.",
        )
    return {"id": str(row["id"]), "status": row["status"]}


async def update_agent_permission(
    session: AsyncSession,
    *,
    user_id: UUID,
    agent_key: str,
    is_enabled: bool,
    granted_scopes: list[str],
) -> dict[str, Any]:
    try:
        validated = validate_agent_scopes(agent_key, granted_scopes)
    except ValueError as exc:
        raise AppError(status_code=400, code="UNKNOWN_AGENT", message=str(exc)) from exc
    except PermissionError as exc:
        raise AppError(status_code=403, code="SCOPE_ESCALATION_DENIED", message=str(exc)) from exc

    await session.execute(
        text(
            """
            INSERT INTO ai.ai_user_permissions (user_id, agent_key, is_enabled, granted_scopes)
            VALUES (:uid, :akey, :enabled, :scopes)
            ON CONFLICT (user_id, agent_key) DO UPDATE
                SET is_enabled = EXCLUDED.is_enabled,
                    granted_scopes = EXCLUDED.granted_scopes,
                    updated_at = now()
            """
        ),
        {
            "uid": str(user_id),
            "akey": agent_key,
            "enabled": is_enabled,
            "scopes": validated,
        },
    )
    return {"agent_key": agent_key, "is_enabled": is_enabled, "granted_scopes": validated}

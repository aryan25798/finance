from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import Principal, get_current_principal
from app.core.config import get_settings
from app.core.db import ensure_user_profile, get_db_session, set_rls_context
from app.core.errors import AppError
from app.core.pagination import CursorCodec
from app.mcp.internal_finance import invoke_internal_tool

router = APIRouter(prefix="/api/v1/integrations/mcp", tags=["mcp"])


class McpConnectionCreate(BaseModel):
    server_key: str = Field(min_length=2, max_length=80)
    granted_scopes: list[str] = Field(default_factory=list)


class InternalToolInvokeRequest(BaseModel):
    agent_key: str
    tool_name: str
    parameters: dict[str, Any] = Field(default_factory=dict)


async def _prepare_user_tx(
    session: AsyncSession, request: Request, principal: Principal
) -> UUID:
    req_id = getattr(request.state, "request_id", "unknown")
    await set_rls_context(
        session,
        user_id=principal.user_id,
        principal_type=principal.principal_type,
        request_id=req_id,
    )
    uid = await ensure_user_profile(session, principal)
    await set_rls_context(
        session,
        user_id=str(uid),
        principal_type=principal.principal_type,
        request_id=req_id,
    )
    return uid


@router.get("/servers")
async def list_mcp_servers(
    include_tools: bool = Query(default=True),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    servers = (
        await session.execute(
            text(
                """
                SELECT id, server_key, display_name, server_type, trust_status
                FROM integrations.mcp_servers
                WHERE trust_status = 'APPROVED'
                ORDER BY server_key
                LIMIT 50
                """
            )
        )
    ).mappings().all()

    items: list[dict[str, Any]] = []
    for s in servers:
        entry: dict[str, Any] = {
            "id": str(s["id"]),
            "server_key": s["server_key"],
            "display_name": s["display_name"],
            "server_type": s["server_type"],
            "trust_status": s["trust_status"],
        }
        if include_tools:
            tools = (
                await session.execute(
                    text(
                        """
                        SELECT tool_name, description, risk_level, approval_status, is_enabled
                        FROM integrations.mcp_server_tools
                        WHERE server_id = :sid AND approval_status = 'APPROVED'
                        ORDER BY tool_name
                        LIMIT 100
                        """
                    ),
                    {"sid": str(s["id"])},
                )
            ).mappings().all()
            entry["tools"] = [dict(t) for t in tools]
        items.append(entry)
    return {"items": items}


@router.get("/connections")
async def list_connections(
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    rows = (
        await session.execute(
            text(
                """
                SELECT c.id, s.server_key, c.status, c.granted_scopes, c.revoked_at, c.created_at
                FROM integrations.mcp_connections c
                JOIN integrations.mcp_servers s ON s.id = c.server_id
                WHERE c.user_id = :uid
                ORDER BY c.created_at DESC
                LIMIT 50
                """
            ),
            {"uid": str(uid)},
        )
    ).mappings().all()
    await session.commit()
    return {
        "items": [
            {
                "id": str(r["id"]),
                "server_key": r["server_key"],
                "status": r["status"],
                "granted_scopes": list(r["granted_scopes"] or []),
                "revoked_at": r["revoked_at"].isoformat() if r["revoked_at"] else None,
            }
            for r in rows
        ]
    }


@router.post("/connections", status_code=201)
async def create_connection(
    payload: McpConnectionCreate,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    srv = (
        await session.execute(
            text(
                "SELECT id FROM integrations.mcp_servers "
                "WHERE server_key = :k AND trust_status = 'APPROVED'"
            ),
            {"k": payload.server_key},
        )
    ).first()
    if srv is None:
        raise AppError(
            status_code=404,
            code="MCP_SERVER_NOT_APPROVED",
            message="MCP server is not registered or not approved.",
        )

    row = (
        await session.execute(
            text(
                """
                INSERT INTO integrations.mcp_connections
                    (user_id, server_id, status, granted_scopes)
                VALUES (:uid, :sid, 'CONNECTED', :scopes)
                RETURNING id, status, granted_scopes
                """
            ),
            {"uid": str(uid), "sid": str(srv[0]), "scopes": payload.granted_scopes},
        )
    ).mappings().one()
    await session.commit()
    return {
        "id": str(row["id"]),
        "server_key": payload.server_key,
        "status": row["status"],
        "granted_scopes": list(row["granted_scopes"] or []),
    }


@router.post("/connections/{connection_id}/revoke")
async def revoke_connection(
    connection_id: UUID,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    row = (
        await session.execute(
            text(
                """
                UPDATE integrations.mcp_connections
                SET status = 'REVOKED', revoked_at = now()
                WHERE id = :cid AND user_id = :uid
                RETURNING id, status, revoked_at
                """
            ),
            {"cid": str(connection_id), "uid": str(uid)},
        )
    ).mappings().first()
    if row is None:
        raise AppError(
            status_code=404, code="CONNECTION_NOT_FOUND", message="MCP connection not found."
        )
    await session.commit()
    return {
        "id": str(row["id"]),
        "status": row["status"],
        "revoked_at": row["revoked_at"].isoformat(),
    }


@router.post("/internal/invoke")
async def invoke_internal(
    payload: InternalToolInvokeRequest,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    res = await invoke_internal_tool(
        session,
        user_id=uid,
        agent_key=payload.agent_key,
        tool_name=payload.tool_name,
        parameters=payload.parameters,
        cursor_codec=CursorCodec(get_settings().cursor_hmac_secret),
    )
    await session.commit()
    return res

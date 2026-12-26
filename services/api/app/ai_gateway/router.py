from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_gateway import memory, service
from app.ai_gateway.schemas import AgentPermissionUpdate, ConversationCreate, RunCreate
from app.auth.dependencies import Principal, get_current_principal
from app.core.config import get_settings
from app.core.db import ensure_user_profile, get_db_session, set_rls_context
from app.core.pagination import CursorCodec

router = APIRouter(prefix="/api/v1/ai", tags=["ai"])


class MemoryCreateRequest(BaseModel):
    memory_type: memory.MemoryType
    content: str = Field(min_length=1, max_length=2000)
    source_ref: str | None = None
    ttl_days: int | None = Field(default=90, ge=1, le=3650)


def _get_cursor_codec() -> CursorCodec:
    return CursorCodec(get_settings().cursor_hmac_secret)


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


@router.get("/agents")
async def list_agents(
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    return {"items": await service.list_agents(session)}


@router.get("/conversations")
async def list_conversations(
    request: Request,
    limit: int | None = Query(default=25, ge=1, le=50),
    cursor: str | None = Query(default=None),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    res = await service.list_conversations(
        session, user_id=uid, cursor_codec=_get_cursor_codec(), limit=limit, cursor=cursor
    )
    await session.commit()
    return res


@router.post("/conversations", status_code=201)
async def create_conversation(
    payload: ConversationCreate,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    res = await service.create_conversation(session, user_id=uid, title=payload.title)
    await session.commit()
    return res


@router.get("/conversations/{conversation_id}/messages")
async def list_messages(
    conversation_id: UUID,
    request: Request,
    limit: int | None = Query(default=30, ge=1, le=100),
    cursor: str | None = Query(default=None),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    res = await service.list_messages(
        session,
        user_id=uid,
        conversation_id=conversation_id,
        cursor_codec=_get_cursor_codec(),
        limit=limit,
        cursor=cursor,
    )
    await session.commit()
    return res


@router.post("/conversations/{conversation_id}/runs", status_code=201)
async def run_conversation(
    conversation_id: UUID,
    payload: RunCreate,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    res = await service.run_conversation(
        session,
        user_id=uid,
        conversation_id=conversation_id,
        prompt=payload.prompt,
        cursor_codec=_get_cursor_codec(),
    )
    await session.commit()
    return res


@router.get("/executions/{execution_id}")
async def get_execution(
    execution_id: UUID,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    res = await service.get_execution(session, user_id=uid, execution_id=execution_id)
    await session.commit()
    return res


@router.post("/executions/{execution_id}/cancel")
async def cancel_execution(
    execution_id: UUID,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    res = await service.cancel_execution(session, user_id=uid, execution_id=execution_id)
    await session.commit()
    return res


@router.patch("/permissions")
async def update_permission(
    payload: AgentPermissionUpdate,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    res = await service.update_agent_permission(
        session,
        user_id=uid,
        agent_key=payload.agent_key,
        is_enabled=payload.is_enabled,
        granted_scopes=payload.granted_scopes,
    )
    await session.commit()
    return res


@router.post("/memory", status_code=201)
async def create_memory_endpoint(
    payload: MemoryCreateRequest,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    res = await memory.create_memory(
        session,
        user_id=uid,
        memory_type=payload.memory_type,
        content=payload.content,
        source_ref=payload.source_ref,
        ttl_days=payload.ttl_days,
    )
    await session.commit()
    return res


@router.get("/memory")
async def list_memories_endpoint(
    request: Request,
    memory_type: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    items = await memory.list_memories(
        session, user_id=uid, memory_type=memory_type, limit=limit
    )
    await session.commit()
    return {"items": items}


@router.delete("/memory/{memory_id}")
async def delete_memory_endpoint(
    memory_id: UUID,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    res = await memory.delete_memory(session, user_id=uid, memory_id=memory_id)
    await session.commit()
    return res

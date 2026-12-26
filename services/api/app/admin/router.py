from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.approvals.router import _append_audit
from app.auth.dependencies import Principal, require_super_admin
from app.core.db import get_db_session
from app.core.errors import AppError

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


class BreakGlassStartRequest(BaseModel):
    incident_id: str = Field(min_length=3, max_length=80)
    reason: str = Field(min_length=5, max_length=500)
    duration_minutes: int = Field(default=30, ge=5, le=60)
    scopes: list[str] = Field(default_factory=list)


class AgentToggleRequest(BaseModel):
    is_enabled: bool
    reason: str = Field(min_length=3, max_length=300)


class McpServerTrustRequest(BaseModel):
    trust_status: Literal["APPROVED", "SUSPENDED", "REJECTED"]
    reason: str = Field(min_length=3, max_length=300)


@router.get("/overview")
async def admin_overview(
    principal: Principal = Depends(require_super_admin),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    counts = (
        await session.execute(
            text(
                """
                SELECT
                    (SELECT count(*) FROM finance.user_profiles) AS total_users,
                    (SELECT count(*) FROM finance.transactions) AS total_transactions,
                    (SELECT count(*) FROM ai.agent_definitions WHERE is_enabled) AS enabled_agents,
                    (SELECT count(*) FROM security.approval_requests
                     WHERE status = 'PENDING_APPROVAL') AS pending_approvals,
                    (SELECT count(*) FROM system.orphan_findings
                     WHERE status IN ('DETECTED','QUARANTINED')) AS open_orphans
                """
            )
        )
    ).mappings().one()
    return {"admin_id": principal.user_id, "status": "ok", "metrics": dict(counts)}


@router.get("/users")
async def admin_list_users(
    limit: int = Query(default=30, ge=1, le=100),
    principal: Principal = Depends(require_super_admin),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    rows = (
        await session.execute(
            text(
                """
                SELECT id, email, default_currency, lifecycle_status, created_at
                FROM finance.user_profiles
                ORDER BY created_at DESC, id DESC
                LIMIT :limit
                """
            ),
            {"limit": limit},
        )
    ).mappings().all()
    return {
        "admin_id": principal.user_id,
        "items": [
            {
                "id": str(r["id"]),
                "email": r["email"],
                "default_currency": r["default_currency"].strip(),
                "lifecycle_status": r["lifecycle_status"],
                "created_at": r["created_at"].isoformat(),
            }
            for r in rows
        ],
    }


@router.post("/users/{user_id}/suspend")
async def admin_suspend_user(
    user_id: UUID,
    request: Request,
    reason: str = Header(alias="X-Admin-Reason", min_length=3),
    principal: Principal = Depends(require_super_admin),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    req_id = getattr(request.state, "request_id", "unknown")
    res = await session.execute(
        text(
            """
            UPDATE security.user_sessions_mirror
            SET is_revoked = true, revoked_at = now()
            WHERE user_id = :uid AND is_revoked = false
            """
        ),
        {"uid": str(user_id)},
    )
    await _append_audit(
        session,
        actor_id=UUID(principal.user_id),
        actor_type="SUPER_ADMIN",
        target_user_id=user_id,
        action="USER_SUSPEND",
        resource_type="user_profiles",
        resource_id=str(user_id),
        outcome="COMPLETED",
        reason=reason,
        request_id=req_id,
    )
    await session.commit()
    return {"user_id": str(user_id), "status": "SUSPENDED", "revoked_sessions": res.rowcount}


@router.get("/finance/accounts")
async def admin_inspect_accounts(
    request: Request,
    target_user_id: UUID = Query(...),
    reason: str = Header(alias="X-Admin-Reason", min_length=3),
    limit: int = Query(default=30, ge=1, le=100),
    principal: Principal = Depends(require_super_admin),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    req_id = getattr(request.state, "request_id", "unknown")
    await session.execute(
        text(
            """
            INSERT INTO security.admin_access_logs
                (admin_id, target_user_id, data_category, access_reason, request_id, operation)
            VALUES (:aid, :tuid, 'finance.accounts', :reason, :req, 'READ')
            """
        ),
        {
            "aid": principal.user_id,
            "tuid": str(target_user_id),
            "reason": reason,
            "req": req_id,
        },
    )
    rows = (
        await session.execute(
            text(
                """
                SELECT id, name, account_type, currency, is_archived
                FROM finance.accounts
                WHERE user_id = :uid
                ORDER BY created_at DESC
                LIMIT :limit
                """
            ),
            {"uid": str(target_user_id), "limit": limit},
        )
    ).mappings().all()
    await session.commit()
    return {"items": [dict(r) | {"id": str(r["id"])} for r in rows]}


@router.patch("/ai/agents/{agent_key}")
async def admin_toggle_agent(
    agent_key: str,
    payload: AgentToggleRequest,
    request: Request,
    principal: Principal = Depends(require_super_admin),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    row = (
        await session.execute(
            text(
                "UPDATE ai.agent_definitions SET is_enabled = :en "
                "WHERE agent_key = :k RETURNING agent_key, is_enabled"
            ),
            {"en": payload.is_enabled, "k": agent_key},
        )
    ).mappings().first()
    if row is None:
        raise AppError(status_code=404, code="AGENT_NOT_FOUND", message="Agent not found.")
    await _append_audit(
        session,
        actor_id=UUID(principal.user_id),
        actor_type="SUPER_ADMIN",
        target_user_id=None,
        action="AI_AGENT_TOGGLE",
        resource_type="agent_definitions",
        resource_id=agent_key,
        outcome="COMPLETED",
        reason=payload.reason,
        request_id=getattr(request.state, "request_id", "unknown"),
    )
    await session.commit()
    return {"agent_key": row["agent_key"], "is_enabled": bool(row["is_enabled"])}


@router.post("/mcp/servers/{server_id}/trust")
async def admin_update_mcp_trust(
    server_id: UUID,
    payload: McpServerTrustRequest,
    request: Request,
    principal: Principal = Depends(require_super_admin),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    row = (
        await session.execute(
            text(
                """
                UPDATE integrations.mcp_servers
                SET trust_status = :st, approved_by = :aid, approved_at = now()
                WHERE id = :sid
                RETURNING id, server_key, trust_status
                """
            ),
            {"st": payload.trust_status, "aid": principal.user_id, "sid": str(server_id)},
        )
    ).mappings().first()
    if row is None:
        raise AppError(status_code=404, code="MCP_SERVER_NOT_FOUND", message="Server not found.")
    await _append_audit(
        session,
        actor_id=UUID(principal.user_id),
        actor_type="SUPER_ADMIN",
        target_user_id=None,
        action=f"MCP_SERVER_{payload.trust_status}",
        resource_type="mcp_servers",
        resource_id=str(server_id),
        outcome="COMPLETED",
        reason=payload.reason,
        request_id=getattr(request.state, "request_id", "unknown"),
    )
    await session.commit()
    return {
        "id": str(row["id"]),
        "server_key": row["server_key"],
        "trust_status": row["trust_status"],
    }


@router.get("/audit-logs")
async def admin_audit_logs(
    limit: int = Query(default=50, ge=1, le=100),
    _principal: Principal = Depends(require_super_admin),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    rows = (
        await session.execute(
            text(
                """
                SELECT id, actor_type, target_user_id, action, resource_type,
                       outcome, reason, created_at
                FROM security.audit_events
                ORDER BY created_at DESC, id DESC
                LIMIT :limit
                """
            ),
            {"limit": limit},
        )
    ).mappings().all()
    return {
        "items": [
            {
                "id": str(r["id"]),
                "actor_type": r["actor_type"],
                "target_user_id": str(r["target_user_id"]) if r["target_user_id"] else None,
                "action": r["action"],
                "resource_type": r["resource_type"],
                "outcome": r["outcome"],
                "reason": r["reason"],
                "created_at": r["created_at"].isoformat(),
            }
            for r in rows
        ]
    }


@router.get("/access-logs")
async def admin_access_logs(
    limit: int = Query(default=50, ge=1, le=100),
    _principal: Principal = Depends(require_super_admin),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    rows = (
        await session.execute(
            text(
                """
                SELECT id, admin_id, target_user_id, data_category,
                       access_reason, operation, created_at
                FROM security.admin_access_logs
                ORDER BY created_at DESC, id DESC
                LIMIT :limit
                """
            ),
            {"limit": limit},
        )
    ).mappings().all()
    return {
        "items": [
            {
                "id": str(r["id"]),
                "admin_id": str(r["admin_id"]),
                "target_user_id": str(r["target_user_id"]) if r["target_user_id"] else None,
                "data_category": r["data_category"],
                "access_reason": r["access_reason"],
                "operation": r["operation"],
                "created_at": r["created_at"].isoformat(),
            }
            for r in rows
        ]
    }


@router.post("/break-glass/start", status_code=201)
async def start_break_glass(
    payload: BreakGlassStartRequest,
    request: Request,
    principal: Principal = Depends(require_super_admin),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    expires_at = datetime.now(UTC) + timedelta(minutes=payload.duration_minutes)
    row = (
        await session.execute(
            text(
                """
                INSERT INTO security.break_glass_sessions
                    (admin_id, incident_id, reason, granted_scopes, expires_at, review_status)
                VALUES (:aid, :inc, :reason, :scopes, :exp, 'REQUIRED')
                RETURNING id, started_at, expires_at, review_status
                """
            ),
            {
                "aid": principal.user_id,
                "inc": payload.incident_id,
                "reason": payload.reason,
                "scopes": payload.scopes,
                "exp": expires_at,
            },
        )
    ).mappings().one()
    await session.execute(
        text(
            """
            INSERT INTO security.security_events (user_id, event_type, severity, details)
            VALUES (:aid, 'BREAK_GLASS_STARTED', 'CRITICAL',
                    jsonb_build_object('incident_id', CAST(:inc AS text)))
            """
        ),
        {"aid": principal.user_id, "inc": payload.incident_id},
    )
    await _append_audit(
        session,
        actor_id=UUID(principal.user_id),
        actor_type="SUPER_ADMIN",
        target_user_id=None,
        action="BREAK_GLASS_START",
        resource_type="break_glass_sessions",
        resource_id=str(row["id"]),
        outcome="ACTIVE",
        reason=payload.reason,
        request_id=getattr(request.state, "request_id", "unknown"),
    )
    await session.commit()
    return {
        "id": str(row["id"]),
        "incident_id": payload.incident_id,
        "started_at": row["started_at"].isoformat(),
        "expires_at": row["expires_at"].isoformat(),
        "review_status": row["review_status"],
    }


@router.post("/break-glass/{session_id}/end")
async def end_break_glass(
    session_id: UUID,
    _principal: Principal = Depends(require_super_admin),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    row = (
        await session.execute(
            text(
                """
                UPDATE security.break_glass_sessions
                SET ended_at = COALESCE(ended_at, now())
                WHERE id = :sid
                RETURNING id, ended_at, expires_at
                """
            ),
            {"sid": str(session_id)},
        )
    ).mappings().first()
    if row is None:
        raise AppError(status_code=404, code="BREAK_GLASS_NOT_FOUND", message="Session not found.")
    await session.commit()
    return {
        "id": str(row["id"]),
        "ended_at": row["ended_at"].isoformat(),
        "expired": row["ended_at"] >= row["expires_at"],
    }

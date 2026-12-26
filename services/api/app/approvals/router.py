import json
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import Principal, get_current_principal
from app.core.db import ensure_user_profile, get_db_session, set_rls_context
from app.core.errors import AppError
from app.mcp.internal_finance import compute_action_hash
from app.security.audit import GENESIS_HASH, compute_audit_hash

router = APIRouter(prefix="/api/v1/approvals", tags=["approvals"])


class ApprovalCreateRequest(BaseModel):
    action_name: str = Field(min_length=2, max_length=100)
    target_resource_type: str = Field(min_length=2, max_length=60)
    target_resource_id: str | None = None
    target_version: int | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)
    risk_level: Literal["READ_ONLY", "LOW_IMPACT_DRAFT", "MEDIUM_MUTATION", "HIGH_MUTATION"] = (
        "HIGH_MUTATION"
    )
    ttl_minutes: int = Field(default=30, ge=1, le=1440)


class ApprovalDecisionRequest(BaseModel):
    decision: Literal["APPROVE", "REJECT"]
    expected_action_hash: str = Field(min_length=64, max_length=64)
    actor_type: Literal["USER", "AGENT"] = "USER"
    reason: str | None = Field(default=None, max_length=500)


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


async def _append_audit(
    session: AsyncSession,
    *,
    actor_id: UUID,
    actor_type: str,
    target_user_id: UUID | None,
    action: str,
    resource_type: str,
    resource_id: str | None,
    outcome: str,
    reason: str | None = None,
    request_id: str = "unknown",
) -> None:
    last = (
        await session.execute(
            text(
                "SELECT row_hash FROM security.audit_events "
                "ORDER BY created_at DESC, id DESC LIMIT 1"
            )
        )
    ).first()
    prev_hash = str(last[0]) if last else GENESIS_HASH
    payload = {
        "actor_id": str(actor_id),
        "actor_type": actor_type,
        "target_user_id": str(target_user_id) if target_user_id else None,
        "action": action,
        "resource_type": resource_type,
        "resource_id": resource_id,
        "outcome": outcome,
    }
    row_hash = compute_audit_hash(prev_hash, payload)
    await session.execute(
        text(
            """
            INSERT INTO security.audit_events
                (actor_id, actor_type, target_user_id, action, resource_type,
                 resource_id, reason, request_id, outcome, prev_hash, row_hash)
            VALUES
                (:aid, :atype, :tuid, :action, :rtype, :rid, :reason, :req,
                 :outcome, :prev, :rhash)
            """
        ),
        {
            "aid": str(actor_id),
            "atype": actor_type,
            "tuid": str(target_user_id) if target_user_id else None,
            "action": action,
            "rtype": resource_type,
            "rid": resource_id,
            "reason": reason,
            "req": request_id,
            "outcome": outcome,
            "prev": prev_hash,
            "rhash": row_hash,
        },
    )


@router.post("", status_code=201)
async def create_approval(
    payload: ApprovalCreateRequest,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    action_hash = compute_action_hash(
        user_id=uid, action_name=payload.action_name, parameters=payload.parameters
    )
    expires_at = datetime.now(UTC) + timedelta(minutes=payload.ttl_minutes)
    idem_key = f"appr-{uuid4().hex}"
    row = (
        await session.execute(
            text(
                """
                INSERT INTO security.approval_requests
                    (user_id, action_name, target_resource_type, target_resource_id,
                     target_version, parameters_json, action_hash, risk_level,
                     status, expires_at, idempotency_key)
                VALUES
                    (:uid, :aname, :rtype, :rid, :tver, CAST(:params AS jsonb),
                     :ahash, :risk, 'PENDING_APPROVAL', :exp, :ikey)
                RETURNING id, status, action_hash, expires_at, risk_level
                """
            ),
            {
                "uid": str(uid),
                "aname": payload.action_name,
                "rtype": payload.target_resource_type,
                "rid": payload.target_resource_id,
                "tver": payload.target_version,
                "params": json.dumps(payload.parameters, default=str),
                "ahash": action_hash,
                "risk": payload.risk_level,
                "exp": expires_at,
                "ikey": idem_key,
            },
        )
    ).mappings().one()
    await session.commit()
    return {
        "id": str(row["id"]),
        "status": row["status"],
        "action_hash": row["action_hash"],
        "risk_level": row["risk_level"],
        "expires_at": row["expires_at"].isoformat(),
    }


@router.get("")
async def list_approvals(
    request: Request,
    status: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    params: dict[str, Any] = {"uid": str(uid), "limit": limit}
    where = "user_id = :uid"
    if status:
        where += " AND status = :status"
        params["status"] = status
    rows = (
        await session.execute(
            text(
                f"""
                SELECT id, action_name, target_resource_type, action_hash,
                       risk_level, status, expires_at, created_at
                FROM security.approval_requests
                WHERE {where}
                ORDER BY created_at DESC, id DESC
                LIMIT :limit
                """
            ),
            params,
        )
    ).mappings().all()
    await session.commit()
    return {
        "items": [
            {
                "id": str(r["id"]),
                "action_name": r["action_name"],
                "target_resource_type": r["target_resource_type"],
                "action_hash": r["action_hash"],
                "risk_level": r["risk_level"],
                "status": r["status"],
                "expires_at": r["expires_at"].isoformat(),
            }
            for r in rows
        ]
    }


@router.post("/{approval_id}/decision")
async def decide_approval(
    approval_id: UUID,
    payload: ApprovalDecisionRequest,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    if payload.actor_type == "AGENT":
        raise AppError(
            status_code=403,
            code="SELF_APPROVAL_FORBIDDEN",
            message="AI agents cannot approve or reject their own actions.",
        )

    uid = await _prepare_user_tx(session, request, principal)
    req_id = getattr(request.state, "request_id", "unknown")

    row = (
        await session.execute(
            text(
                """
                SELECT id, user_id, action_name, action_hash, status, expires_at
                FROM security.approval_requests
                WHERE id = :aid AND user_id = :uid
                FOR UPDATE
                """
            ),
            {"aid": str(approval_id), "uid": str(uid)},
        )
    ).mappings().first()
    if row is None:
        raise AppError(status_code=404, code="APPROVAL_NOT_FOUND", message="Approval not found.")
    if row["status"] != "PENDING_APPROVAL":
        raise AppError(
            status_code=409,
            code="APPROVAL_NOT_PENDING",
            message=f"Approval is already in state {row['status']}.",
        )

    now = datetime.now(UTC)
    if now >= row["expires_at"]:
        await session.execute(
            text(
                "UPDATE security.approval_requests SET status = 'EXPIRED' WHERE id = :aid"
            ),
            {"aid": str(approval_id)},
        )
        await session.commit()
        raise AppError(
            status_code=409, code="APPROVAL_EXPIRED", message="Approval request has expired."
        )

    if payload.expected_action_hash != row["action_hash"]:
        await session.execute(
            text(
                "UPDATE security.approval_requests SET status = 'INVALIDATED' WHERE id = :aid"
            ),
            {"aid": str(approval_id)},
        )
        await session.commit()
        raise AppError(
            status_code=409,
            code="APPROVAL_HASH_MISMATCH",
            message="Action parameters changed; prior approval invalidated.",
        )

    new_status = "COMPLETED" if payload.decision == "APPROVE" else "REJECTED"
    await session.execute(
        text("UPDATE security.approval_requests SET status = :st WHERE id = :aid"),
        {"st": new_status, "aid": str(approval_id)},
    )
    await session.execute(
        text(
            """
            INSERT INTO security.approval_events
                (user_id, approval_id, from_status, to_status, actor_id, actor_type, reason)
            VALUES (:uid, :aid, 'PENDING_APPROVAL', :to_st, :uid, 'USER', :reason)
            """
        ),
        {
            "uid": str(uid),
            "aid": str(approval_id),
            "to_st": new_status,
            "reason": payload.reason,
        },
    )
    await _append_audit(
        session,
        actor_id=uid,
        actor_type="USER",
        target_user_id=uid,
        action=f"APPROVAL_{payload.decision}",
        resource_type="approval_requests",
        resource_id=str(approval_id),
        outcome=new_status,
        reason=payload.reason,
        request_id=req_id,
    )
    await session.commit()
    return {"id": str(approval_id), "status": new_status, "action_hash": row["action_hash"]}

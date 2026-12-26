from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import Principal, get_current_principal, require_super_admin
from app.core.db import ensure_user_profile, get_db_session, set_rls_context
from app.core.errors import AppError

router = APIRouter(prefix="/api/v1", tags=["lifecycle"])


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


@router.post("/account/deletion-request", status_code=201)
async def request_account_deletion(
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Initiates controlled ACTIVE -> DELETION_REQUESTED lifecycle without blind row deletion."""
    uid = await _prepare_user_tx(session, request, principal)
    purge_at = datetime.now(UTC) + timedelta(days=30)

    await session.execute(
        text(
            "UPDATE finance.user_profiles SET lifecycle_status = 'DELETION_REQUESTED', "
            "version = version + 1, updated_at = now() WHERE id = :uid"
        ),
        {"uid": str(uid)},
    )
    rev_sessions = await session.execute(
        text(
            "UPDATE security.user_sessions_mirror SET is_revoked = true, revoked_at = now() "
            "WHERE user_id = :uid AND is_revoked = false"
        ),
        {"uid": str(uid)},
    )
    rev_mcp = await session.execute(
        text(
            "UPDATE integrations.mcp_connections SET status = 'REVOKED', revoked_at = now() "
            "WHERE user_id = :uid AND status = 'CONNECTED'"
        ),
        {"uid": str(uid)},
    )
    inv_appr = await session.execute(
        text(
            "UPDATE security.approval_requests SET status = 'INVALIDATED' "
            "WHERE user_id = :uid AND status = 'PENDING_APPROVAL'"
        ),
        {"uid": str(uid)},
    )

    row = (
        await session.execute(
            text(
                """
                INSERT INTO system.data_lifecycle_requests
                    (user_id, state, scheduled_purge_at, retention_summary)
                VALUES (
                    :uid,
                    'DELETION_REQUESTED',
                    :purge_at,
                    '{"financial_records":"statutory_retention_check_required","ai_memory":"eligible_for_purge"}'::jsonb
                )
                RETURNING id, state, scheduled_purge_at
                """
            ),
            {"uid": str(uid), "purge_at": purge_at},
        )
    ).mappings().one()
    await session.commit()
    return {
        "request_id": str(row["id"]),
        "state": row["state"],
        "scheduled_purge_at": row["scheduled_purge_at"].isoformat(),
        "revoked_sessions": rev_sessions.rowcount,
        "revoked_mcp_connections": rev_mcp.rowcount,
        "invalidated_approvals": inv_appr.rowcount,
    }


@router.get("/admin/integrity/overview")
async def integrity_overview(
    _principal: Principal = Depends(require_super_admin),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    row = (
        await session.execute(
            text(
                """
                SELECT
                    (SELECT count(*) FROM finance.user_profiles) AS total_users,
                    (SELECT count(*) FROM finance.transactions) AS total_transactions,
                    (SELECT count(*) FROM system.data_lifecycle_requests
                     WHERE state <> 'DELETED') AS pending_deletions,
                    (SELECT count(*) FROM system.orphan_findings
                     WHERE status = 'DETECTED') AS detected_orphans,
                    (SELECT count(*) FROM system.orphan_findings
                     WHERE status = 'QUARANTINED') AS quarantined_orphans,
                    (SELECT count(*) FROM ai.agent_executions
                     WHERE status IN ('QUEUED','RUNNING')) AS incomplete_ai_executions
                """
            )
        )
    ).mappings().one()
    return dict(row)


@router.post("/admin/integrity/scan")
async def run_orphan_scan(
    _principal: Principal = Depends(require_super_admin),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Idempotent orphan scanner (never deletes valid financial records)."""
    run = (
        await session.execute(
            text(
                "INSERT INTO system.orphan_scan_runs (scanner_type, status) "
                "VALUES ('db_reference_audit', 'RUNNING') RETURNING id"
            )
        )
    ).mappings().one()
    run_id = run["id"]

    # Detect orphaned transactions missing account balance rows
    orphans = (
        await session.execute(
            text(
                """
                SELECT t.id
                FROM finance.transactions t
                LEFT JOIN finance.account_balances b
                  ON b.account_id = t.account_id AND b.user_id = t.user_id
                WHERE b.account_id IS NULL
                LIMIT 100
                """
            )
        )
    ).mappings().all()

    for o in orphans:
        await session.execute(
            text(
                """
                INSERT INTO system.orphan_findings
                    (scan_run_id, resource_type, resource_ref, reason)
                VALUES (:rid, 'transaction', :ref, 'Missing account_balances record')
                ON CONFLICT (resource_type, resource_ref) DO NOTHING
                """
            ),
            {"rid": str(run_id), "ref": str(o["id"])},
        )

    await session.execute(
        text(
            """
            UPDATE system.orphan_scan_runs
            SET status = 'COMPLETED', scanned_count = 1, findings_count = :fc, completed_at = now()
            WHERE id = :rid
            """
        ),
        {"rid": str(run_id), "fc": len(orphans)},
    )
    await session.commit()
    return {"scan_run_id": str(run_id), "status": "COMPLETED", "findings_count": len(orphans)}


@router.post("/admin/integrity/orphans/{finding_id}/quarantine")
async def quarantine_orphan(
    finding_id: UUID,
    _principal: Principal = Depends(require_super_admin),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    row = (
        await session.execute(
            text(
                """
                UPDATE system.orphan_findings
                SET status = 'QUARANTINED', quarantined_at = COALESCE(quarantined_at, now())
                WHERE id = :fid
                RETURNING id, status, quarantined_at
                """
            ),
            {"fid": str(finding_id)},
        )
    ).mappings().first()
    if row is None:
        raise AppError(
            status_code=404, code="FINDING_NOT_FOUND", message="Orphan finding not found."
        )
    await session.commit()
    return {
        "id": str(row["id"]),
        "status": row["status"],
        "quarantined_at": row["quarantined_at"].isoformat(),
    }


@router.get("/admin/integrity/orphans")
async def list_orphans(
    limit: int = Query(default=50, ge=1, le=100),
    _principal: Principal = Depends(require_super_admin),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    rows = (
        await session.execute(
            text(
                "SELECT id, resource_type, resource_ref, reason, status, quarantined_at "
                "FROM system.orphan_findings ORDER BY id DESC LIMIT :limit"
            ),
            {"limit": limit},
        )
    ).mappings().all()
    return {
        "items": [
            {
                "id": str(r["id"]),
                "resource_type": r["resource_type"],
                "resource_ref": r["resource_ref"],
                "reason": r["reason"],
                "status": r["status"],
                "quarantined_at": r["quarantined_at"].isoformat() if r["quarantined_at"] else None,
            }
            for r in rows
        ]
    }

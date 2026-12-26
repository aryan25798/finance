from datetime import date
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import Principal, get_current_principal
from app.core.config import get_settings
from app.core.db import ensure_user_profile, get_db_session, set_rls_context
from app.core.pagination import CursorCodec
from app.core.redis import UpstashRestRedisClient
from app.finance import service
from app.finance.calculations import simulate_savings_goal
from app.finance.schemas import (
    AccountCreate,
    AccountReconcile,
    AccountUpdate,
    BudgetCreate,
    CategoryCreate,
    GoalContributionCreate,
    GoalCreate,
    GoalSimulateRequest,
    LoanCreate,
    SubscriptionCreate,
    TransactionCreate,
    TransactionReverseRequest,
    TransactionUpdate,
)
from app.security.idempotency import (
    check_or_reserve_idempotency,
    complete_idempotency,
    compute_request_hash,
)

router = APIRouter(prefix="/api/v1", tags=["finance"])


def _get_redis() -> UpstashRestRedisClient:
    cfg = get_settings()
    return UpstashRestRedisClient(cfg.upstash_redis_rest_url, cfg.upstash_redis_rest_token)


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
    profile_id = await ensure_user_profile(session, principal)
    await set_rls_context(
        session,
        user_id=str(profile_id),
        principal_type=principal.principal_type,
        request_id=req_id,
    )
    return profile_id


# ── Dashboard & Reports ───────────────────────────────────────────────────────


@router.get("/dashboard/summary")
async def dashboard_summary(
    request: Request,
    currency: str = Query(default="INR", pattern=r"^[A-Z]{3}$"),
    from_date: date | None = Query(default=None, alias="from"),
    to_date: date | None = Query(default=None, alias="to"),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    res = await service.get_dashboard_summary(
        session,
        user_id=uid,
        currency=currency,
        from_date=from_date,
        to_date=to_date,
        redis=_get_redis(),
    )
    await session.commit()
    return res


@router.get("/dashboard/spending-by-category")
async def spending_by_category(
    request: Request,
    currency: str = Query(default="INR", pattern=r"^[A-Z]{3}$"),
    from_date: date | None = Query(default=None, alias="from"),
    to_date: date | None = Query(default=None, alias="to"),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    items = await service.get_spending_by_category(
        session, user_id=uid, currency=currency, from_date=from_date, to_date=to_date
    )
    await session.commit()
    return {"items": items}


@router.get("/reports/financial-year")
async def financial_year_report(
    request: Request,
    fy: str | None = Query(default=None),
    currency: str = Query(default="INR", pattern=r"^[A-Z]{3}$"),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    res = await service.get_financial_year_summary(
        session, user_id=uid, fy_label=fy, currency=currency
    )
    await session.commit()
    return res


# ── Accounts ──────────────────────────────────────────────────────────────────


@router.get("/accounts")
async def list_accounts(
    request: Request,
    include_archived: bool = Query(default=False),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    items = await service.list_accounts(session, user_id=uid, include_archived=include_archived)
    await session.commit()
    return {"items": items}


@router.post("/accounts", status_code=201)
async def create_account(
    payload: AccountCreate,
    request: Request,
    idempotency_key: str = Header(alias="Idempotency-Key"),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    rhash = compute_request_hash(payload.model_dump(mode="json"))
    idem = await check_or_reserve_idempotency(
        session, user_id=uid, idempotency_key=idempotency_key, request_hash=rhash
    )
    if idem.replayed and idem.response_body is not None:
        await session.commit()
        return idem.response_body

    res = await service.create_account(session, user_id=uid, data=payload)
    await complete_idempotency(
        session,
        user_id=uid,
        idempotency_key=idempotency_key,
        status_code=201,
        response_body=res,
    )
    await session.commit()
    return res


@router.patch("/accounts/{account_id}")
async def update_account(
    account_id: UUID,
    payload: AccountUpdate,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    res = await service.update_account(session, user_id=uid, account_id=account_id, data=payload)
    await session.commit()
    return res


@router.post("/accounts/{account_id}/archive")
async def archive_account(
    account_id: UUID,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    res = await service.archive_account(session, user_id=uid, account_id=account_id)
    await session.commit()
    return res


@router.post("/accounts/{account_id}/reconcile")
async def reconcile_account(
    account_id: UUID,
    payload: AccountReconcile,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    res = await service.reconcile_account(
        session, user_id=uid, account_id=account_id, data=payload
    )
    await session.commit()
    return res


# ── Categories ────────────────────────────────────────────────────────────────


@router.get("/categories")
async def list_categories(
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    items = await service.list_categories(session, user_id=uid)
    await session.commit()
    return {"items": items}


@router.post("/categories", status_code=201)
async def create_category(
    payload: CategoryCreate,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    res = await service.create_category(session, user_id=uid, data=payload)
    await session.commit()
    return res


# ── Transactions ──────────────────────────────────────────────────────────────


@router.get("/transactions")
async def list_transactions(
    request: Request,
    limit: int | None = Query(default=30, ge=1, le=100),
    cursor: str | None = Query(default=None),
    account_id: UUID | None = Query(default=None),
    category_id: UUID | None = Query(default=None),
    txn_type: str | None = Query(default=None),
    from_date: date | None = Query(default=None, alias="from"),
    to_date: date | None = Query(default=None, alias="to"),
    q: str | None = Query(default=None, max_length=120),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    res = await service.list_transactions(
        session,
        user_id=uid,
        cursor_codec=_get_cursor_codec(),
        limit=limit,
        cursor=cursor,
        account_id=account_id,
        category_id=category_id,
        txn_type=txn_type,
        from_date=from_date,
        to_date=to_date,
        q=q,
    )
    await session.commit()
    return res


@router.post("/transactions", status_code=201)
async def create_transaction(
    payload: TransactionCreate,
    request: Request,
    idempotency_key: str = Header(alias="Idempotency-Key"),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    rhash = compute_request_hash(payload.model_dump(mode="json"))
    idem = await check_or_reserve_idempotency(
        session, user_id=uid, idempotency_key=idempotency_key, request_hash=rhash
    )
    if idem.replayed and idem.response_body is not None:
        await session.commit()
        return idem.response_body

    res = await service.create_transaction(
        session, user_id=uid, data=payload, redis=_get_redis()
    )
    await complete_idempotency(
        session,
        user_id=uid,
        idempotency_key=idempotency_key,
        status_code=201,
        response_body=res,
    )
    await session.commit()
    return res


@router.get("/transactions/{transaction_id}")
async def get_transaction(
    transaction_id: UUID,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    res = await service.get_transaction_details(
        session, user_id=uid, transaction_id=transaction_id
    )
    await session.commit()
    return res


@router.patch("/transactions/{transaction_id}")
async def update_transaction(
    transaction_id: UUID,
    payload: TransactionUpdate,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    res = await service.update_transaction(
        session, user_id=uid, transaction_id=transaction_id, data=payload
    )
    await session.commit()
    return res


@router.post("/transactions/{transaction_id}/reverse")
async def reverse_transaction(
    transaction_id: UUID,
    payload: TransactionReverseRequest,
    request: Request,
    idempotency_key: str = Header(alias="Idempotency-Key"),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    rhash = compute_request_hash({"txn_id": str(transaction_id), "reason": payload.reason})
    idem = await check_or_reserve_idempotency(
        session, user_id=uid, idempotency_key=idempotency_key, request_hash=rhash
    )
    if idem.replayed and idem.response_body is not None:
        await session.commit()
        return idem.response_body

    res = await service.reverse_transaction(
        session,
        user_id=uid,
        transaction_id=transaction_id,
        reason=payload.reason,
        redis=_get_redis(),
    )
    await complete_idempotency(
        session,
        user_id=uid,
        idempotency_key=idempotency_key,
        status_code=200,
        response_body=res,
    )
    await session.commit()
    return res


# ── Budgets, Subscriptions, Goals, Loans ──────────────────────────────────────


@router.get("/budgets")
async def list_budgets(
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    items = await service.list_budgets(session, user_id=uid)
    await session.commit()
    return {"items": items}


@router.post("/budgets", status_code=201)
async def create_budget(
    payload: BudgetCreate,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    res = await service.create_budget(session, user_id=uid, data=payload)
    await session.commit()
    return res


@router.get("/budgets/{budget_id}/utilization")
async def budget_utilization(
    budget_id: UUID,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    res = await service.get_budget_utilization(session, user_id=uid, budget_id=budget_id)
    await session.commit()
    return res


@router.get("/subscriptions")
async def list_subscriptions(
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    items = await service.list_subscriptions(session, user_id=uid)
    await session.commit()
    return {"items": items}


@router.post("/subscriptions", status_code=201)
async def create_subscription(
    payload: SubscriptionCreate,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    res = await service.create_subscription(session, user_id=uid, data=payload)
    await session.commit()
    return res


@router.get("/subscriptions/upcoming")
async def upcoming_subscriptions(
    request: Request,
    days: int = Query(default=30, ge=1, le=365),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    items = await service.list_upcoming_subscriptions(session, user_id=uid, days=days)
    await session.commit()
    return {"items": items}


@router.get("/goals")
async def list_goals(
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    items = await service.list_goals(session, user_id=uid)
    await session.commit()
    return {"items": items}


@router.post("/goals", status_code=201)
async def create_goal(
    payload: GoalCreate,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    res = await service.create_goal(session, user_id=uid, data=payload)
    await session.commit()
    return res


@router.post("/goals/{goal_id}/contributions", status_code=201)
async def contribute_goal(
    goal_id: UUID,
    payload: GoalContributionCreate,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    res = await service.contribute_to_goal(
        session, user_id=uid, goal_id=goal_id, data=payload
    )
    await session.commit()
    return res


@router.post("/goals/simulate")
async def simulate_goal(payload: GoalSimulateRequest) -> dict[str, object]:
    return simulate_savings_goal(
        current_amount=payload.current_amount,
        target_amount=payload.target_amount,
        monthly_contribution=payload.monthly_contribution,
        annual_return_pct=payload.annual_return_pct,
    )


@router.get("/loans")
async def list_loans(
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    items = await service.list_loans(session, user_id=uid)
    await session.commit()
    return {"items": items}


@router.post("/loans", status_code=201)
async def create_loan(
    payload: LoanCreate,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    uid = await _prepare_user_tx(session, request, principal)
    res = await service.create_loan(session, user_id=uid, data=payload)
    await session.commit()
    return res

import contextlib
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.pagination import CursorCodec, clamp_limit, compute_query_hash
from app.core.redis import UpstashRestRedisClient, user_cache_key
from app.finance.calculations import (
    build_emi_schedule,
    compute_budget_utilization,
    compute_signed_amount,
    get_indian_fy_range,
    quantize_money,
    validate_splits,
)
from app.finance.schemas import (
    AccountCreate,
    AccountReconcile,
    AccountUpdate,
    BudgetCreate,
    CategoryCreate,
    GoalContributionCreate,
    GoalCreate,
    LoanCreate,
    SubscriptionCreate,
    TransactionCreate,
    TransactionUpdate,
)


def _money_str(val: Any) -> str:
    return str(quantize_money(Decimal(str(val))))


async def _invalidate_dashboard_cache(
    redis: UpstashRestRedisClient | None, user_id: UUID, currency: str
) -> None:
    if redis is None or not redis.is_configured:
        return
    today = date.today()
    for period in ("monthly", "all"):
        key = user_cache_key(str(user_id), "dash", f"{period}:{today.strftime('%Y-%m')}:{currency}")
        with contextlib.suppress(Exception):
            await redis.delete(key)


# ── Accounts ──────────────────────────────────────────────────────────────────


async def create_account(
    session: AsyncSession, *, user_id: UUID, data: AccountCreate
) -> dict[str, Any]:
    opening = quantize_money(data.opening_balance)
    row = (
        await session.execute(
            text(
                """
                INSERT INTO finance.accounts
                    (user_id, name, account_type, currency, institution_name, last4)
                VALUES
                    (:uid, :name, :atype, :currency, :inst, :last4)
                RETURNING id, user_id, name, account_type, currency,
                          institution_name, last4, is_archived, version, created_at
                """
            ),
            {
                "uid": str(user_id),
                "name": data.name,
                "atype": data.account_type,
                "currency": data.currency,
                "inst": data.institution_name,
                "last4": data.last4,
            },
        )
    ).mappings().one()

    await session.execute(
        text(
            """
            INSERT INTO finance.account_balances
                (account_id, user_id, currency, current_balance, available_balance)
            VALUES
                (:aid, :uid, :currency, :bal, :bal)
            """
        ),
        {"aid": str(row["id"]), "uid": str(user_id), "currency": data.currency, "bal": opening},
    )

    return {
        "id": str(row["id"]),
        "name": row["name"],
        "account_type": row["account_type"],
        "currency": row["currency"].strip(),
        "institution_name": row["institution_name"],
        "last4": row["last4"],
        "is_archived": row["is_archived"],
        "current_balance": _money_str(opening),
        "available_balance": _money_str(opening),
        "version": int(row["version"]),
    }


async def list_accounts(
    session: AsyncSession, *, user_id: UUID, include_archived: bool = False
) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            text(
                """
                SELECT a.id, a.name, a.account_type, a.currency, a.institution_name, a.last4,
                       a.is_archived, a.version,
                       COALESCE(b.current_balance, 0) AS current_balance,
                       COALESCE(b.available_balance, 0) AS available_balance,
                       b.reconciled_balance, b.last_reconciled_at
                FROM finance.accounts a
                LEFT JOIN finance.account_balances b
                  ON b.account_id = a.id AND b.user_id = a.user_id
                WHERE a.user_id = :uid
                  AND (:inc_arch OR a.is_archived = false)
                ORDER BY a.created_at DESC, a.id DESC
                LIMIT 100
                """
            ),
            {"uid": str(user_id), "inc_arch": include_archived},
        )
    ).mappings().all()
    return [
        {
            "id": str(r["id"]),
            "name": r["name"],
            "account_type": r["account_type"],
            "currency": r["currency"].strip(),
            "institution_name": r["institution_name"],
            "last4": r["last4"],
            "is_archived": r["is_archived"],
            "current_balance": _money_str(r["current_balance"]),
            "available_balance": _money_str(r["available_balance"]),
            "reconciled_balance": (
                _money_str(r["reconciled_balance"])
                if r["reconciled_balance"] is not None
                else None
            ),
            "version": int(r["version"]),
        }
        for r in rows
    ]


async def update_account(
    session: AsyncSession, *, user_id: UUID, account_id: UUID, data: AccountUpdate
) -> dict[str, Any]:
    row = (
        await session.execute(
            text(
                """
                UPDATE finance.accounts
                SET name = COALESCE(:name, name),
                    institution_name = COALESCE(:inst, institution_name),
                    version = version + 1,
                    updated_at = now()
                WHERE id = :aid AND user_id = :uid AND version = :ver
                RETURNING id, name, account_type, currency, institution_name, is_archived, version
                """
            ),
            {
                "aid": str(account_id),
                "uid": str(user_id),
                "name": data.name,
                "inst": data.institution_name,
                "ver": data.version,
            },
        )
    ).mappings().first()
    if row is None:
        exists = (
            await session.execute(
                text("SELECT version FROM finance.accounts WHERE id = :aid AND user_id = :uid"),
                {"aid": str(account_id), "uid": str(user_id)},
            )
        ).first()
        if exists is None:
            raise AppError(status_code=404, code="ACCOUNT_NOT_FOUND", message="Account not found.")
        raise AppError(
            status_code=409,
            code="VERSION_CONFLICT",
            message="Account was modified concurrently. Refresh and retry.",
        )
    return {
        "id": str(row["id"]),
        "name": row["name"],
        "account_type": row["account_type"],
        "currency": row["currency"].strip(),
        "institution_name": row["institution_name"],
        "is_archived": row["is_archived"],
        "version": int(row["version"]),
    }


async def archive_account(
    session: AsyncSession, *, user_id: UUID, account_id: UUID
) -> dict[str, Any]:
    row = (
        await session.execute(
            text(
                """
                UPDATE finance.accounts
                SET is_archived = true, version = version + 1, updated_at = now()
                WHERE id = :aid AND user_id = :uid
                RETURNING id, is_archived, version
                """
            ),
            {"aid": str(account_id), "uid": str(user_id)},
        )
    ).mappings().first()
    if row is None:
        raise AppError(status_code=404, code="ACCOUNT_NOT_FOUND", message="Account not found.")
    return {"id": str(row["id"]), "is_archived": row["is_archived"], "version": int(row["version"])}


async def reconcile_account(
    session: AsyncSession, *, user_id: UUID, account_id: UUID, data: AccountReconcile
) -> dict[str, Any]:
    bal = quantize_money(data.reconciled_balance)
    row = (
        await session.execute(
            text(
                """
                UPDATE finance.account_balances
                SET reconciled_balance = :bal,
                    last_reconciled_at = now(),
                    version = version + 1,
                    updated_at = now()
                WHERE account_id = :aid AND user_id = :uid AND version = :ver
                RETURNING account_id, current_balance, reconciled_balance,
                          last_reconciled_at, version
                """
            ),
            {"aid": str(account_id), "uid": str(user_id), "bal": bal, "ver": data.version},
        )
    ).mappings().first()
    if row is None:
        exists = (
            await session.execute(
                text(
                    "SELECT version FROM finance.account_balances "
                    "WHERE account_id = :aid AND user_id = :uid"
                ),
                {"aid": str(account_id), "uid": str(user_id)},
            )
        ).first()
        if exists is None:
            raise AppError(status_code=404, code="ACCOUNT_NOT_FOUND", message="Account not found.")
        raise AppError(
            status_code=409,
            code="VERSION_CONFLICT",
            message="Account balance version mismatch.",
        )
    diff = quantize_money(Decimal(str(row["current_balance"])) - bal)
    return {
        "account_id": str(row["account_id"]),
        "current_balance": _money_str(row["current_balance"]),
        "reconciled_balance": _money_str(row["reconciled_balance"]),
        "difference": _money_str(diff),
        "last_reconciled_at": row["last_reconciled_at"].isoformat(),
        "version": int(row["version"]),
    }


# ── Categories ────────────────────────────────────────────────────────────────


async def list_categories(session: AsyncSession, *, user_id: UUID) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            text(
                """
                SELECT id, user_id, name, kind, icon
                FROM finance.categories
                WHERE (user_id IS NULL OR user_id = :uid) AND is_archived = false
                ORDER BY kind, name
                LIMIT 200
                """
            ),
            {"uid": str(user_id)},
        )
    ).mappings().all()
    return [
        {
            "id": str(r["id"]),
            "name": r["name"],
            "kind": r["kind"],
            "icon": r["icon"],
            "is_global": r["user_id"] is None,
        }
        for r in rows
    ]


async def create_category(
    session: AsyncSession, *, user_id: UUID, data: CategoryCreate
) -> dict[str, Any]:
    row = (
        await session.execute(
            text(
                """
                INSERT INTO finance.categories (user_id, name, kind, icon)
                VALUES (:uid, :name, :kind, :icon)
                RETURNING id, name, kind, icon
                """
            ),
            {"uid": str(user_id), "name": data.name, "kind": data.kind, "icon": data.icon},
        )
    ).mappings().one()
    return {
        "id": str(row["id"]),
        "name": row["name"],
        "kind": row["kind"],
        "icon": row["icon"],
        "is_global": False,
    }


# ── Transactions & Double-Entry Ledger ────────────────────────────────────────


async def _lock_account_balance(
    session: AsyncSession, *, user_id: UUID, account_id: UUID
) -> dict[str, Any]:
    row = (
        await session.execute(
            text(
                """
                SELECT account_id, currency, current_balance
                FROM finance.account_balances
                WHERE user_id = :uid AND account_id = :aid
                FOR UPDATE
                """
            ),
            {"uid": str(user_id), "aid": str(account_id)},
        )
    ).mappings().first()
    if row is None:
        raise AppError(status_code=404, code="ACCOUNT_NOT_FOUND", message="Account not found.")
    return dict(row)


async def create_transaction(
    session: AsyncSession,
    *,
    user_id: UUID,
    data: TransactionCreate,
    redis: UpstashRestRedisClient | None = None,
) -> dict[str, Any]:
    amt = quantize_money(data.amount)
    if data.splits:
        try:
            validate_splits(amt, [s.amount for s in data.splits])
        except ValueError as exc:
            raise AppError(status_code=400, code="INVALID_SPLITS", message=str(exc)) from exc

    journal_id = uuid4()

    if data.txn_type == "TRANSFER":
        if not data.destination_account_id:
            raise AppError(
                status_code=400,
                code="DESTINATION_ACCOUNT_REQUIRED",
                message="Transfers require destination_account_id.",
            )
        if data.destination_account_id == data.account_id:
            raise AppError(
                status_code=400,
                code="SAME_ACCOUNT_TRANSFER",
                message="Source and destination accounts must differ.",
            )

        # Lock accounts in sorted UUID order to prevent deadlocks
        ordered_ids = sorted([data.account_id, data.destination_account_id], key=str)
        locked: dict[str, dict[str, Any]] = {}
        for aid in ordered_ids:
            locked[str(aid)] = await _lock_account_balance(
                session, user_id=user_id, account_id=aid
            )

        pair_id = uuid4()
        out_row = (
            await session.execute(
                text(
                    """
                    INSERT INTO finance.transactions
                        (user_id, account_id, category_id, txn_type, amount, signed_amount,
                         currency, txn_date, description, notes, transfer_pair_id, status)
                    VALUES
                        (:uid, :aid, :cid, 'TRANSFER', :amt, :signed, :cur, :tdate,
                         :desc, :notes, :pair_id, 'POSTED')
                    RETURNING id, txn_date, status, version
                    """
                ),
                {
                    "uid": str(user_id),
                    "aid": str(data.account_id),
                    "cid": str(data.category_id) if data.category_id else None,
                    "amt": amt,
                    "signed": -amt,
                    "cur": data.currency,
                    "tdate": data.txn_date,
                    "desc": data.description or "Internal transfer (out)",
                    "notes": data.notes,
                    "pair_id": str(pair_id),
                },
            )
        ).mappings().one()

        in_row = (
            await session.execute(
                text(
                    """
                    INSERT INTO finance.transactions
                        (user_id, account_id, category_id, txn_type, amount, signed_amount,
                         currency, txn_date, description, notes, transfer_pair_id, status)
                    VALUES
                        (:uid, :aid, :cid, 'TRANSFER', :amt, :signed, :cur, :tdate,
                         :desc, :notes, :pair_id, 'POSTED')
                    RETURNING id
                    """
                ),
                {
                    "uid": str(user_id),
                    "aid": str(data.destination_account_id),
                    "cid": str(data.category_id) if data.category_id else None,
                    "amt": amt,
                    "signed": amt,
                    "cur": data.currency,
                    "tdate": data.txn_date,
                    "desc": data.description or "Internal transfer (in)",
                    "notes": data.notes,
                    "pair_id": str(pair_id),
                },
            )
        ).mappings().one()

        await session.execute(
            text(
                """
                INSERT INTO finance.ledger_entries
                    (user_id, journal_id, account_id, transaction_id, entry_side,
                     ledger_account, amount, currency)
                VALUES
                    (:uid, :jid, :src, :out_tid, 'CREDIT', 'ASSET:ACCOUNT', :neg, :cur),
                    (:uid, :jid, :dst, :in_tid, 'DEBIT', 'ASSET:ACCOUNT', :pos, :cur)
                """
            ),
            {
                "uid": str(user_id),
                "jid": str(journal_id),
                "src": str(data.account_id),
                "dst": str(data.destination_account_id),
                "out_tid": str(out_row["id"]),
                "in_tid": str(in_row["id"]),
                "neg": -amt,
                "pos": amt,
                "cur": data.currency,
            },
        )

        await session.execute(
            text(
                """
                UPDATE finance.account_balances
                SET current_balance = current_balance - :amt,
                    available_balance = available_balance - :amt,
                    version = version + 1, updated_at = now()
                WHERE user_id = :uid AND account_id = :aid
                """
            ),
            {"uid": str(user_id), "aid": str(data.account_id), "amt": amt},
        )
        await session.execute(
            text(
                """
                UPDATE finance.account_balances
                SET current_balance = current_balance + :amt,
                    available_balance = available_balance + :amt,
                    version = version + 1, updated_at = now()
                WHERE user_id = :uid AND account_id = :aid
                """
            ),
            {"uid": str(user_id), "aid": str(data.destination_account_id), "amt": amt},
        )
        await _invalidate_dashboard_cache(redis, user_id, data.currency)
        return {
            "id": str(out_row["id"]),
            "counterpart_id": str(in_row["id"]),
            "transfer_pair_id": str(pair_id),
            "journal_id": str(journal_id),
            "txn_type": "TRANSFER",
            "amount": _money_str(amt),
            "currency": data.currency,
            "txn_date": str(out_row["txn_date"]),
            "status": out_row["status"],
            "version": int(out_row["version"]),
        }

    # Non-transfer transaction
    await _lock_account_balance(session, user_id=user_id, account_id=data.account_id)
    signed = compute_signed_amount(data.txn_type, amt)

    row = (
        await session.execute(
            text(
                """
                INSERT INTO finance.transactions
                    (user_id, account_id, category_id, txn_type, amount, signed_amount,
                     currency, txn_date, description, notes, status)
                VALUES
                    (:uid, :aid, :cid, :ttype, :amt, :signed, :cur, :tdate,
                     :desc, :notes, 'POSTED')
                RETURNING id, txn_type, amount, signed_amount, currency, txn_date,
                          description, status, version
                """
            ),
            {
                "uid": str(user_id),
                "aid": str(data.account_id),
                "cid": str(data.category_id) if data.category_id else None,
                "ttype": data.txn_type,
                "amt": amt,
                "signed": signed,
                "cur": data.currency,
                "tdate": data.txn_date,
                "desc": data.description,
                "notes": data.notes,
            },
        )
    ).mappings().one()
    tid = row["id"]

    # Balanced double-entry journal (sum == 0)
    counter_acct = (
        "INCOME:EXTERNAL" if signed > 0 else "EXPENSE:EXTERNAL"
    )
    await session.execute(
        text(
            """
            INSERT INTO finance.ledger_entries
                (user_id, journal_id, account_id, transaction_id, entry_side,
                 ledger_account, amount, currency)
            VALUES
                (:uid, :jid, :aid, :tid, :side_a, 'ASSET:ACCOUNT', :signed, :cur),
                (:uid, :jid, NULL, :tid, :side_b, :counter_acct, :neg_signed, :cur)
            """
        ),
        {
            "uid": str(user_id),
            "jid": str(journal_id),
            "aid": str(data.account_id),
            "tid": str(tid),
            "side_a": "DEBIT" if signed > 0 else "CREDIT",
            "side_b": "CREDIT" if signed > 0 else "DEBIT",
            "counter_acct": counter_acct,
            "signed": signed,
            "neg_signed": -signed,
            "cur": data.currency,
        },
    )

    for split in data.splits:
        await session.execute(
            text(
                """
                INSERT INTO finance.transaction_splits
                    (user_id, transaction_id, category_id, amount, notes)
                VALUES (:uid, :tid, :cid, :amt, :notes)
                """
            ),
            {
                "uid": str(user_id),
                "tid": str(tid),
                "cid": str(split.category_id) if split.category_id else None,
                "amt": quantize_money(split.amount),
                "notes": split.notes,
            },
        )

    await session.execute(
        text(
            """
            UPDATE finance.account_balances
            SET current_balance = current_balance + :signed,
                available_balance = available_balance + :signed,
                version = version + 1, updated_at = now()
            WHERE user_id = :uid AND account_id = :aid
            """
        ),
        {"uid": str(user_id), "aid": str(data.account_id), "signed": signed},
    )
    await _invalidate_dashboard_cache(redis, user_id, data.currency)

    return {
        "id": str(tid),
        "journal_id": str(journal_id),
        "txn_type": row["txn_type"],
        "amount": _money_str(row["amount"]),
        "signed_amount": _money_str(row["signed_amount"]),
        "currency": row["currency"].strip(),
        "txn_date": str(row["txn_date"]),
        "description": row["description"],
        "status": row["status"],
        "version": int(row["version"]),
    }


async def list_transactions(
    session: AsyncSession,
    *,
    user_id: UUID,
    cursor_codec: CursorCodec,
    limit: int | None = None,
    cursor: str | None = None,
    account_id: UUID | None = None,
    category_id: UUID | None = None,
    txn_type: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    q: str | None = None,
) -> dict[str, Any]:
    page_limit = clamp_limit(limit, default=30, max_limit=100)
    filter_params = {
        "account_id": str(account_id) if account_id else None,
        "category_id": str(category_id) if category_id else None,
        "txn_type": txn_type,
        "from_date": str(from_date) if from_date else None,
        "to_date": str(to_date) if to_date else None,
        "q": q.strip() if q else None,
    }
    qhash = compute_query_hash(filter_params)
    sort = "txn_date:desc"

    clauses = ["user_id = :uid"]
    params: dict[str, Any] = {"uid": str(user_id), "fetch_limit": page_limit + 1}

    if account_id:
        clauses.append("account_id = :account_id")
        params["account_id"] = str(account_id)
    if category_id:
        clauses.append("category_id = :category_id")
        params["category_id"] = str(category_id)
    if txn_type:
        clauses.append("txn_type = :txn_type")
        params["txn_type"] = txn_type
    if from_date:
        clauses.append("txn_date >= :from_date")
        params["from_date"] = from_date
    if to_date:
        clauses.append("txn_date <= :to_date")
        params["to_date"] = to_date
    if q and q.strip():
        clauses.append(
            "(search_vector @@ plainto_tsquery('english', :q) OR description ILIKE :qlike)"
        )
        params["q"] = q.strip()
        params["qlike"] = f"%{q.strip()}%"

    if cursor:
        decoded = cursor_codec.decode(
            cursor,
            expected_user_id=str(user_id),
            expected_query_hash=qhash,
            expected_sort=sort,
        )
        clauses.append("(txn_date, id) < (CAST(:c_date AS date), CAST(:c_id AS uuid))")
        params["c_date"] = date.fromisoformat(str(decoded.key[0]))
        params["c_id"] = str(decoded.key[1])

    where_sql = " AND ".join(clauses)
    rows = (
        await session.execute(
            text(
                f"""
                SELECT id, account_id, category_id, txn_type, amount, signed_amount,
                       currency, txn_date, description, status, transfer_pair_id, version
                FROM finance.transactions
                WHERE {where_sql}
                ORDER BY txn_date DESC, id DESC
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
            key=[str(last["txn_date"]), str(last["id"])],
        )

    return {
        "items": [
            {
                "id": str(r["id"]),
                "account_id": str(r["account_id"]),
                "category_id": str(r["category_id"]) if r["category_id"] else None,
                "txn_type": r["txn_type"],
                "amount": _money_str(r["amount"]),
                "signed_amount": _money_str(r["signed_amount"]),
                "currency": r["currency"].strip(),
                "txn_date": str(r["txn_date"]),
                "description": r["description"],
                "status": r["status"],
                "transfer_pair_id": str(r["transfer_pair_id"]) if r["transfer_pair_id"] else None,
                "version": int(r["version"]),
            }
            for r in page_rows
        ],
        "next_cursor": next_cursor,
        "has_more": has_more,
        "limit": page_limit,
    }


async def get_transaction_details(
    session: AsyncSession, *, user_id: UUID, transaction_id: UUID
) -> dict[str, Any]:
    row = (
        await session.execute(
            text(
                """
                SELECT id, account_id, category_id, txn_type, amount, signed_amount,
                       currency, txn_date, description, notes, status,
                       transfer_pair_id, reverses_transaction_id, version
                FROM finance.transactions
                WHERE id = :tid AND user_id = :uid
                """
            ),
            {"tid": str(transaction_id), "uid": str(user_id)},
        )
    ).mappings().first()
    if row is None:
        raise AppError(
            status_code=404, code="TRANSACTION_NOT_FOUND", message="Transaction not found."
        )

    splits = (
        await session.execute(
            text(
                """
                SELECT id, category_id, amount, notes
                FROM finance.transaction_splits
                WHERE transaction_id = :tid AND user_id = :uid
                """
            ),
            {"tid": str(transaction_id), "uid": str(user_id)},
        )
    ).mappings().all()

    return {
        "id": str(row["id"]),
        "account_id": str(row["account_id"]),
        "category_id": str(row["category_id"]) if row["category_id"] else None,
        "txn_type": row["txn_type"],
        "amount": _money_str(row["amount"]),
        "signed_amount": _money_str(row["signed_amount"]),
        "currency": row["currency"].strip(),
        "txn_date": str(row["txn_date"]),
        "description": row["description"],
        "notes": row["notes"],
        "status": row["status"],
        "version": int(row["version"]),
        "splits": [
            {
                "id": str(s["id"]),
                "category_id": str(s["category_id"]) if s["category_id"] else None,
                "amount": _money_str(s["amount"]),
                "notes": s["notes"],
            }
            for s in splits
        ],
    }


async def update_transaction(
    session: AsyncSession, *, user_id: UUID, transaction_id: UUID, data: TransactionUpdate
) -> dict[str, Any]:
    row = (
        await session.execute(
            text(
                """
                UPDATE finance.transactions
                SET category_id = COALESCE(:cid, category_id),
                    description = COALESCE(:desc, description),
                    notes = COALESCE(:notes, notes),
                    version = version + 1,
                    updated_at = now()
                WHERE id = :tid AND user_id = :uid AND version = :ver AND status = 'POSTED'
                RETURNING id, category_id, description, notes, status, version
                """
            ),
            {
                "tid": str(transaction_id),
                "uid": str(user_id),
                "cid": str(data.category_id) if data.category_id else None,
                "desc": data.description,
                "notes": data.notes,
                "ver": data.version,
            },
        )
    ).mappings().first()
    if row is None:
        exists = (
            await session.execute(
                text(
                    "SELECT status, version FROM finance.transactions "
                    "WHERE id = :tid AND user_id = :uid"
                ),
                {"tid": str(transaction_id), "uid": str(user_id)},
            )
        ).mappings().first()
        if exists is None:
            raise AppError(
                status_code=404, code="TRANSACTION_NOT_FOUND", message="Transaction not found."
            )
        raise AppError(
            status_code=409,
            code="TRANSACTION_CONFLICT",
            message="Transaction cannot be modified (reversed or version mismatch).",
        )
    return {
        "id": str(row["id"]),
        "category_id": str(row["category_id"]) if row["category_id"] else None,
        "description": row["description"],
        "notes": row["notes"],
        "status": row["status"],
        "version": int(row["version"]),
    }


async def reverse_transaction(
    session: AsyncSession,
    *,
    user_id: UUID,
    transaction_id: UUID,
    reason: str,
    redis: UpstashRestRedisClient | None = None,
) -> dict[str, Any]:
    orig = (
        await session.execute(
            text(
                """
                SELECT id, account_id, category_id, txn_type, amount, signed_amount,
                       currency, txn_date, status
                FROM finance.transactions
                WHERE id = :tid AND user_id = :uid
                FOR UPDATE
                """
            ),
            {"tid": str(transaction_id), "uid": str(user_id)},
        )
    ).mappings().first()
    if orig is None:
        raise AppError(
            status_code=404, code="TRANSACTION_NOT_FOUND", message="Transaction not found."
        )
    if orig["status"] == "REVERSED":
        raise AppError(
            status_code=409, code="ALREADY_REVERSED", message="Transaction is already reversed."
        )

    counter_signed = -quantize_money(Decimal(str(orig["signed_amount"])))
    amt = quantize_money(Decimal(str(orig["amount"])))
    await _lock_account_balance(session, user_id=user_id, account_id=orig["account_id"])

    rev = (
        await session.execute(
            text(
                """
                INSERT INTO finance.transactions
                    (user_id, account_id, category_id, txn_type, amount, signed_amount,
                     currency, txn_date, description, notes, reverses_transaction_id, status)
                VALUES
                    (:uid, :aid, :cid, 'REVERSAL', :amt, :signed, :cur, CURRENT_DATE,
                     :desc, :reason, :orig_id, 'POSTED')
                RETURNING id, txn_type, signed_amount, status
                """
            ),
            {
                "uid": str(user_id),
                "aid": str(orig["account_id"]),
                "cid": str(orig["category_id"]) if orig["category_id"] else None,
                "amt": amt,
                "signed": counter_signed,
                "cur": orig["currency"].strip(),
                "desc": f"Reversal of {orig['id']}",
                "reason": reason,
                "orig_id": str(orig["id"]),
            },
        )
    ).mappings().one()

    await session.execute(
        text(
            "UPDATE finance.transactions SET status = 'REVERSED', version = version + 1, "
            "updated_at = now() WHERE id = :tid AND user_id = :uid"
        ),
        {"tid": str(orig["id"]), "uid": str(user_id)},
    )

    jid = uuid4()
    await session.execute(
        text(
            """
            INSERT INTO finance.ledger_entries
                (user_id, journal_id, account_id, transaction_id, entry_side,
                 ledger_account, amount, currency)
            VALUES
                (:uid, :jid, :aid, :tid, :side_a, 'ASSET:ACCOUNT', :signed, :cur),
                (:uid, :jid, NULL, :tid, :side_b, 'REVERSAL:COUNTER', :neg_signed, :cur)
            """
        ),
        {
            "uid": str(user_id),
            "jid": str(jid),
            "aid": str(orig["account_id"]),
            "tid": str(rev["id"]),
            "side_a": "DEBIT" if counter_signed > 0 else "CREDIT",
            "side_b": "CREDIT" if counter_signed > 0 else "DEBIT",
            "signed": counter_signed,
            "neg_signed": -counter_signed,
            "cur": orig["currency"].strip(),
        },
    )

    await session.execute(
        text(
            """
            UPDATE finance.account_balances
            SET current_balance = current_balance + :signed,
                available_balance = available_balance + :signed,
                version = version + 1, updated_at = now()
            WHERE user_id = :uid AND account_id = :aid
            """
        ),
        {"uid": str(user_id), "aid": str(orig["account_id"]), "signed": counter_signed},
    )
    await _invalidate_dashboard_cache(redis, user_id, orig["currency"].strip())
    return {
        "reversal_transaction_id": str(rev["id"]),
        "reversed_transaction_id": str(orig["id"]),
        "signed_amount": _money_str(counter_signed),
        "status": "REVERSED",
    }


# ── Budgets, Subscriptions, Goals, Loans ──────────────────────────────────────


async def create_budget(
    session: AsyncSession, *, user_id: UUID, data: BudgetCreate
) -> dict[str, Any]:
    if data.period_end < data.period_start:
        raise AppError(
            status_code=400, code="INVALID_PERIOD", message="period_end must be >= period_start."
        )
    row = (
        await session.execute(
            text(
                """
                INSERT INTO finance.budgets
                    (user_id, name, period_type, period_start, period_end, currency,
                     total_limit, rollover_enabled)
                VALUES (:uid, :name, :ptype, :pstart, :pend, :cur, :limit, :rollover)
                RETURNING id, name, period_type, period_start, period_end, currency, total_limit
                """
            ),
            {
                "uid": str(user_id),
                "name": data.name,
                "ptype": data.period_type,
                "pstart": data.period_start,
                "pend": data.period_end,
                "cur": data.currency,
                "limit": quantize_money(data.total_limit),
                "rollover": data.rollover_enabled,
            },
        )
    ).mappings().one()
    for cat in data.categories:
        await session.execute(
            text(
                """
                INSERT INTO finance.budget_categories
                    (user_id, budget_id, category_id, limit_amount, rollover_amount,
                     alert_threshold_pct)
                VALUES (:uid, :bid, :cid, :limit, :rollover, :threshold)
                """
            ),
            {
                "uid": str(user_id),
                "bid": str(row["id"]),
                "cid": str(cat.category_id),
                "limit": quantize_money(cat.limit_amount),
                "rollover": quantize_money(cat.rollover_amount),
                "threshold": cat.alert_threshold_pct,
            },
        )
    return {
        "id": str(row["id"]),
        "name": row["name"],
        "period_type": row["period_type"],
        "period_start": str(row["period_start"]),
        "period_end": str(row["period_end"]),
        "currency": row["currency"].strip(),
        "total_limit": _money_str(row["total_limit"]),
    }


async def get_budget_utilization(
    session: AsyncSession, *, user_id: UUID, budget_id: UUID
) -> dict[str, Any]:
    budget = (
        await session.execute(
            text(
                """
                SELECT id, name, period_start, period_end, currency, total_limit
                FROM finance.budgets WHERE id = :bid AND user_id = :uid
                """
            ),
            {"bid": str(budget_id), "uid": str(user_id)},
        )
    ).mappings().first()
    if budget is None:
        raise AppError(status_code=404, code="BUDGET_NOT_FOUND", message="Budget not found.")

    spent_row = (
        await session.execute(
            text(
                """
                SELECT COALESCE(SUM(amount), 0) AS spent
                FROM finance.transactions
                WHERE user_id = :uid
                  AND txn_type = 'EXPENSE'
                  AND status = 'POSTED'
                  AND currency = :cur
                  AND txn_date BETWEEN :pstart AND :pend
                """
            ),
            {
                "uid": str(user_id),
                "cur": budget["currency"].strip(),
                "pstart": budget["period_start"],
                "pend": budget["period_end"],
            },
        )
    ).mappings().one()

    util = compute_budget_utilization(
        limit_amount=Decimal(str(budget["total_limit"])),
        rollover_amount=Decimal("0"),
        spent_amount=Decimal(str(spent_row["spent"])),
    )
    return {
        "budget_id": str(budget["id"]),
        "name": budget["name"],
        "currency": budget["currency"].strip(),
        **util,
    }


async def create_subscription(
    session: AsyncSession, *, user_id: UUID, data: SubscriptionCreate
) -> dict[str, Any]:
    row = (
        await session.execute(
            text(
                """
                INSERT INTO finance.subscriptions
                    (user_id, name, billing_cycle, amount, currency, next_renewal_date)
                VALUES (:uid, :name, :cycle, :amt, :cur, :rdate)
                RETURNING id, name, billing_cycle, amount, currency, next_renewal_date, status
                """
            ),
            {
                "uid": str(user_id),
                "name": data.name,
                "cycle": data.billing_cycle,
                "amt": quantize_money(data.amount),
                "cur": data.currency,
                "rdate": data.next_renewal_date,
            },
        )
    ).mappings().one()
    return {
        "id": str(row["id"]),
        "name": row["name"],
        "billing_cycle": row["billing_cycle"],
        "amount": _money_str(row["amount"]),
        "currency": row["currency"].strip(),
        "next_renewal_date": str(row["next_renewal_date"]),
        "status": row["status"],
    }


async def list_upcoming_subscriptions(
    session: AsyncSession, *, user_id: UUID, days: int = 30
) -> list[dict[str, Any]]:
    cutoff = date.today() + timedelta(days=min(max(days, 1), 365))
    rows = (
        await session.execute(
            text(
                """
                SELECT id, name, billing_cycle, amount, currency, next_renewal_date, status
                FROM finance.subscriptions
                WHERE user_id = :uid AND status = 'ACTIVE' AND next_renewal_date <= :cutoff
                ORDER BY next_renewal_date ASC
                LIMIT 100
                """
            ),
            {"uid": str(user_id), "cutoff": cutoff},
        )
    ).mappings().all()
    return [
        {
            "id": str(r["id"]),
            "name": r["name"],
            "billing_cycle": r["billing_cycle"],
            "amount": _money_str(r["amount"]),
            "currency": r["currency"].strip(),
            "next_renewal_date": str(r["next_renewal_date"]),
            "status": r["status"],
        }
        for r in rows
    ]


async def create_goal(
    session: AsyncSession, *, user_id: UUID, data: GoalCreate
) -> dict[str, Any]:
    row = (
        await session.execute(
            text(
                """
                INSERT INTO finance.savings_goals
                    (user_id, name, target_amount, current_amount, currency, target_date)
                VALUES (:uid, :name, :target, :cur_amt, :cur, :tdate)
                RETURNING id, name, target_amount, current_amount, currency, target_date, status
                """
            ),
            {
                "uid": str(user_id),
                "name": data.name,
                "target": quantize_money(data.target_amount),
                "cur_amt": quantize_money(data.current_amount),
                "cur": data.currency,
                "tdate": data.target_date,
            },
        )
    ).mappings().one()
    return {
        "id": str(row["id"]),
        "name": row["name"],
        "target_amount": _money_str(row["target_amount"]),
        "current_amount": _money_str(row["current_amount"]),
        "currency": row["currency"].strip(),
        "target_date": str(row["target_date"]) if row["target_date"] else None,
        "status": row["status"],
    }


async def contribute_to_goal(
    session: AsyncSession, *, user_id: UUID, goal_id: UUID, data: GoalContributionCreate
) -> dict[str, Any]:
    amt = quantize_money(data.amount)
    goal = (
        await session.execute(
            text(
                """
                UPDATE finance.savings_goals
                SET current_amount = current_amount + :amt,
                    status = CASE WHEN current_amount + :amt >= target_amount
                             THEN 'COMPLETED' ELSE status END,
                    version = version + 1
                WHERE id = :gid AND user_id = :uid
                RETURNING id, target_amount, current_amount, status
                """
            ),
            {"gid": str(goal_id), "uid": str(user_id), "amt": amt},
        )
    ).mappings().first()
    if goal is None:
        raise AppError(status_code=404, code="GOAL_NOT_FOUND", message="Savings goal not found.")

    await session.execute(
        text(
            """
            INSERT INTO finance.goal_contributions (user_id, goal_id, transaction_id, amount)
            VALUES (:uid, :gid, :tid, :amt)
            """
        ),
        {
            "uid": str(user_id),
            "gid": str(goal_id),
            "tid": str(data.transaction_id) if data.transaction_id else None,
            "amt": amt,
        },
    )
    return {
        "goal_id": str(goal["id"]),
        "target_amount": _money_str(goal["target_amount"]),
        "current_amount": _money_str(goal["current_amount"]),
        "status": goal["status"],
    }


async def create_loan(
    session: AsyncSession, *, user_id: UUID, data: LoanCreate
) -> dict[str, Any]:
    emi, schedule = build_emi_schedule(
        data.principal, data.interest_rate, data.tenure_months, data.start_date
    )
    row = (
        await session.execute(
            text(
                """
                INSERT INTO finance.loans
                    (user_id, account_id, lender_name, principal, interest_rate,
                     tenure_months, emi_amount, currency, start_date)
                VALUES
                    (:uid, :aid, :lender, :principal, :rate, :tenure, :emi, :cur, :sdate)
                RETURNING id, lender_name, principal, interest_rate, tenure_months,
                          emi_amount, currency, start_date, status
                """
            ),
            {
                "uid": str(user_id),
                "aid": str(data.account_id) if data.account_id else None,
                "lender": data.lender_name,
                "principal": quantize_money(data.principal),
                "rate": data.interest_rate,
                "tenure": data.tenure_months,
                "emi": emi,
                "cur": data.currency,
                "sdate": data.start_date,
            },
        )
    ).mappings().one()

    for item in schedule:
        await session.execute(
            text(
                """
                INSERT INTO finance.loan_emi_schedules
                    (user_id, loan_id, installment_no, due_date, principal_part, interest_part)
                VALUES (:uid, :lid, :no, :due, :pp, :ip)
                """
            ),
            {
                "uid": str(user_id),
                "lid": str(row["id"]),
                "no": item.installment_no,
                "due": item.due_date,
                "pp": item.principal_part,
                "ip": item.interest_part,
            },
        )
    return {
        "id": str(row["id"]),
        "lender_name": row["lender_name"],
        "principal": _money_str(row["principal"]),
        "interest_rate": str(row["interest_rate"]),
        "tenure_months": int(row["tenure_months"]),
        "emi_amount": _money_str(row["emi_amount"]),
        "currency": row["currency"].strip(),
        "installments_generated": len(schedule),
        "status": row["status"],
    }


# ── Dashboard & Indian Financial Year Reports ─────────────────────────────────


async def get_dashboard_summary(
    session: AsyncSession,
    *,
    user_id: UUID,
    currency: str = "INR",
    from_date: date | None = None,
    to_date: date | None = None,
    redis: UpstashRestRedisClient | None = None,
) -> dict[str, Any]:
    today = date.today()
    p_start = from_date or today.replace(day=1)
    p_end = to_date or today
    use_cache = redis is not None and redis.is_configured and not (from_date or to_date)
    cache_key = user_cache_key(
        str(user_id), "dash", f"monthly:{today.strftime('%Y-%m')}:{currency}"
    )

    if use_cache and redis is not None:
        with contextlib.suppress(Exception):
            cached = await redis.get_json(cache_key)
            if isinstance(cached, dict):
                return {**cached, "cache_hit": True}

    bal_row = (
        await session.execute(
            text(
                """
                SELECT COALESCE(SUM(b.current_balance), 0) AS total_balance
                FROM finance.account_balances b
                JOIN finance.accounts a ON a.id = b.account_id AND a.user_id = b.user_id
                WHERE b.user_id = :uid AND b.currency = :cur AND a.is_archived = false
                """
            ),
            {"uid": str(user_id), "cur": currency},
        )
    ).mappings().one()

    # Strictly exclude TRANSFER and REVERSED rows from income & expense aggregates
    flow_row = (
        await session.execute(
            text(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN txn_type IN ('INCOME','REFUND')
                                      THEN amount ELSE 0 END), 0) AS total_income,
                    COALESCE(SUM(CASE WHEN txn_type = 'EXPENSE'
                                      THEN amount ELSE 0 END), 0) AS total_expense
                FROM finance.transactions
                WHERE user_id = :uid
                  AND currency = :cur
                  AND status = 'POSTED'
                  AND txn_type NOT IN ('TRANSFER','REVERSAL')
                  AND txn_date BETWEEN :pstart AND :pend
                """
            ),
            {"uid": str(user_id), "cur": currency, "pstart": p_start, "pend": p_end},
        )
    ).mappings().one()

    income = quantize_money(Decimal(str(flow_row["total_income"])))
    expense = quantize_money(Decimal(str(flow_row["total_expense"])))
    net_savings = quantize_money(income - expense)
    summary = {
        "currency": currency,
        "period_start": str(p_start),
        "period_end": str(p_end),
        "total_balance": _money_str(bal_row["total_balance"]),
        "total_income": _money_str(income),
        "total_expense": _money_str(expense),
        "net_savings": _money_str(net_savings),
        "computed_at": datetime.now(UTC).isoformat(),
        "cache_hit": False,
    }

    if use_cache and redis is not None:
        with contextlib.suppress(Exception):
            await redis.set_json(cache_key, summary, ttl_seconds=60)
    return summary


async def get_spending_by_category(
    session: AsyncSession,
    *,
    user_id: UUID,
    currency: str = "INR",
    from_date: date | None = None,
    to_date: date | None = None,
) -> list[dict[str, Any]]:
    today = date.today()
    p_start = from_date or today.replace(day=1)
    p_end = to_date or today
    rows = (
        await session.execute(
            text(
                """
                SELECT
                    t.category_id,
                    COALESCE(c.name, 'Uncategorized') AS category_name,
                    SUM(t.amount) AS total_amount,
                    COUNT(*) AS txn_count
                FROM finance.transactions t
                LEFT JOIN finance.categories c ON c.id = t.category_id
                WHERE t.user_id = :uid
                  AND t.currency = :cur
                  AND t.status = 'POSTED'
                  AND t.txn_type = 'EXPENSE'
                  AND t.txn_date BETWEEN :pstart AND :pend
                GROUP BY t.category_id, c.name
                ORDER BY total_amount DESC
                LIMIT 50
                """
            ),
            {"uid": str(user_id), "cur": currency, "pstart": p_start, "pend": p_end},
        )
    ).mappings().all()
    return [
        {
            "category_id": str(r["category_id"]) if r["category_id"] else None,
            "category_name": r["category_name"],
            "total_amount": _money_str(r["total_amount"]),
            "txn_count": int(r["txn_count"]),
        }
        for r in rows
    ]


async def list_budgets(session: AsyncSession, *, user_id: UUID) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            text(
                """
                SELECT b.id, b.name, b.period_type, b.period_start, b.period_end,
                       b.currency, b.total_limit, b.rollover_enabled,
                       COALESCE((
                           SELECT SUM(t.amount)
                           FROM finance.transactions t
                           WHERE t.user_id = b.user_id
                             AND t.currency = b.currency
                             AND t.txn_type = 'EXPENSE'
                             AND t.status = 'POSTED'
                             AND t.txn_date BETWEEN b.period_start AND b.period_end
                       ), 0) AS spent_amount
                FROM finance.budgets b
                WHERE b.user_id = :uid
                ORDER BY b.period_start DESC, b.id DESC
                LIMIT 100
                """
            ),
            {"uid": str(user_id)},
        )
    ).mappings().all()
    results: list[dict[str, Any]] = []
    for r in rows:
        util = compute_budget_utilization(
            limit_amount=Decimal(str(r["total_limit"])),
            rollover_amount=Decimal("0"),
            spent_amount=Decimal(str(r["spent_amount"])),
        )
        results.append(
            {
                "id": str(r["id"]),
                "name": r["name"],
                "period_type": r["period_type"],
                "period_start": str(r["period_start"]),
                "period_end": str(r["period_end"]),
                "currency": r["currency"].strip(),
                "total_limit": _money_str(r["total_limit"]),
                "rollover_enabled": bool(r["rollover_enabled"]),
                **util,
            }
        )
    return results


async def list_goals(session: AsyncSession, *, user_id: UUID) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            text(
                """
                SELECT id, name, target_amount, current_amount, currency, target_date, status
                FROM finance.savings_goals
                WHERE user_id = :uid
                ORDER BY created_at DESC, id DESC
                LIMIT 100
                """
            ),
            {"uid": str(user_id)},
        )
    ).mappings().all()
    return [
        {
            "id": str(r["id"]),
            "name": r["name"],
            "target_amount": _money_str(r["target_amount"]),
            "current_amount": _money_str(r["current_amount"]),
            "currency": r["currency"].strip(),
            "target_date": str(r["target_date"]) if r["target_date"] else None,
            "status": r["status"],
        }
        for r in rows
    ]


async def list_subscriptions(session: AsyncSession, *, user_id: UUID) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            text(
                """
                SELECT id, name, billing_cycle, amount, currency, next_renewal_date, status
                FROM finance.subscriptions
                WHERE user_id = :uid
                ORDER BY next_renewal_date ASC, id ASC
                LIMIT 100
                """
            ),
            {"uid": str(user_id)},
        )
    ).mappings().all()
    return [
        {
            "id": str(r["id"]),
            "name": r["name"],
            "billing_cycle": r["billing_cycle"],
            "amount": _money_str(r["amount"]),
            "currency": r["currency"].strip(),
            "next_renewal_date": str(r["next_renewal_date"]),
            "status": r["status"],
        }
        for r in rows
    ]


async def list_loans(session: AsyncSession, *, user_id: UUID) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            text(
                """
                SELECT id, lender_name, principal, interest_rate, tenure_months,
                       emi_amount, currency, start_date, status
                FROM finance.loans
                WHERE user_id = :uid
                ORDER BY created_at DESC, id DESC
                LIMIT 100
                """
            ),
            {"uid": str(user_id)},
        )
    ).mappings().all()
    return [
        {
            "id": str(r["id"]),
            "lender_name": r["lender_name"],
            "principal": _money_str(r["principal"]),
            "interest_rate": str(r["interest_rate"]),
            "tenure_months": int(r["tenure_months"]),
            "emi_amount": _money_str(r["emi_amount"]),
            "currency": r["currency"].strip(),
            "start_date": str(r["start_date"]),
            "status": r["status"],
        }
        for r in rows
    ]


async def get_financial_year_summary(
    session: AsyncSession,
    *,
    user_id: UUID,
    fy_label: str | None = None,
    currency: str = "INR",
) -> dict[str, Any]:
    label, fy_start, fy_end = get_indian_fy_range(fy_label=fy_label)
    summary = await get_dashboard_summary(
        session, user_id=user_id, currency=currency, from_date=fy_start, to_date=fy_end
    )
    return {"financial_year": label, **summary}

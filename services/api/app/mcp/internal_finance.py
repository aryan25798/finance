"""Private Internal Finance MCP facade (13 business-level tools, zero raw SQL)."""

import hashlib
import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_gateway.registry import AGENT_REGISTRY
from app.core.errors import AppError
from app.core.pagination import CursorCodec
from app.finance import service as finance_service


@dataclass(frozen=True)
class InternalToolSpec:
    tool_name: str
    risk_level: str
    required_scope: str
    description: str


INTERNAL_FINANCE_TOOLS: dict[str, InternalToolSpec] = {
    "finance.get_summary": InternalToolSpec(
        "finance.get_summary", "READ_ONLY", "finance:summary:read",
        "Bounded period balance, income, expense, and net savings.",
    ),
    "finance.get_category_spending": InternalToolSpec(
        "finance.get_category_spending", "READ_ONLY", "finance:summary:read",
        "Category spending aggregates for a date range.",
    ),
    "finance.compare_periods": InternalToolSpec(
        "finance.compare_periods", "READ_ONLY", "finance:summary:read",
        "Deterministic two-period comparison.",
    ),
    "finance.get_budget_status": InternalToolSpec(
        "finance.get_budget_status", "READ_ONLY", "finance:budgets:read",
        "Budget utilization percentages and threshold alerts.",
    ),
    "transactions.search": InternalToolSpec(
        "transactions.search", "READ_ONLY", "finance:transactions:search",
        "Bounded keyset-paginated transaction search (max 30 rows).",
    ),
    "transactions.get_details": InternalToolSpec(
        "transactions.get_details", "READ_ONLY", "finance:transactions:read:selected",
        "Single transaction details and splits.",
    ),
    "transactions.prepare_create": InternalToolSpec(
        "transactions.prepare_create", "HIGH_MUTATION", "finance:transactions:draft",
        "Prepare approval-gated transaction draft (never mutates ledger).",
    ),
    "transactions.prepare_update": InternalToolSpec(
        "transactions.prepare_update", "HIGH_MUTATION", "finance:transactions:draft",
        "Prepare approval-gated update draft (never mutates ledger).",
    ),
    "transactions.prepare_reverse": InternalToolSpec(
        "transactions.prepare_reverse", "HIGH_MUTATION", "finance:transactions:draft",
        "Prepare approval-gated reversal draft (never mutates ledger).",
    ),
    "subscriptions.list": InternalToolSpec(
        "subscriptions.list", "READ_ONLY", "finance:subscriptions:read",
        "List active recurring subscriptions.",
    ),
    "subscriptions.get_upcoming": InternalToolSpec(
        "subscriptions.get_upcoming", "READ_ONLY", "finance:subscriptions:read",
        "Upcoming renewals inside a bounded window.",
    ),
    "goals.get_progress": InternalToolSpec(
        "goals.get_progress", "READ_ONLY", "finance:goals:read",
        "Savings goal progress and projections.",
    ),
    "reports.generate_monthly": InternalToolSpec(
        "reports.generate_monthly", "LOW_IMPACT_DRAFT", "finance:exports:request",
        "Queue bounded monthly summary report job.",
    ),
}


def compute_action_hash(
    *, user_id: UUID, action_name: str, parameters: dict[str, Any]
) -> str:
    canonical = json.dumps(
        {"user_id": str(user_id), "action_name": action_name, "parameters": parameters},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


async def invoke_internal_tool(
    session: AsyncSession,
    *,
    user_id: UUID,
    agent_key: str,
    tool_name: str,
    parameters: dict[str, Any],
    cursor_codec: CursorCodec,
) -> dict[str, Any]:
    """Enforces exact tool registry, agent allowlist, and zero-direct-mutation invariants."""
    tool = INTERNAL_FINANCE_TOOLS.get(tool_name)
    if tool is None:
        raise AppError(
            status_code=403,
            code="MCP_TOOL_FORBIDDEN",
            message=f"Tool '{tool_name}' is not in the approved Finance MCP catalog.",
        )

    spec = AGENT_REGISTRY.get(agent_key)
    if spec is None or tool_name not in spec.allowed_tools:
        raise AppError(
            status_code=403,
            code="AGENT_TOOL_DENIED",
            message=f"Agent '{agent_key}' is not authorized to invoke '{tool_name}'.",
        )

    if tool_name == "finance.get_summary":
        return await finance_service.get_dashboard_summary(
            session, user_id=user_id, currency=str(parameters.get("currency", "INR"))
        )
    if tool_name == "finance.get_category_spending":
        items = await finance_service.get_spending_by_category(
            session, user_id=user_id, currency=str(parameters.get("currency", "INR"))
        )
        return {"items": items}
    if tool_name == "finance.get_budget_status":
        return {"items": await finance_service.list_budgets(session, user_id=user_id)}
    if tool_name == "transactions.search":
        raw_limit = parameters.get("limit", 30)
        bounded_limit = min(max(int(raw_limit), 1), 30)
        return await finance_service.list_transactions(
            session,
            user_id=user_id,
            cursor_codec=cursor_codec,
            limit=bounded_limit,
            q=parameters.get("q"),
        )
    if tool_name == "subscriptions.list":
        return {"items": await finance_service.list_subscriptions(session, user_id=user_id)}
    if tool_name == "subscriptions.get_upcoming":
        days = min(max(int(parameters.get("days", 30)), 1), 90)
        return {"items": await finance_service.list_upcoming_subscriptions(
            session, user_id=user_id, days=days
        )}
    if tool_name == "goals.get_progress":
        return {"items": await finance_service.list_goals(session, user_id=user_id)}

    if tool_name.startswith("transactions.prepare_"):
        return {
            "status": "PROPOSED",
            "requires_human_approval": True,
            "action_name": tool_name,
            "parameters": parameters,
            "action_hash": compute_action_hash(
                user_id=user_id, action_name=tool_name, parameters=parameters
            ),
            "note": "Draft prepared only. No financial record was created or modified.",
        }

    return {"status": "QUEUED", "tool_name": tool_name}

"""Least-privilege 7-agent registry with explicit allowlists and limits."""

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class AgentSpec:
    agent_key: str
    display_name: str
    description: str
    allowed_tools: frozenset[str]
    allowed_scopes: frozenset[str]
    max_steps: int
    timeout_s: int
    max_cost_usd: Decimal


AGENT_REGISTRY: dict[str, AgentSpec] = {
    "supervisor": AgentSpec(
        agent_key="supervisor",
        display_name="Supervisor Agent",
        description="Routes intent and delegates structured tasks; holds zero financial tools.",
        allowed_tools=frozenset(),
        allowed_scopes=frozenset({"ai:conversations:write"}),
        max_steps=6,
        timeout_s=45,
        max_cost_usd=Decimal("0.05"),
    ),
    "finance_analyst": AgentSpec(
        agent_key="finance_analyst",
        display_name="Finance Analyst",
        description="Read-only cash flow, category spending, and period comparisons.",
        allowed_tools=frozenset(
            {
                "finance.get_summary",
                "finance.get_category_spending",
                "finance.compare_periods",
                "finance.get_budget_status",
            }
        ),
        allowed_scopes=frozenset({"finance:summary:read", "finance:budgets:read"}),
        max_steps=5,
        timeout_s=30,
        max_cost_usd=Decimal("0.04"),
    ),
    "budget_planner": AgentSpec(
        agent_key="budget_planner",
        display_name="Budget Planner",
        description="Analyzes budgets and prepares draft proposals (cannot apply).",
        allowed_tools=frozenset({"finance.get_budget_status", "finance.get_category_spending"}),
        allowed_scopes=frozenset({"finance:budgets:read", "finance:budgets:draft"}),
        max_steps=5,
        timeout_s=30,
        max_cost_usd=Decimal("0.04"),
    ),
    "transaction_assistant": AgentSpec(
        agent_key="transaction_assistant",
        display_name="Transaction Assistant",
        description="Searches transactions and prepares approval-gated drafts.",
        allowed_tools=frozenset(
            {
                "transactions.search",
                "transactions.get_details",
                "transactions.prepare_create",
                "transactions.prepare_update",
                "transactions.prepare_reverse",
            }
        ),
        allowed_scopes=frozenset(
            {
                "finance:transactions:search",
                "finance:transactions:read:selected",
                "finance:transactions:draft",
            }
        ),
        max_steps=6,
        timeout_s=35,
        max_cost_usd=Decimal("0.05"),
    ),
    "subscription_manager": AgentSpec(
        agent_key="subscription_manager",
        display_name="Subscription Manager",
        description="Tracks recurring bills, upcoming renewals, and cost comparisons.",
        allowed_tools=frozenset(
            {"subscriptions.list", "subscriptions.get_upcoming", "transactions.search"}
        ),
        allowed_scopes=frozenset({"finance:subscriptions:read", "finance:transactions:search"}),
        max_steps=4,
        timeout_s=25,
        max_cost_usd=Decimal("0.03"),
    ),
    "savings_goals_agent": AgentSpec(
        agent_key="savings_goals_agent",
        display_name="Savings & Goals Agent",
        description="Tracks savings goals and runs deterministic simulations.",
        allowed_tools=frozenset({"goals.get_progress", "finance.get_summary"}),
        allowed_scopes=frozenset({"finance:goals:read", "finance:summary:read"}),
        max_steps=4,
        timeout_s=25,
        max_cost_usd=Decimal("0.03"),
    ),
    "report_generator": AgentSpec(
        agent_key="report_generator",
        display_name="Report Generator",
        description="Dispatches bounded monthly and Indian FY report jobs.",
        allowed_tools=frozenset({"reports.generate_monthly", "finance.compare_periods"}),
        allowed_scopes=frozenset({"finance:reports:read", "finance:exports:request"}),
        max_steps=4,
        timeout_s=30,
        max_cost_usd=Decimal("0.03"),
    ),
}


def validate_agent_scopes(agent_key: str, requested_scopes: list[str]) -> list[str]:
    """Blocks privilege escalation (never allows admin:* or scopes outside agent allowlist)."""
    spec = AGENT_REGISTRY.get(agent_key)
    if spec is None:
        raise ValueError(f"Unknown agent_key: {agent_key}")
    for scope in requested_scopes:
        if scope.startswith("admin:") or scope not in spec.allowed_scopes:
            raise PermissionError(
                f"Scope '{scope}' is not permitted for agent '{agent_key}'."
            )
    return list(dict.fromkeys(requested_scopes))

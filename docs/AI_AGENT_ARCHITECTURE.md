# Multi-Agent AI Architecture

> **Runtime:** LangGraph state-machine orchestrator (`services/ai-orchestrator`)  
> **Checkpointer:** PostgreSQL (`ai` schema)  
> **Hard Boundary:** Zero direct database access. Every financial read/write routes through scoped MCP tools and backend authorization.

---

## 1. Orchestration Topology

```mermaid
flowchart TD
    User["Authenticated User Message"] --> Gateway["services/api/app/ai_gateway\nAuth + Rate Limit + Scope Check"]
    Gateway --> Sup["Supervisor Agent\n(Router Only — Zero Financial Tools)"]

    Sup --> FA["Finance Analyst\n(Read-Only)"]
    Sup --> BP["Budget Planner\n(Read + Draft Proposals)"]
    Sup --> TA["Transaction Assistant\n(Search + Prepare Drafts)"]
    Sup --> SM["Subscription Manager\n(Read + Upcoming Renewals)"]
    Sup --> SG["Savings & Goals Agent\n(Read + Simulations)"]
    Sup --> RG["Report Generator\n(Monthly/FY Async Job Trigger)"]

    FA --> IntMCP["Private Internal Finance MCP"]
    BP --> IntMCP
    TA --> IntMCP
    SM --> IntMCP
    SG --> IntMCP
    RG --> IntMCP

    TA -.->|"Mutations only"| Approval["Human Approval Service\n(9-State, SHA-256 Action Hash)"]
    BP -.->|"Apply budget only"| Approval

    Sup -.->|"Explicitly enabled & allowed"| ExtMCP["External MCP Gateway\n(Untrusted Data Sanitizer)"]

    IntMCP --> Audit["ai.tool_invocations + security.audit_events"]
    ExtMCP --> Audit
```

---

## 2. Agent Specifications

| Agent Key | Purpose | Allowed Tools (Exact Allowlist) | Required Scopes | Max Steps | Timeout | Max Cost / Run |
| :--- | :--- | :--- | :--- | :-: | :-: | :-: |
| `supervisor` | Classify intent, delegate structured tasks, synthesize verified responses | **None** (delegation edges only) | `ai:conversations:write` | `6` | `45s` | `$0.05` |
| `finance_analyst` | Cash flow, category spending, period comparisons (**strictly read-only**) | `finance.get_summary`, `finance.get_category_spending`, `finance.compare_periods`, `finance.get_budget_status` | `finance:summary:read`, `finance:budgets:read` | `5` | `30s` | `$0.04` |
| `budget_planner` | Analyze budget utilization & prepare draft proposals | `finance.get_budget_status`, `finance.get_category_spending` *(no apply tool)* | `finance:budgets:read`, `finance:budgets:draft` | `5` | `30s` | `$0.04` |
| `transaction_assistant` | Search transactions & prepare create/update/reverse **drafts for approval** | `transactions.search`, `transactions.get_details`, `transactions.prepare_create`, `transactions.prepare_update`, `transactions.prepare_reverse` | `finance:transactions:search`, `finance:transactions:read:selected`, `finance:transactions:draft` | `6` | `35s` | `$0.05` |
| `subscription_manager` | List subscriptions, upcoming renewals, cost comparisons | `subscriptions.list`, `subscriptions.get_upcoming`, `transactions.search` | `finance:subscriptions:read`, `finance:transactions:search` | `4` | `25s` | `$0.03` |
| `savings_goals_agent` | Track goals & run deterministic simulations | `goals.get_progress`, `finance.get_summary` | `finance:goals:read`, `finance:summary:read` | `4` | `25s` | `$0.03` |
| `report_generator` | Dispatch async monthly/FY report generation | `reports.generate_monthly`, `finance.compare_periods` | `finance:reports:read`, `finance:exports:request` | `4` | `30s` | `$0.03` |

All agent definitions are versioned in `ai.agent_definition_versions` and manageable by `SUPER_ADMIN` (enable/disable, kill-switch, token/cost caps). **Modifying prompts or configs never bypasses backend authorization scopes.**

---

## 3. Structured Inter-Agent Messaging (`AgentTaskEnvelope v1`)

Agents never receive the full database or entire raw conversation history. Delegation passes a strictly validated Pydantic envelope:

```json
{
  "envelope_version": "1.0",
  "execution_id": "uuid",
  "task_id": "uuid",
  "source_agent": "supervisor",
  "target_agent": "finance_analyst",
  "task_type": "COMPARE_SPENDING_PERIODS",
  "payload": {
    "base_period": "2026-11",
    "compare_period": "2026-12",
    "currency": "INR"
  },
  "output_schema_id": "PeriodComparisonSummary.v1",
  "expires_at": "2026-12-26T00:25:00Z"
}
```

---

## 4. Execution Safety & Reliability

- **Explicit State Machine:** `QUEUED -> RUNNING -> WAITING_APPROVAL -> COMPLETED | FAILED | CANCELLED | TIMED_OUT`.
- **Durable Checkpointing:** Persisted in PostgreSQL after every node transition so workers recover cleanly from crashes.
- **No Unverified Claims:** The UI displays structured tool-result cards sourced from `ai.tool_invocations` rather than trusting an agent's natural-language assertion that an action succeeded.
- **Zero Partial Financial Writes:** Read tools cannot mutate state; write tools (`prepare_*`) only emit `PROPOSED` approval records. Ledger mutations happen exclusively inside `services/approvals` after human approval.
- **Hard Execution Limits:** Global max concurrent tasks per user, max tool calls per execution (`12`), max wall-clock time (`90s`), per-user daily token/cost budget, and cooperative cancellation endpoint.
- **LLM Provider Abstraction:** `LLMProvider` interface supports primary/fallback providers with circuit breakers. If all providers are unavailable, the core finance application continues working unaffected.

---

## 5. Isolated AI Memory & Privacy

Memory is separated into three explicit types in `ai.ai_memories`:

1. **`CONVERSATION`:** Short rolling summary of prior turns for the current thread only.
2. **`PREFERENCE`:** User-stated preferences (e.g., preferred currency display, report cadence).
3. **`DERIVED_INSIGHT`:** TTL-bound non-sensitive analytical notes.

**Strict Rules:**
- **Never** dump all raw financial transactions into vector memory.
- **Never** store bank passwords, UPI PINs, OTPs, or OAuth tokens in memory.
- Memory is **never** used for authorization decisions.
- Users can inspect, delete, and manage expiration of every memory entry via `/api/v1/ai/memory`.
- Every memory read is user-isolated via RLS and logged for traceability.

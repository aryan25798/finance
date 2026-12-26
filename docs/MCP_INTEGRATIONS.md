# MCP Integrations Architecture

> **SDK:** Official Python MCP SDK  
> **Core Principle:** Internal business-level tools only; external servers are strictly untrusted and isolated.

---

## 1. Private Internal Finance MCP (`services/finance-mcp`)

The internal MCP server runs on a **private internal network** (never publicly exposed) and authenticates requests with short-lived, execution-scoped service JWTs containing `{user_id, execution_id, agent_key, granted_scopes}`.

It calls restricted `services/api` internal application endpoints and holds **zero database credentials**.

### 1.1 Approved Business-Level Tool Catalog

| Tool Name | Risk Level | Required Scope | Behavior |
| :--- | :--- | :--- | :--- |
| `finance.get_summary` | `READ_ONLY` | `finance:summary:read` | Bounded period balance, income, expense, net savings |
| `finance.get_category_spending` | `READ_ONLY` | `finance:summary:read` | Category aggregates for date range |
| `finance.compare_periods` | `READ_ONLY` | `finance:summary:read` | Deterministic two-period comparison |
| `finance.get_budget_status` | `READ_ONLY` | `finance:budgets:read` | Utilization percentages & threshold alerts |
| `transactions.search` | `READ_ONLY` | `finance:transactions:search` | Bounded keyset-paginated search (max 30 rows/call) |
| `transactions.get_details` | `READ_ONLY` | `finance:transactions:read:selected` | Single transaction details & splits |
| `transactions.prepare_create` | `HIGH_MUTATION` | `finance:transactions:draft` | Emits `PENDING_APPROVAL` proposal + SHA-256 `action_hash` (**no DB write**) |
| `transactions.prepare_update` | `HIGH_MUTATION` | `finance:transactions:draft` | Emits `PENDING_APPROVAL` proposal with `target_version` |
| `transactions.prepare_reverse` | `HIGH_MUTATION` | `finance:transactions:draft` | Emits `PENDING_APPROVAL` reversal proposal |
| `subscriptions.list` | `READ_ONLY` | `finance:subscriptions:read` | Paginated active subscriptions |
| `subscriptions.get_upcoming` | `READ_ONLY` | `finance:subscriptions:read` | Upcoming renewals inside bounded window |
| `goals.get_progress` | `READ_ONLY` | `finance:goals:read` | Savings goal balances & completion projections |
| `reports.generate_monthly` | `LOW_IMPACT_DRAFT` | `finance:exports:request` | Queues bounded monthly summary job (`job_id`) |

### 1.2 Explicitly Forbidden Capabilities

The internal Finance MCP server **must never expose**:
- Arbitrary SQL execution or raw table reads
- Database administration commands
- Unrestricted CRUD or bulk deletion
- Filesystem access or arbitrary shell execution
- Any `admin:*` or cross-user lookup operations

---

## 2. External MCP Integration Gateway (`services/external-mcp-gateway`)

A separately deployed, egress-controlled gateway handling approved external MCP servers (Calendar, Email, Document Storage, Currency-Rate Providers, approved automations).

### 2.1 Security Controls

1. **Per-User Connections:** Each user connects independently via OAuth 2.0 PKCE. Connection state lives in `integrations.mcp_connections`.
2. **Credential Isolation:** OAuth access/refresh tokens are encrypted in KMS/Secrets Manager; PostgreSQL stores only `kms_secret_ref`. **Zero bearer tokens are ever forwarded between MCP servers or back to LLMs.**
3. **Server & Tool Allowlists:** Only `SUPER_ADMIN`-approved servers (`trust_status = 'APPROVED'`) can be connected. Newly discovered tools enter `PENDING` status and are **never auto-enabled** for agents.
4. **Schema & Description Pinning:** On approval, `SHA256(tool_name || description || canonical_input_schema)` is stored in `integrations.mcp_server_tools.schema_sha256`. Any runtime mismatch auto-suspends the tool and raises a `security_events` alert (mitigates MCP tool poisoning / rug pulls).
5. **SSRF & Network Egress Guards:**
   - HTTPS-only allowlisted hostnames
   - Pre-connect DNS resolution check blocking loopback (`127.0.0.0/8`, `::1`), RFC1918 private ranges, link-local (`169.254.169.254`), and metadata endpoints
   - HTTP redirects disabled by default
   - Strict connection/read timeouts & response-size caps
6. **Untrusted Response Handling:** All external MCP outputs are schema-validated, sanitized, size-capped, and wrapped as untrusted data blocks before entering agent context so instructions embedded in external emails/docs cannot hijack tool execution.
7. **Revocation & Expiry:** Users or `SUPER_ADMIN` can revoke any connection immediately; expired tokens transition the connection to `EXPIRED` cleanly without crashing core finance flows.
8. **Circuit Breakers & Graceful Degradation:** Per-server failure thresholds trip circuits fast so unavailable external servers never stall API requests or AI loops.
9. **Audit Logging:** Every external invocation records `server_id`, `tool_name`, `user_id`, `execution_id`, `args_hash`, `result_status`, and `duration_ms` (never raw secrets or unnecessary payload contents).

---

## 3. Super Admin Governance

Through `/api/v1/admin/mcp/*`, the `SUPER_ADMIN` can:
- Approve, suspend, or reject external MCP servers.
- Approve, re-approve after schema drift, or disable individual tools.
- Classify tool risk levels (`READ_ONLY`, `LOW_IMPACT_DRAFT`, `MEDIUM_MUTATION`, `HIGH_MUTATION`).
- Inspect connection failures and invocation audit logs.
- Immediately revoke compromised user connections or OAuth grants.

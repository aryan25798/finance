# API Contracts

> **Base Prefix:** `/api/v1/`  
> **Schema Source of Truth:** FastAPI OpenAPI 3.1 -> generated TypeScript types in `packages/shared-types`

---

## 1. Common Conventions

### 1.1 Standard Headers

| Header | Direction | Purpose |
| :--- | :--- | :--- |
| `Authorization` | Request | `Bearer <jwt>` (or `HttpOnly` session cookie + `X-CSRF-Token` on web) |
| `X-Request-ID` | Both | Correlation ID (generated if absent, echoed in every response & log) |
| `Idempotency-Key` | Request | Mandatory UUID on financial writes, reversals, approvals, exports |
| `If-Match` | Request | Optional optimistic concurrency ETag/version check (`"v3"`) |
| `X-Admin-Reason` | Request | Required on sensitive `/api/v1/admin/*` inspections/corrections |
| `X-RateLimit-*` | Response | Remaining quota and reset window |

### 1.2 Structured Error Envelope

```json
{
  "error": {
    "code": "APPROVAL_HASH_MISMATCH",
    "message": "The requested action parameters changed after approval and must be re-approved.",
    "request_id": "req_01J...",
    "details": {}
  }
}
```

Never return stack traces, SQL errors, internal table names, or secrets in error payloads.

---

## 2. Opaque Cursor Pagination Contract

All growing collections use **server-side keyset cursor pagination**:

```http
GET /api/v1/transactions?limit=30&cursor=eyJ2IjoxLC...
```

```json
{
  "items": [],
  "next_cursor": "opaque_hmac_signed_base64url_string",
  "has_more": true,
  "limit": 30
}
```

### Cursor Integrity Rules

1. **Payload:** `{v, uid, qhash, sort, k: [sort_val, tie_breaker_id]}` encoded as Base64URL and signed with HMAC-SHA256.
2. **Ownership Binding:** Rejects cursors whose `uid` does not match the authenticated user (`403/400`).
3. **Query Binding:** Rejects cursors reused with different filter/sort parameters (`qhash` mismatch -> `400`).
4. **Deterministic Tie-Breaker:** Every `ORDER BY` ends with `, id DESC` (or `ASC`) to guarantee zero duplicates or skipped rows across pages.
5. **Hard Server Limits:**

| Collection | Default `limit` | Max `limit` |
| :--- | :--- | :--- |
| Transactions | `30` | `100` |
| AI Conversations | `25` | `50` |
| AI Messages (upward scroll) | `30` | `100` |
| Audit Logs / Security Events | `50` | `100` |
| Admin Users / Transactions / Executions | `30` | `100` |
| Notifications / Jobs | `25` | `100` |

---

## 3. User-Facing Endpoint Catalog (`/api/v1/*`)

### 3.1 Auth & Sessions
- `GET /auth/me` — Current profile, default currency, FY config, active scopes.
- `GET /auth/sessions` — Active device sessions.
- `POST /auth/sessions/{session_id}/revoke` — Revoke specific session.
- `POST /auth/step-up/verify` — Verify MFA/biometric step-up challenge for sensitive actions.

### 3.2 Dashboard & Analytics
- `GET /dashboard/summary?period=monthly&date=2026-12&currency=INR` — Total balance, income, expense (transfers excluded), net savings, freshness metadata.
- `GET /dashboard/spending-by-category?from=&to=` — Category breakdown.
- `GET /dashboard/cash-flow?granularity=monthly&fy=2026-27` — Income vs expense series.
- `GET /dashboard/upcoming?days=30` — Upcoming bills, EMIs, and subscription renewals.

### 3.3 Accounts
- `GET /accounts` — Paginated/filtered accounts with balances.
- `POST /accounts` — Create account (`Idempotency-Key` required).
- `PATCH /accounts/{account_id}` — Update metadata (optimistic `version`).
- `POST /accounts/{account_id}/archive` — Archive account (non-destructive).
- `POST /accounts/{account_id}/reconcile` — Reconcile balance with audit record.

### 3.4 Transactions & Imports
- `GET /transactions?limit=30&cursor=&account_id=&category_id=&txn_type=&from=&to=&q=&sort=` — Keyset-paginated search/filter.
- `GET /transactions/{id}` — Details including splits, ledger entries, attachments.
- `POST /transactions` — Create income, expense, transfer pair, refund, or adjustment (`Idempotency-Key` required).
- `PATCH /transactions/{id}` — Update allowed fields (`version` check, creates audit entry).
- `POST /transactions/{id}/reverse` — Immutable reversal entry (`Idempotency-Key` required).
- `POST /transactions/{id}/attachments/upload-url` — Presigned private object storage upload URL.
- `POST /transactions/imports` — Create CSV/XLSX statement import job (`202 Accepted` + `job_id`).
- `GET /transactions/imports/{import_id}` — Import status & row errors (paginated).

### 3.5 Categories, Merchants, Budgets, Goals, Subscriptions, Loans
- `GET/POST/PATCH /categories`, `GET/POST/PATCH /merchants`
- `GET/POST/PATCH /budgets`, `GET /budgets/{id}/utilization`
- `GET/POST/PATCH /goals`, `POST /goals/{id}/contributions`, `POST /goals/{id}/simulate`
- `GET/POST/PATCH /subscriptions`, `GET /subscriptions/upcoming`
- `GET/POST/PATCH /loans`, `GET /loans/{id}/schedule`
- `GET /credit-cards/{account_id}/cycles`

### 3.6 Reports, Exports & Background Jobs
- `POST /reports/exports` — Dispatch async CSV/XLSX/PDF export (`202 Accepted` + `job_id`).
- `GET /reports/financial-year?fy=2026-27` — Indian FY summary.
- `GET /jobs?limit=25&cursor=` — Paginated user background jobs.
- `GET /jobs/{job_id}` — Progress, attempt count, error summary, presigned download URL when ready.
- `POST /jobs/{job_id}/cancel` — Request cooperative cancellation.

### 3.7 AI Workspace, Approvals, Memory & MCP
- `GET /ai/conversations?limit=25&cursor=` — Incremental conversation list (no messages embedded).
- `POST /ai/conversations` — Start conversation.
- `GET /ai/conversations/{id}/messages?limit=30&cursor=` — Latest messages first; upward scroll fetches older pages.
- `POST /ai/conversations/{id}/runs` — Submit prompt -> returns `execution_id` + SSE stream URL.
- `GET /ai/executions/{execution_id}` — Durable execution state & tool invocation audit summaries.
- `POST /ai/executions/{execution_id}/cancel` — Stop running execution.
- `GET /ai/permissions` / `PATCH /ai/permissions` — User-level agent enablement & scopes.
- `GET /ai/memory?limit=30&cursor=` / `DELETE /ai/memory/{id}` — User review & deletion of AI memory.
- `GET /approvals?status=PENDING_APPROVAL&limit=30&cursor=` — Approval center queue.
- `POST /approvals/{id}/decision` — `{decision: "APPROVE" | "REJECT", expected_action_hash, step_up_token?}`.
- `GET /integrations/mcp/servers` — Approved external MCP catalog.
- `GET /integrations/mcp/connections` / `POST /integrations/mcp/connections/oauth/start` / `POST /integrations/mcp/connections/{id}/revoke`.

### 3.8 User Data Lifecycle
- `POST /account/deletion-request` — Initiates `ACTIVE -> DELETION_REQUESTED` lifecycle (step-up required).
- `GET /account/deletion-status` — Current lifecycle state, retention disclosures, scheduled purge date.

---

## 4. Super Admin Endpoint Catalog (`/api/v1/admin/*`)

All endpoints require `SUPER_ADMIN` principal + explicit `admin:*` scope + MFA session. Sensitive mutations require step-up reauth and `X-Admin-Reason`.

| # | Console Module | Base Routes |
| :- | :--- | :--- |
| 1 | Overview | `GET /admin/overview` |
| 2 | User Management | `GET /admin/users`, `GET /admin/users/{id}`, `POST /admin/users/{id}/suspend`, `.../reactivate`, `.../revoke-sessions`, `.../initiate-deletion`, `.../export` |
| 3 | Financial Data | `GET /admin/finance/accounts`, `GET /admin/finance/summary` *(requires reason + writes `admin_access_logs`)* |
| 4 | Transaction Management | `GET /admin/transactions`, `POST /admin/transactions/{id}/correct`, `POST /admin/transactions/{id}/reverse` |
| 5 | AI Management | `GET/PATCH /admin/ai/agents`, `GET/PATCH /admin/ai/policies`, `GET /admin/ai/usage` |
| 6 | Agent Executions | `GET /admin/ai/executions`, `POST /admin/ai/executions/{id}/terminate` |
| 7 | MCP Management | `GET /admin/mcp/servers`, `POST /admin/mcp/servers/{id}/approve`, `POST /admin/mcp/tools/{id}/toggle`, `POST /admin/mcp/connections/{id}/revoke` |
| 8 | Permissions & Policies | `GET/POST/PATCH /admin/policies` |
| 9 | Approval Management | `GET /admin/approvals` *(read-only oversight; admin cannot approve user's action)* |
| 10 | Security Events | `GET /admin/security-events` |
| 11 | Audit Logs | `GET /admin/audit-logs`, `GET /admin/access-logs`, `POST /admin/audit-logs/verify-chain` |
| 12 | Background Jobs | `GET /admin/jobs`, `POST /admin/jobs/{id}/retry`, `POST /admin/jobs/{id}/cancel` |
| 13 | Database Health | `GET /admin/health/database` *(no secrets/DSN exposed)* |
| 14 | Platform Monitoring | `GET /admin/monitoring/metrics` |
| 15 | Backups & Recovery | `GET /admin/backups`, `POST /admin/backups/verify` |
| 16 | System Configuration | `GET/PATCH /admin/settings`, `GET/PATCH /admin/feature-flags`, `POST /admin/break-glass/start`, `POST /admin/break-glass/{id}/end` |
| + | Data Integrity & Lifecycle | `GET /admin/integrity/overview`, `GET /admin/integrity/orphans`, `POST /admin/integrity/scan`, `POST /admin/integrity/orphans/{id}/quarantine`, `POST /admin/integrity/orphans/{id}/resolve` |

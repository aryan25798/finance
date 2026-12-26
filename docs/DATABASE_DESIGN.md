# Database Design

> **Engine:** PostgreSQL 16 (Managed, PgBouncer transaction pooling)  
> **ORM & Migrations:** SQLAlchemy 2.x + Alembic (versioned, backward-compatible)  
> **Default Currency:** `INR` (ISO-4217, configurable per account/user)

---

## 1. Logical Schemas

The database is partitioned into **6 logical schemas** to enforce least-privilege access, clear ownership, and maintainability:

| Schema | Purpose | Direct Access Roles |
| :--- | :--- | :--- |
| `finance` | Core authoritative financial records & double-entry ledger | `app_user_role` (RLS), `app_admin_role` (audited) |
| `finance_reporting` | Materialized/pre-aggregated summaries & export metadata | `app_user_role` (RLS), `readonly_analytics_role` |
| `ai` | Conversations, messages, agents, executions, memory | `app_user_role` (RLS), `ai_runtime_role` (restricted) |
| `security` | Roles, policies, approvals, append-only audits, break-glass | `security_role`, `app_admin_role` (append/read) |
| `integrations` | MCP servers, pinned tools, per-user connections, OAuth refs | `app_user_role` (RLS), `mcp_gateway_role` |
| `system` | Background jobs, notifications, flags, lifecycle/orphan tracking | `worker_role`, `app_admin_role` |

---

## 2. Database Roles & Privilege Separation

Never expose `service_role` or database superuser credentials to clients, LLMs, or MCP servers.

| Role | Capabilities |
| :--- | :--- |
| `migration_role` | Used **only** during CI/CD Alembic migrations; never in running services. |
| `app_user_role` | `SELECT/INSERT/UPDATE/DELETE` on RLS-protected tables; `NOBYPASSRLS`. Cannot touch `security.audit_events` updates/deletes. |
| `app_admin_role` | Privileged read/controlled write for `/api/v1/admin/*`; `NOBYPASSRLS` except explicitly audited SECURITY DEFINER views/functions. |
| `ai_runtime_role` | Scoped **only** to `ai` schema (conversations, checkpoints, execution state). **Zero privileges on `finance` schema.** |
| `mcp_gateway_role` | Scoped **only** to `integrations` schema. Zero access to `finance` or `security`. |
| `worker_role` | Scoped to `system.background_jobs`, lifecycle scans, reporting refreshes, and scheduled reminders. |
| `readonly_analytics_role` | Read-only access to `finance_reporting` aggregates. |

### Transaction-Local Session Context

Every authenticated API request executes inside a transaction that sets:

```sql
SELECT set_config('app.current_user_id', :verified_user_id::text, true);
SELECT set_config('app.current_principal', :principal_type, true); -- 'USER' | 'SUPER_ADMIN'
SELECT set_config('app.request_id', :request_id, true);
```

Because `is_local = true` (`SET LOCAL`), context automatically clears on commit/rollback and never leaks across pooled PgBouncer connections.

---

## 3. Financial Arithmetic & Ledger Invariants

1. **Exact Decimal Arithmetic:** Every monetary column uses `NUMERIC(19, 4)`. Floating-point types (`FLOAT`, `DOUBLE PRECISION`, `REAL`) are **strictly forbidden** for money.
2. **Explicit Currency:** Every monetary row includes `currency CHAR(3) NOT NULL DEFAULT 'INR'` validated against ISO-4217. Cross-currency conversions store the source amount, target amount, FX rate (`NUMERIC(19, 8)`), and rate timestamp.
3. **Transfer Exclusion:** Transfers between a user's own accounts are recorded with `txn_type = 'TRANSFER'` and linked via `transfer_pair_id`. Dashboard income/expense queries strictly exclude `TRANSFER` rows.
4. **Double-Entry Ledger (`finance.ledger_entries`):** Every posted financial transaction generates balanced debit/credit entries sharing a `journal_id` such that `SUM(amount) = 0` per journal and currency.
5. **Immutable History & Reversals:** Posted transactions cannot be hard-deleted. Corrections create a reversal entry (`txn_type = 'REVERSAL'`, referencing `reverses_transaction_id`) and, when needed, a replacement entry.
6. **Optimistic Concurrency:** Mutable tables include `version BIGINT NOT NULL DEFAULT 1`. Updates assert `WHERE id = :id AND version = :expected_version` and increment `version`.
7. **Idempotency:** Write endpoints require an `Idempotency-Key` stored in `security.idempotency_keys` with `(user_id, key, request_hash, response_snapshot, expires_at)` to prevent duplicate financial writes on retries.
8. **Composite Ownership FKs:** Child tables use composite foreign keys (e.g., `FOREIGN KEY (user_id, account_id) REFERENCES finance.accounts (user_id, id)`) so cross-user references are physically impossible at the database layer.

---

## 4. Schema Table Inventory

### 4.1 `finance` Schema

| Table | Key Columns & Notes |
| :--- | :--- |
| `user_profiles` | `id (UUID PK)`, `auth_subject (UNIQUE)`, `display_name`, `email`, `default_currency CHAR(3)`, `fy_start_month SMALLINT DEFAULT 4`, `lifecycle_status`, `version` |
| `accounts` | `id`, `user_id`, `name`, `account_type (BANK/CASH/WALLET/CREDIT_CARD/SAVINGS/OTHER)`, `currency`, `institution_name`, `is_archived`, `version`, `UNIQUE (user_id, id)` |
| `account_balances` | `account_id PK`, `user_id`, `current_balance NUMERIC(19,4)`, `available_balance NUMERIC(19,4)`, `reconciled_balance NUMERIC(19,4)`, `last_reconciled_at`, `updated_at`, `version` |
| `categories` | `id`, `user_id (NULL for global defaults)`, `parent_id`, `name`, `kind (INCOME/EXPENSE/TRANSFER)`, `icon`, `is_archived`, `UNIQUE (user_id, id)` |
| `merchants` | `id`, `user_id`, `name`, `normalized_name`, `default_category_id` |
| `transactions` | `id`, `user_id`, `account_id`, `category_id`, `merchant_id`, `txn_type (INCOME/EXPENSE/TRANSFER/REFUND/ADJUSTMENT/REVERSAL)`, `amount NUMERIC(19,4)`, `currency`, `txn_date DATE`, `posted_at TIMESTAMPTZ`, `transfer_pair_id`, `reverses_transaction_id`, `status (PENDING/POSTED/REVERSED)`, `notes`, `search_vector TSVECTOR`, `version`, `UNIQUE (user_id, id)` |
| `ledger_entries` | `id`, `user_id`, `journal_id`, `account_id`, `transaction_id`, `entry_side (DEBIT/CREDIT)`, `amount NUMERIC(19,4)`, `currency`, `created_at` (append-only) |
| `transaction_splits` | `id`, `user_id`, `transaction_id`, `category_id`, `amount NUMERIC(19,4)`, `notes` (`SUM(splits) == parent amount` validated in TX) |
| `budgets` | `id`, `user_id`, `name`, `period_type (WEEKLY/MONTHLY/CUSTOM)`, `period_start DATE`, `period_end DATE`, `currency`, `total_limit NUMERIC(19,4)`, `rollover_enabled`, `version` |
| `budget_categories` | `id`, `user_id`, `budget_id`, `category_id`, `limit_amount NUMERIC(19,4)`, `rollover_amount NUMERIC(19,4)`, `alert_threshold_pct SMALLINT` |
| `recurring_rules` | `id`, `user_id`, `account_id`, `category_id`, `merchant_id`, `txn_type`, `amount NUMERIC(19,4)`, `currency`, `frequency`, `next_run_date DATE`, `is_active` |
| `subscriptions` | `id`, `user_id`, `recurring_rule_id`, `name`, `billing_cycle`, `amount NUMERIC(19,4)`, `currency`, `next_renewal_date DATE`, `status (ACTIVE/PAUSED/CANCELLED)` |
| `savings_goals` | `id`, `user_id`, `name`, `target_amount NUMERIC(19,4)`, `current_amount NUMERIC(19,4)`, `currency`, `target_date DATE`, `status`, `version` |
| `goal_contributions` | `id`, `user_id`, `goal_id`, `transaction_id (nullable)`, `amount NUMERIC(19,4)`, `contributed_at TIMESTAMPTZ` |
| `loans` | `id`, `user_id`, `account_id`, `lender_name`, `principal NUMERIC(19,4)`, `interest_rate NUMERIC(7,4)`, `tenure_months`, `emi_amount NUMERIC(19,4)`, `start_date`, `status`, `version` |
| `loan_emi_schedules` | `id`, `user_id`, `loan_id`, `installment_no`, `due_date`, `principal_part`, `interest_part`, `status (UPCOMING/PAID/OVERDUE)`, `transaction_id` |
| `credit_card_cycles` | `id`, `user_id`, `account_id`, `statement_date`, `due_date`, `statement_balance`, `minimum_due`, `paid_amount`, `status` |
| `reminders` | `id`, `user_id`, `resource_type`, `resource_id`, `remind_at TIMESTAMPTZ`, `channel`, `status` |
| `attachments` | `id`, `user_id`, `transaction_id (nullable)`, `storage_key (UNIQUE)`, `mime_type`, `byte_size`, `sha256`, `scan_status`, `created_at` |
| `statement_imports` | `id`, `user_id`, `account_id`, `storage_key`, `status`, `total_rows`, `processed_rows`, `failed_rows`, `created_at` |
| `statement_import_rows` | `id`, `user_id`, `import_id`, `row_index`, `raw_payload JSONB`, `parsed_hash`, `status (PENDING/IMPORTED/DUPLICATE/ERROR)`, `transaction_id`, `error_message` |

### 4.2 `finance_reporting` Schema

| Table | Purpose |
| :--- | :--- |
| `monthly_account_summaries` | `(user_id, account_id, year, month, currency)` pre-aggregated income, expense, net, closing balance |
| `monthly_category_summaries` | `(user_id, category_id, year, month, currency)` pre-aggregated totals & counts |
| `financial_year_summaries` | `(user_id, fy_label, currency)` e.g. `FY2026-27` (Apr 1 – Mar 31) totals & savings rate |
| `report_exports` | `id`, `user_id`, `job_id`, `report_type`, `format (CSV/XLSX/PDF)`, `storage_key`, `expires_at`, `status` |

### 4.3 `ai` Schema

| Table | Purpose |
| :--- | :--- |
| `conversations` | `id`, `user_id`, `title`, `status`, `last_message_at TIMESTAMPTZ`, `message_count`, `created_at` |
| `messages` | `id`, `user_id`, `conversation_id`, `role (USER/ASSISTANT/SYSTEM/TOOL)`, `content`, `execution_id`, `token_count`, `created_at` |
| `agent_definitions` | `id`, `agent_key UNIQUE`, `display_name`, `description`, `is_enabled`, `active_version_id` |
| `agent_definition_versions` | `id`, `agent_id`, `version`, `allowed_tools TEXT[]`, `allowed_scopes TEXT[]`, `model_policy JSONB`, `limits JSONB`, `created_by`, `created_at` |
| `agent_executions` | `id`, `user_id`, `conversation_id`, `status`, `current_node`, `checkpoint_ref`, `tool_calls_count`, `tokens_used`, `cost_usd NUMERIC(10,6)`, `started_at`, `completed_at`, `error_code` |
| `agent_tasks` | `id`, `user_id`, `execution_id`, `source_agent`, `target_agent`, `task_type`, `envelope_version`, `payload_json`, `status`, `expires_at`, `output_json` |
| `tool_registry` | `id`, `tool_name UNIQUE`, `source (INTERNAL_MCP/EXTERNAL_MCP)`, `risk_level`, `input_schema JSONB`, `schema_sha256`, `is_approved`, `is_enabled` |
| `tool_invocations` | `id`, `user_id`, `execution_id`, `task_id`, `agent_key`, `tool_name`, `args_hash`, `result_status`, `duration_ms`, `created_at` |
| `ai_memories` | `id`, `user_id`, `memory_type (CONVERSATION/PREFERENCE/DERIVED_INSIGHT)`, `content`, `source_ref`, `expires_at`, `last_accessed_at`, `created_at` |
| `ai_user_permissions` | `user_id`, `agent_key`, `is_enabled`, `granted_scopes TEXT[]`, `updated_at` |

### 4.4 `security` Schema

| Table | Purpose |
| :--- | :--- |
| `principal_roles` | `user_id`, `principal_type (USER/SUPER_ADMIN)`, `assigned_by`, `assigned_at`, `is_active` (single-admin unique partial index on `SUPER_ADMIN` where `is_active = true`) |
| `permission_policies` | `id`, `subject_type`, `subject_id`, `scope`, `effect (ALLOW/DENY)`, `conditions JSONB`, `version` |
| `approval_requests` | `id`, `user_id`, `execution_id`, `action_name`, `target_resource_type`, `target_resource_id`, `target_version`, `parameters_json`, `action_hash CHAR(64)`, `risk_level`, `status` (9 states), `expires_at`, `idempotency_key`, `created_at` |
| `approval_events` | `id`, `approval_id`, `user_id`, `from_status`, `to_status`, `actor_id`, `reason`, `step_up_verified`, `created_at` (append-only) |
| `audit_events` | `id`, `actor_id`, `actor_type`, `target_user_id`, `action`, `resource_type`, `resource_id`, `reason`, `request_id`, `before_ref`, `after_ref`, `outcome`, `incident_id`, `prev_hash CHAR(64)`, `row_hash CHAR(64)`, `created_at` (**append-only, UPDATE/DELETE revoked**) |
| `admin_access_logs` | `id`, `admin_id`, `target_user_id`, `data_category`, `access_reason`, `request_id`, `session_id`, `operation`, `created_at` (append-only) |
| `break_glass_sessions` | `id`, `admin_id`, `incident_id`, `reason`, `granted_scopes TEXT[]`, `started_at`, `expires_at`, `ended_at`, `review_status`, `reviewed_at` |
| `idempotency_keys` | `(user_id, key) PK`, `request_hash`, `status`, `status_code`, `response_body JSONB`, `expires_at` |
| `security_events` | `id`, `user_id (nullable)`, `event_type`, `severity`, `source_ip_hash`, `details JSONB`, `created_at` |
| `user_sessions_mirror` | `session_id PK`, `user_id`, `device_label`, `is_revoked`, `revoked_at`, `expires_at`, `last_seen_at` |

### 4.5 `integrations` Schema

| Table | Purpose |
| :--- | :--- |
| `mcp_servers` | `id`, `server_key UNIQUE`, `display_name`, `server_type (INTERNAL/EXTERNAL)`, `base_url`, `trust_status (PENDING/APPROVED/SUSPENDED/REJECTED)`, `approved_by`, `approved_at` |
| `mcp_server_tools` | `id`, `server_id`, `tool_name`, `input_schema JSONB`, `description`, `schema_sha256`, `risk_level`, `approval_status`, `is_enabled` |
| `mcp_connections` | `id`, `user_id`, `server_id`, `status (CONNECTED/EXPIRED/REVOKED/ERROR)`, `granted_scopes TEXT[]`, `last_sync_at`, `revoked_at` |
| `mcp_tool_permissions` | `(connection_id, tool_name) PK`, `user_id`, `is_allowed`, `require_approval` |
| `oauth_credential_refs` | `id`, `user_id`, `connection_id`, `kms_secret_ref` (**never raw tokens**), `expires_at`, `token_version`, `updated_at` |

### 4.6 `system` Schema

| Table | Purpose |
| :--- | :--- |
| `background_jobs` | `id`, `user_id (NULL for system jobs)`, `job_type`, `status`, `progress_pct SMALLINT`, `attempt_count`, `max_attempts`, `idempotency_key`, `error_summary`, `result_ref`, `created_at`, `completed_at` |
| `notifications` | `id`, `user_id`, `kind`, `title`, `body`, `resource_type`, `resource_id`, `is_read`, `created_at` |
| `feature_flags` | `key PK`, `is_enabled`, `rollout_rules JSONB`, `updated_by`, `updated_at` |
| `global_settings` | `key PK`, `value JSONB`, `is_sensitive`, `updated_by`, `updated_at` |
| `data_lifecycle_requests` | `id`, `user_id`, `state (DELETION_REQUESTED/DELETION_PENDING/DELETING/DELETED)`, `requested_at`, `scheduled_purge_at`, `completed_at`, `retention_summary JSONB` |
| `orphan_scan_runs` | `id`, `scanner_type`, `status`, `scanned_count`, `findings_count`, `started_at`, `completed_at` |
| `orphan_findings` | `id`, `scan_run_id`, `resource_type`, `resource_ref`, `reason`, `status (DETECTED/QUARANTINED/VERIFIED/RESOLVED/IGNORED)`, `quarantined_at`, `resolved_at` |
| `integrity_check_runs` | `id`, `check_name`, `status`, `violations_count`, `summary JSONB`, `started_at`, `completed_at` |

---

## 5. Row Level Security (RLS) Strategy

RLS is enabled (`ALTER TABLE ... ENABLE ROW LEVEL SECURITY; ALTER TABLE ... FORCE ROW LEVEL SECURITY;`) on **every** user-accessible table across `finance`, `finance_reporting`, `ai`, `integrations`, `security.approval_*`, `security.idempotency_keys`, and `system.notifications` / `system.background_jobs`.

Explicit separate policies are created for every command:

```sql
CREATE POLICY transactions_select_own ON finance.transactions
  FOR SELECT TO app_user_role
  USING (user_id = current_setting('app.current_user_id', true)::uuid);

CREATE POLICY transactions_insert_own ON finance.transactions
  FOR INSERT TO app_user_role
  WITH CHECK (user_id = current_setting('app.current_user_id', true)::uuid);

CREATE POLICY transactions_update_own ON finance.transactions
  FOR UPDATE TO app_user_role
  USING (user_id = current_setting('app.current_user_id', true)::uuid)
  WITH CHECK (user_id = current_setting('app.current_user_id', true)::uuid);

CREATE POLICY transactions_delete_deny ON finance.transactions
  FOR DELETE TO app_user_role
  USING (false); -- Posted financial transactions are reversed, never deleted.
```

---

## 6. Indexing & Keyset Pagination Plan

Indexes match actual query patterns; avoid speculative over-indexing on write-heavy tables:

| Table | Index | Supports |
| :--- | :--- | :--- |
| `finance.transactions` | `(user_id, txn_date DESC, id DESC)` | Keyset pagination of transaction feed |
| `finance.transactions` | `(user_id, account_id, txn_date DESC, id DESC)` | Account ledger drill-down |
| `finance.transactions` | `(user_id, category_id, txn_date DESC, id DESC)` | Category-filtered pagination |
| `finance.transactions` | `(user_id, txn_type, txn_date DESC)` | Dashboard income/expense exclusion of `TRANSFER` |
| `finance.transactions` | `GIN (search_vector)` + `pg_trgm` on `notes` | Debounced server-side search |
| `ai.conversations` | `(user_id, last_message_at DESC, id DESC)` | Incremental conversation sidebar |
| `ai.messages` | `(user_id, conversation_id, created_at DESC, id DESC)` | Upward message pagination |
| `ai.agent_executions` | `(user_id, status, started_at DESC, id DESC)` | Execution monitoring & admin view |
| `security.approval_requests` | `(user_id, status, created_at DESC, id DESC)` | Approval center queue |
| `security.audit_events` | `(created_at DESC, id DESC)` & `(target_user_id, created_at DESC)` | Admin audit pagination |
| `integrations.mcp_connections` | `(user_id, status)` | Active MCP lookup |

All critical queries will be validated with `EXPLAIN (ANALYZE, BUFFERS)` against realistic seeded datasets during Phases 2, 3, and 9.

---

## 7. Data Lifecycle & Migration Strategy

1. **Deletion Lifecycle:** `ACTIVE -> DELETION_REQUESTED -> DELETION_PENDING -> DELETING -> DELETED`.
   - Immediate: revoke sessions, revoke OAuth/MCP grants, cancel eligible jobs, invalidate pending approvals, block new writes.
   - Eligible purge: AI memory, eligible conversation content, expired exports, cached keys, unretained attachments.
   - Statutory retention: financial records required under applicable law (e.g., tax/audit retention in India) are moved to restricted retention state with documented reason and expiration policy.
2. **Orphan Prevention:** Composite FKs protect in-database references. Scheduled idempotent workers scan object storage (`attachments`, `report_exports`, `statement_imports`), stale jobs, and expired approvals using a **DETECTED -> QUARANTINED -> VERIFIED -> RESOLVED** workflow (never blind deletion on a single scan failure).
3. **Non-Destructive Migrations:** Alembic uses expand-and-contract patterns (add nullable -> backfill in batches -> add constraint `NOT VALID` -> `VALIDATE CONSTRAINT` -> switch code -> drop old column in later release).
4. **Backups & PITR:** Automated daily snapshots + continuous WAL archiving (PITR) stored encrypted in a separate account/region, with quarterly automated restore drills.

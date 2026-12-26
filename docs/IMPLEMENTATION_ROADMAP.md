# Implementation Roadmap

> **Methodology:** Independently verifiable phases (Phase 0–10). Do **not** advance to the next phase until the current phase's implementation, tests, security checks, and documentation are verified.

---

## Phase 0 — Repository Audit & Architecture Documentation *(Complete)*

- [x] Inspect workspace & local toolchain (confirmed greenfield; documented gaps & risks)
- [x] Author all 9 required architecture documents in `docs/`
  - `ARCHITECTURE.md`
  - `DATABASE_DESIGN.md`
  - `SECURITY_ARCHITECTURE.md`
  - `API_CONTRACTS.md`
  - `AI_AGENT_ARCHITECTURE.md`
  - `MCP_INTEGRATIONS.md`
  - `PERFORMANCE_STRATEGY.md`
  - `DEPLOYMENT.md`
  - `IMPLEMENTATION_ROADMAP.md`
- **No application code or destructive changes performed.**

---

## Phase 1 — Foundation

- Initialize Git repo with strict `.gitignore` and `gitleaks` config.
- Scaffold monorepo structure (`apps/mobile-web`, `apps/admin-web`, `packages/*`, `services/*`, `infra/docker/`).
- Set up environment config templates (`.env.example`) and Pydantic settings validation.
- Set up Python `services/api` (FastAPI, SQLAlchemy 2.x, Alembic, structured JSON logging with redaction, OTel hooks, request IDs, global error envelope).
- Configure `docker-compose.yml` for PostgreSQL 16, Redis, API, and Worker (or connect to managed dev instances).
- Create initial Alembic migration establishing the **6 logical schemas**, DB roles, `finance.user_profiles`, `security.principal_roles`, `security.audit_events` (append-only hash chain), `security.idempotency_keys`, and `FORCE ROW LEVEL SECURITY`.
- Implement abstract `IdentityProvider` + Supabase Auth JWKS verification + `SUPER_ADMIN` bootstrap CLI.
- **Exit Gate:** Migrations run cleanly up/down; RLS isolation tests pass on real PostgreSQL; `/health/live` & `/health/ready` pass; CI lint/typecheck/unit tests green.

---

## Phase 2 — Core Finance Platform

- Implement Accounts, Balances, Categories, Merchants, Double-Entry Ledger (`finance.ledger_entries`), Transactions (income/expense/transfer/refund/adjustment/reversal/splits), Budgets, Subscriptions & Recurring Rules, Savings Goals (+ simulations), Loans/EMIs, Credit Card Cycles, Attachments, Statement Imports (async job foundation).
- Implement Indian Financial Year (`Apr 1 – Mar 31`) and default `INR` arithmetic (`Decimal` / `NUMERIC(19,4)` only).
- Implement Dashboard APIs backed strictly by persisted PostgreSQL aggregates.
- **Exit Gate:** Deterministic unit + integration tests for double-entry balancing, transfer exclusion, reversals, optimistic concurrency, idempotency, and cross-user isolation all pass.

---

## Phase 3 — Performance & Responsive UI

- Implement HMAC-signed opaque cursor pagination across all list endpoints with hard server caps.
- Implement `pg_trgm` / `TSVECTOR` search + Redis user-isolated caching with write invalidation.
- Build shared `packages/ui-kit`, `packages/api-client`, `packages/shared-validation`, `packages/finance-core`.
- Build responsive `apps/mobile-web` (Web + Android): Dashboard, Accounts, Transactions (virtualized), Budgets, Goals, Subscriptions, Reports, Quick Entry, Android biometric lock & camera receipt scan, offline drafts, full loading/empty/error/retry states.
- Validate key queries with `EXPLAIN (ANALYZE, BUFFERS)`.
- **Exit Gate:** Bounded-query tests pass; pagination produces zero duplicates/gaps; responsive Web & Android layouts verified with zero horizontal overflow or nested scroll conflicts.

---

## Phase 4 — AI Foundation

- Implement `services/ai-orchestrator` (LangGraph + Postgres checkpointer) and `services/api/app/ai_gateway`.
- Build LLM provider abstraction with circuit breakers & graceful degradation.
- Implement Conversations & Messages APIs with upward cursor pagination and scroll-position preservation in the UI.
- Register all 7 agents (`supervisor` + 6 specialists) with versioned definitions, `AgentTaskEnvelope v1`, execution limits, cancellation, and `ai.tool_invocations` audit trail.
- **Exit Gate:** Multi-agent routing, checkpoint recovery, timeout/cancellation, and graceful degradation tests pass when LLM provider is unavailable.

---

## Phase 5 — MCP Infrastructure

- Build `services/finance-mcp` (official Python MCP SDK) with the 13 approved business-level tools and zero direct SQL access.
- Build `services/external-mcp-gateway` with per-user OAuth 2.0 PKCE, KMS credential refs, schema SHA-256 pinning, SSRF egress guards, and untrusted-response sanitization.
- Build user UI for managing MCP connections & revocation.
- **Exit Gate:** MCP contract tests, schema-drift auto-suspension test, and SSRF protection tests pass.

---

## Phase 6 — Authorization, Human Approval & Super Admin Core

- Implement least-privilege RBAC/ABAC policy engine (`services/api/app/security/policy.py`).
- Implement 9-state Human Approval Service (`PROPOSED` → `PENDING_APPROVAL` → `APPROVED` → `EXECUTING` → `COMPLETED/FAILED/REJECTED/EXPIRED/INVALIDATED`) with canonical SHA-256 `action_hash` and 10-step execution verification.
- Build Approval Center UI (Web & Android) with clear impact preview and step-up auth.
- Build isolated **`apps/admin-web`** (all 16 navigation modules + `Data Integrity & Lifecycle`), `/api/v1/admin/*` APIs, Break-Glass Emergency Access workflow, and Data Lifecycle (`ACTIVE → DELETION_REQUESTED → DELETION_PENDING → DELETING → DELETED`) + idempotent orphan-detection & cleanup workers.
- **Exit Gate:** All 15 mandatory Super Admin security tests, approval tamper/replay tests, deletion lifecycle tests, and orphan-detection tests pass.

---

## Phase 7 — Advanced AI Capabilities & Memory

- Connect AI agents end-to-end to Internal Finance MCP + Human Approval flows (read-only analysis, budget proposals, transaction drafts, subscription insights, savings simulations, async monthly/FY report generation).
- Implement isolated AI Memory subsystem (`CONVERSATION`, `PREFERENCE`, `DERIVED_INSIGHT`) with user review, deletion, TTL, and access audit.
- **Exit Gate:** End-to-end tests verify agents never mutate ledgers directly and never leak cross-user memory.

---

## Phase 8 — Security Hardening

- Execute full `tests/security/` suite (BOLA, RLS, SQLi, prompt injection via receipts/emails/MCP, SSRF, approval replay, token/secret leakage).
- Run `pip-audit`, `npm audit`, `gitleaks`, and SAST checks.
- Fix all critical and high-severity findings; document residual risks.

---

## Phase 9 — Load & Reliability Testing

- Seed staging PostgreSQL with realistic multi-tier datasets (100 / 5,000 / 50,000+ txns per user, 500+ message chats).
- Execute all 10 `k6`/`Locust` load scenarios; capture `p50`/`p95`/`p99`, throughput, error rate, CPU/RAM, DB latency, cache hit ratio, queue depth, and failed jobs.
- Tune indexes, queries, pool sizing, and worker concurrency; add regression tests.

---

## Phase 10 — Production Release

- Complete staging verification, backup restore drill, OpenTelemetry + Sentry dashboards, alert routing, incident response runbook, and independent security review.
- Execute production migrations, Super Admin bootstrap, deploy Web + API + Workers + AI + MCP, and build signed Android `.aab` via Expo EAS.
- Monitor post-launch metrics and error budgets.

---

## Decisions Needed Before Starting Phase 1

1. **Local Database / Redis Environment:** Will you install Docker Desktop locally for Postgres 16 + Redis, or provide a managed Supabase/PostgreSQL + Redis dev instance?
2. **Workspace Path:** Proceed in `e:\Industry Grade projects\New folder` (quoting all paths) or move to a space-free folder (recommended before native Android Gradle builds)?
3. **Defaults Confirmation:** Confirm `INR` as default currency, Indian Financial Year (`Apr 1 – Mar 31`), and Supabase Auth as the identity provider.

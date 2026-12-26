# System Architecture

> **Status:** Phase 0 — Baseline Architecture (Greenfield)  
> **Last Updated:** 2026-12-26  
> **Workspace:** `e:\Industry Grade projects\New folder`

---

## 1. Phase 0 Repository Audit

### 1.1 Existing Workspace Contents

The workspace was audited read-only before authoring any design artifacts:

| Path | Type | Purpose | Notes |
| :--- | :--- | :--- | :--- |
| `.agents/` | Directory | Agent skills (9 Higgsfield skills) | Installed via `npx skills add` |
| `skills-lock.json` | File | Skill lockfile (v2) | Non-application metadata |

**Audit Conclusion:** The repository is **greenfield**. There is no existing frontend framework, backend framework, database, migration history, authentication setup, routing layer, state management, test suite, or Git repository. No existing application code will be overwritten or discarded.

### 1.2 Local Toolchain Inventory

| Tool | Status | Version / Path | Notes |
| :--- | :--- | :--- | :--- |
| `git` | Installed | `2.52.0.windows.1` | Repo not yet initialized (`git init` scheduled for Phase 1) |
| `node` | Installed | `v24.13.0` | Ready for Expo / React Native Web / TypeScript tooling |
| `npm` | Installed | `11.6.2` | Default package manager unless `pnpm` is added |
| `python` | Installed | `3.14.2` | **Risk:** compiled wheels must be verified; CI/Docker targets Python `3.12`/`3.13` |
| `java` | Installed | `25.0.2 LTS` | Present on machine; Android SDK not installed |
| `docker` | Missing | — | Needed for local Postgres 16 + Redis + RLS tests (or use managed dev instances) |
| `psql` | Missing | — | PostgreSQL client not installed locally |
| `redis-cli` | Missing | — | Redis not installed locally |
| `adb` / Android SDK | Missing | `ANDROID_HOME` unset | Use Expo EAS Build for release `.aab`/`.apk` artifacts |
| `k6` / `locust` | Missing | — | Required before Phase 9 load testing |
| `uv` / `poetry` / `pnpm` | Missing | — | Standard `npm` + `venv`/`pip` work; `uv`/`pnpm` optional |

### 1.3 Pre-Implementation Risks & Mitigations

| # | Risk | Severity | Mitigation |
| :- | :--- | :--- | :--- |
| R1 | No local Docker / PostgreSQL / Redis | High | Confirm before Phase 1 whether to install Docker Desktop locally or connect to managed Supabase/PostgreSQL + Redis dev instances. Never fake RLS or `EXPLAIN ANALYZE` against SQLite. |
| R2 | Python `3.14.2` wheel compatibility | Medium | Pin production/CI Docker images to Python `3.12` (or `3.13` after full wheel check). Verify `asyncpg`, `psycopg`, `pydantic-core`, `cryptography`, and `langgraph` in Phase 1. |
| R3 | Missing local Android SDK | Medium | Use Expo EAS Build pipelines for signed Android release builds (`.aab`/`.apk`). Test real release artifacts, not only Expo Go previews. |
| R4 | Space in workspace path (`New folder`) | Medium | Quote all shell paths; consider moving the repo to a space-free path before running native Gradle/Android builds. |
| R5 | Uninitialized Git repository | Low | Initialize Git in Phase 1 with a strict `.gitignore`, pre-commit hooks, and `gitleaks` secret scanning before committing code. |

---

## 2. Target Architecture Overview

The platform is built as a **modular monolith backend** with cleanly isolated **runtime boundaries** (API, Workers, AI Orchestrator, Internal Finance MCP, External MCP Gateway) and **separate client applications** (User Web+Android, Super Admin Web). This avoids premature microservice sprawl while preserving independent horizontal scaling and strict security isolation.

```mermaid
flowchart TB
    subgraph Clients["Client Applications"]
        UserWeb["apps/mobile-web (Web)\nExpo Router + RN Web"]
        UserAndroid["apps/mobile-web (Android)\nReact Native + Biometrics + Camera"]
        AdminWeb["apps/admin-web (Isolated)\nSuper Admin Console (16 Modules)"]
    end

    subgraph Edge["Edge & Identity"]
        CDN["TLS / WAF / Rate Limiter / CDN"]
        Auth["Supabase Auth (OIDC / JWKS)\nSwappable Identity Provider"]
    end

    subgraph Backend["Backend Services (Python 3.12+ / FastAPI)"]
        API["services/api\nModular Monolith (/api/v1/*)"]
        Workers["services/workers\nCelery Workers & Beat Scheduler"]
        AI["services/ai-orchestrator\nLangGraph Multi-Agent Runtime"]
        IntMCP["services/finance-mcp\nPrivate Internal Finance MCP"]
        ExtMCP["services/external-mcp-gateway\nExternal MCP Proxy + SSRF Guard"]
    end

    subgraph Data["Data & Infrastructure"]
        PgBouncer["PgBouncer Connection Pool"]
        PG[("Managed PostgreSQL 16\n6 Schemas + RLS + Double-Entry Ledger")]
        Redis[("Redis\nCache, Broker, Rate Limits")]
        Storage[("Private Object Storage\nReceipts, Imports, Exports")]
        KMS["Secrets Manager / KMS\nOAuth Vault & Signing Keys"]
    end

    subgraph External["External Providers (Untrusted)"]
        LLM["LLM Provider APIs"]
        ExtServers["External MCP Servers\n(Calendar, Email, FX, Storage)"]
    end

    UserWeb --> CDN
    UserAndroid --> CDN
    AdminWeb --> CDN
    CDN --> API
    UserWeb -.-> Auth
    UserAndroid -.-> Auth
    AdminWeb -.-> Auth
    API --> Auth

    API --> PgBouncer --> PG
    API --> Redis
    API --> Storage
    API --> AI
    API --> Workers

    Workers --> PgBouncer
    Workers --> Redis
    Workers --> Storage

    AI --> PgBouncer
    AI --> LLM
    AI --> IntMCP
    AI --> ExtMCP

    IntMCP --> API
    ExtMCP --> KMS
    ExtMCP --> ExtServers
```

---

## 3. Repository Structure (Target)

```text
.
├── apps/
│   ├── mobile-web/              # Expo + React Native + React Native Web (User App)
│   └── admin-web/               # Separate Super Admin Web Console (16 modules)
├── packages/
│   ├── shared-types/            # OpenAPI-generated TS DTOs & enums
│   ├── shared-validation/       # Zod schemas shared across forms & API client
│   ├── api-client/              # Typed HTTP client, cursor pagination, retry/cancel
│   ├── finance-core/            # Decimal-safe formatting, INR/FY utilities, view math
│   └── ui-kit/                  # Accessible, responsive financial design system
├── services/
│   ├── api/                     # FastAPI modular monolith
│   │   ├── app/
│   │   │   ├── auth/            # JWKS verification, principal resolution, MFA/step-up
│   │   │   ├── finance/         # Accounts, ledger, transactions, budgets, goals, loans
│   │   │   ├── reporting/       # Dashboards, FY summaries, async export dispatch
│   │   │   ├── approvals/       # 9-state human approval service & action hashing
│   │   │   ├── ai_gateway/      # Conversations, messages, executions, memory API
│   │   │   ├── admin/           # SUPER_ADMIN routes, break-glass, corrections
│   │   │   ├── lifecycle/       # Deletion state machine, orphan scans, retention
│   │   │   ├── integrations/    # MCP server registry & connection management
│   │   │   ├── security/        # Policy engine (RBAC/ABAC), audit, idempotency
│   │   │   └── core/            # Config, logging, OTel, error envelope, DB/Redis
│   │   └── alembic/             # Non-destructive, versioned DB migrations
│   ├── workers/                 # Celery tasks & Beat schedules
│   ├── ai-orchestrator/         # LangGraph supervisor + 6 specialist agents
│   ├── finance-mcp/             # Private internal MCP server (official MCP SDK)
│   └── external-mcp-gateway/    # Isolated external MCP gateway & SSRF egress proxy
├── infra/
│   ├── docker/                  # Dockerfiles + docker-compose for dev/staging
│   ├── terraform/               # Managed Postgres, Redis, Storage, KMS, Alerts
│   └── ci/                      # GitHub Actions & EAS build configs
├── tests/
│   ├── load/                    # k6 / Locust scenarios
│   └── security/                # Cross-user isolation, prompt injection, SSRF tests
└── docs/                        # Phase 0–10 engineering documentation
```

---

## 4. Service Boundaries & Failure Isolation

| Boundary | Responsibility | Scaling Unit | Failure Impact on Core Finance |
| :--- | :--- | :--- | :--- |
| `apps/mobile-web` | User financial dashboard, CRUD, AI chat, Android camera/biometrics/offline drafts | CDN / App Store | N/A |
| `apps/admin-web` | Separate `SUPER_ADMIN` console; zero shared route bundle with user app | Isolated CDN origin | None |
| `services/api` | Authoritative business logic, authz, RLS context, ledger writes, pagination | Horizontal stateless pods | Core service |
| `services/workers` | Exports, CSV/XLSX imports, OCR, recurring entries, alerts, lifecycle cleanup | Queue-depth autoscaling | Async jobs delay; reads/writes continue |
| `services/ai-orchestrator` | Multi-agent planning, LangGraph checkpoints, tool dispatch | Independent worker pool | **None** — AI degrades gracefully |
| `services/finance-mcp` | Business-level MCP facade over restricted `services/api` endpoints | Private internal network | **None** — AI tools fail safely |
| `services/external-mcp-gateway` | Per-user external OAuth connections, SSRF-guarded egress, schema pinning | Isolated egress VPC/subnet | **None** — external tools disabled |

**Key Architectural Invariant:** Core financial operations (accounts, transactions, budgets, goals, subscriptions, dashboards) **never depend** on LLM providers or external MCP servers.

---

## 5. Super Administrator Boundary

The platform enforces a **single designated primary `SUPER_ADMIN` principal** with a dedicated security boundary:

- Provisioned solely via a controlled deployment bootstrap CLI (never public signup, never hardcoded credentials).
- Isolated UI (`apps/admin-web`) and isolated API namespace (`/api/v1/admin/*`) protected by `admin:*` scopes.
- Mandatory MFA, shortened session TTL, step-up reauthentication for sensitive operations, and mandatory reason capture for user financial record inspection or correction.
- Break-glass emergency workflow with auto-expiring TTL, incident tracking, and immutable audit trails.
- Cannot view plaintext passwords, OTPs, UPI PINs, refresh tokens, or private encryption keys, and cannot bypass backend authorization or audit logging.

---

## 6. Data Lifecycle & Orphan Data Prevention

Every persistent entity belongs to an explicit ownership hierarchy anchored by `user_id` (or `system` classification for platform tables):

- **Database integrity:** Composite foreign keys (e.g., `(user_id, account_id)`) enforce ownership consistency at the storage engine level.
- **Controlled deletion lifecycle:** `ACTIVE -> DELETION_REQUESTED -> DELETION_PENDING -> DELETING -> DELETED`, preserving statutory financial retention rules while revoking sessions, OAuth grants, MCP connections, AI memory, and temporary files.
- **Quarantine-before-delete orphan scanning:** Scheduled idempotent workers detect orphaned object-storage blobs, stale jobs, expired exports, invalid references, and incomplete AI executions without ever silently deleting valid financial records.
- **Admin visibility:** Dedicated `Data Integrity & Lifecycle` console module in `apps/admin-web`.

---

## 7. Key Assumptions

1. **Default Currency & Fiscal Year:** `INR` (ISO-4217) is the default configurable currency; reporting supports both calendar year and Indian Financial Year (`April 1 – March 31`).
2. **Identity Provider:** Supabase Auth (OIDC/JWKS) is the default identity provider behind an abstract `IdentityProvider` interface so it can be replaced without rewriting domain logic.
3. **Database Hosting:** Managed PostgreSQL 16 with PgBouncer transaction pooling (direct connection reserved for migrations and advisory locks).
4. **No Fake Data:** All dashboard metrics, charts, balances, and admin stats are computed strictly from persisted PostgreSQL records.

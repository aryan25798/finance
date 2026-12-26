# Production Readiness Checklist

> **Platform:** FinLedger Personal Finance Platform  
> **Live Dev Project:** Supabase `personal-finance-dev` (`wycwovcfinqcrysubvuj`, `ap-south-1`) + Upstash Redis  
> **Status:** Engineering implementation Phases 0–10 **COMPLETE**. Operational pre-launch gates below **MUST** be executed before opening to real production users.

---

## 1. Verified Engineering Gates (Evidence-Backed)

- [x] **6 Logical PostgreSQL Schemas & Migrations (`0001`–`0005`):** `finance`, `finance_reporting`, `ai`, `security`, `integrations`, `system` applied live on Supabase.
- [x] **`FORCE ROW LEVEL SECURITY`:** Enabled on all user-owned and security/system tables (`0` Supabase Security Advisor lints).
- [x] **Financial Correctness:** `NUMERIC(19,4)` / exact Python `Decimal` arithmetic, double-entry `ledger_entries` (append-only trigger), atomic `TRANSFER` exclusion from dashboard income/expenses, splits validation, immutable reversals, optimistic concurrency `version`, `Idempotency-Key` replay & `409` conflict handling.
- [x] **Indian Defaults:** `INR` (ISO-4217) default currency, Indian Financial Year (`April 1 – March 31`), reducing-balance EMI schedules.
- [x] **Bounded Queries & Pagination:** HMAC-SHA256 signed opaque keyset cursors across transactions, conversations, and upward messages (`max=100` / `50` server-enforced); `EXPLAIN (ANALYZE, BUFFERS)` verified `Index Scan using idx_transactions_user_date_id`.
- [x] **Multi-Agent AI Foundation:** 7 least-privilege agents (`supervisor` has 0 financial tools), `AgentTaskEnvelope v1.0`, durable Postgres checkpoints, `CircuitBreaker` + safe fallback, isolated AI Memory with secret-pattern blocking and TTL.
- [x] **Internal & External MCP:** Private Finance MCP facade (13 business-level tools, zero SQL/shell/admin); External MCP Gateway SSRF guard, SHA-256 schema pinning drift detection, untrusted output wrapper.
- [x] **Authorization, Approval & Super Admin:** Server-side policy engine, 9-state Human Approval Service (canonical SHA-256 `action_hash`, anti-self-approval, tamper invalidation `409`, replay block `409`), single-admin DB partial unique index, mandatory MFA + `X-Admin-Reason` + append-only `admin_access_logs`, Break-Glass emergency workflow, Data Lifecycle deletion revocation, and idempotent orphan scanner with quarantine stage.
- [x] **Responsive Web/Android & Isolated Admin Console:** `apps/mobile-web` (Expo + RN + RN Web) builds 14 static routes cleanly; `apps/admin-web` isolated (16 modules + `Data Integrity & Lifecycle`). All 6 TypeScript workspaces pass `tsc --noEmit`.
- [x] **Automated Test Suite:** **31/31** passing pytest checks across Phases 1–9 (unit, live DB integration, security, and reliability).
- [x] **Graceful Degradation:** Verified core dashboard returns `200 OK` even when Redis is unreachable.
- [x] **CI & Containerization:** `.github/workflows/ci.yml` (`gitleaks`, `ruff`, `pytest`, `pip-audit`, `typecheck`, `export:web`, `npm audit`) and non-root `infra/docker/Dockerfile.api`.

---

## 2. Mandatory Pre-Launch Operational Gates (Pending — Do Not Skip)

- [ ] **Rotate dev credentials:** Rotate the Upstash Redis REST token and Supabase DB password (previously pasted in chat) and create isolated `staging` and `production` projects.
- [ ] **Co-located `k6` load testing:** Install `k6` and execute `tests/load/k6_scenarios.js` against a co-located staging deployment seeded with 100 / 5,000 / 50,000+ transactions per user. Verify `p50`/`p95`/`p99` SLOs under realistic concurrency.
- [ ] **Super Admin bootstrap & MFA:** Run `python -m app.admin.bootstrap --email <owner> --confirm-single-admin` with a unique owner account and mandatory TOTP/hardware security key MFA.
- [ ] **Signed Android release build:** Run `eas build --platform android --profile production` and test the signed `.aab`/`.apk` on real Android devices (including biometric lock and offline drafts).
- [ ] **Backup restoration drill:** Restore a production snapshot to an isolated DB and verify double-entry ledger balance checks + orphan scan pass.
- [ ] **Observability & Alerting:** Configure production OpenTelemetry collector, Sentry DSNs (with PII scrubbing), and pager/alert rules for 5xx rate, pool saturation, security denials, and Break-Glass activations.
- [ ] **Independent security review & dependency remediation:** Run third-party penetration test / review and remediate upstream transitive `npm audit` advisories.

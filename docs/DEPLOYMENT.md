# Deployment, Observability & Operations

> **Environments:** `development` → `staging` → `production`  
> **Rule:** Never use production credentials in development, and never commit `.env` files containing secrets.

---

## 1. Environment Matrix

| Component | Development | Staging | Production |
| :--- | :--- | :--- | :--- |
| PostgreSQL 16 | Docker Compose or Managed Dev | Managed Postgres (isolated) | Managed Postgres (HA + PITR + Read Replica) |
| Connection Pool | Direct / PgBouncer container | PgBouncer (transaction mode) | Managed PgBouncer |
| Redis | Docker Compose / Managed Dev | Managed Redis | Managed Redis (TLS + failover) |
| Identity Provider | Supabase Auth (dev project) | Supabase Auth (staging) | Supabase Auth (prod + enforced MFA) |
| Object Storage | Private local/S3-compatible bucket | Private S3/R2 bucket | Private encrypted S3/R2 + lifecycle TTL |
| Secrets | `.env` (gitignored, templated via `.env.example`) | Secrets Manager | KMS / Managed Secrets Manager (rotated) |
| Web Hosting | Local Expo / Admin dev servers | Preview/Staging CDN origins | Separate CDN origins (`app.*`, `admin.*`) |
| Android Builds | Expo dev client / EAS preview | EAS internal release track | EAS signed production `.aab` |

---

## 2. Container & Local Orchestration

`infra/docker/docker-compose.yml` (Phase 1) will define:
- `postgres` (`postgres:16-alpine` with initialization scripts for the 6 schemas & roles)
- `redis` (`redis:7-alpine`)
- `api` (Python `3.12-slim` FastAPI)
- `worker` & `beat` (Celery)
- `ai-orchestrator`
- `finance-mcp`
- `external-mcp-gateway`

> **Note:** During Phase 0 audit, Docker Desktop, PostgreSQL, and Redis were not installed on this workstation. Install Docker Desktop (or provision managed dev instances) before executing live integration/RLS tests in Phase 1.

---

## 3. Zero-Downtime Migrations & Rollback

1. Test every Alembic migration in CI against a fresh DB **and** a seeded copy of the previous schema version.
2. Enforce **expand-and-contract** for breaking changes (no dropping columns in the same release that stops reading them).
3. Run migrations using `migration_role` as a dedicated pre-deploy step before rolling API pods.
4. Rollback plan:
   - Application rollback: redeploy previous immutable container tag.
   - Database rollback: prefer forward-fix migration; use verified Alembic downgrade only when explicitly tested non-destructive, or PITR restore for catastrophic corruption.

---

## 4. Backups & Disaster Recovery

- Automated daily encrypted PostgreSQL snapshots + continuous WAL archiving (Point-in-Time Recovery).
- Backups stored in a separate cloud region/account with immutable retention locks.
- **Quarterly restore drill:** Restore latest backup to an isolated environment, run `integrity_check_runs` (double-entry ledger balance check + orphan scan), and record RTO/RPO.

---

## 5. Observability & Alerting

- **OpenTelemetry:** Distributed tracing across API → Postgres → Redis → Workers → AI Orchestrator → MCP servers with `request_id` propagation.
- **Sentry:** Unhandled exception capture for Web, Android, and Python services with PII/secret scrubbing enabled.
- **Structured JSON Logs:** Redacted logs aggregated centrally.
- **Alert Rules:**
  - Elevated 5xx error rate or `p95` latency breach
  - Database connection pool saturation (`> 80%`)
  - Celery queue depth spike or dead-letter jobs
  - Failed backup or restore drill overdue
  - Surge in `security_events` (RLS denials, repeated MFA failures, approval hash mismatches, MCP schema drift)
  - Break-glass session activated

---

## 6. Super Admin Initial Bootstrap Runbook

1. Deploy production infrastructure and run Alembic migrations.
2. Create the platform owner's individual account in Supabase Auth and enroll mandatory MFA (TOTP / hardware security key).
3. Run the one-time bootstrap CLI from a restricted bastion/CI job:
   ```bash
   python -m app.admin.bootstrap --email "<owner-email>" --confirm-single-admin
   ```
4. Verify `security.principal_roles` has exactly one active `SUPER_ADMIN` row and `security.audit_events` logged the bootstrap.
5. Disable/rotate the bootstrap environment token immediately.
6. Document out-of-band MFA recovery procedures in the owner's encrypted password vault.

---

## 7. CI/CD Pipelines (GitHub Actions + Expo EAS)

- **On PR:** Lint/typecheck (`ruff`, `mypy`, `tsc --noEmit`), unit tests, security tests (including cross-user isolation & `gitleaks`), dependency vulnerability scan (`pip-audit`, `npm audit`), migration dry-run.
- **On merge to `main`:** Build immutable Docker images, deploy to `staging`, run smoke + integration tests, manual approval gate for `production`.
- **Android Release:** Expo EAS Build pipeline producing signed release `.aab`/`.apk`, verified on real devices/emulators before Play Store rollout.

---

## 8. Production Readiness Checklist

- [ ] No unresolved critical or high-severity security findings
- [ ] Cross-user isolation & PostgreSQL `FORCE RLS` verified
- [ ] Double-entry financial correctness & reversal tests passing
- [ ] Approval action-hash tamper & replay protection verified
- [ ] Internal & External MCP authorization & SSRF tests passing
- [ ] Super Admin MFA, audit chain, break-glass & all 15 admin tests passing
- [ ] Data lifecycle deletion & orphan detection verified
- [ ] Backup restoration drill completed & documented
- [ ] Load tests (`k6`/`Locust`) passed against declared targets
- [ ] Monitoring, alerting, and rollback procedures live
- [ ] Independent security review completed

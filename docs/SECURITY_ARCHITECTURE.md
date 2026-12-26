# Security Architecture & Threat Model

> **Security Posture:** Zero-Trust, Defense-in-Depth, Least-Privilege  
> **Critical Rule:** Prompts, client UI checks, and LLM outputs are **never** security boundaries.

---

## 1. Threat Model (STRIDE + OWASP API + OWASP LLM)

| Threat Category | Concrete Attack Vector | Mitigations |
| :--- | :--- | :--- |
| **SQL Injection** | Crafted search/filter strings | Parameterized SQLAlchemy queries only; strict Pydantic/Zod allowlists for sort/filter fields; zero raw SQL from LLM/MCP. |
| **BOLA / Cross-User Access** | Manipulated UUIDs, cursors, or query params | Identity derived solely from verified JWT; HMAC-bound cursors; PostgreSQL `FORCE ROW LEVEL SECURITY`; composite `(user_id, account_id)` FKs. |
| **Privilege Escalation** | User sends `role: "SUPER_ADMIN"` or agent claims admin scope | Separate `principal_roles` table; single-admin partial unique index; `admin:*` namespace enforced exclusively server-side; immutable bootstrap only. |
| **Prompt Injection** | Malicious receipt OCR, email, or external MCP text instructs agent to exfiltrate data | Untrusted data tagged/delimited; tools enforce server-side scopes; Finance Analyst is read-only; mutating actions require SHA-256-hashed human approval. |
| **MCP Tool Poisoning** | External MCP server alters tool description/schema after approval | Schema & description SHA-256 pinning (`mcp_server_tools.schema_sha256`); drift auto-suspends tool until Super Admin re-approves. |
| **Token Theft / Session Hijack** | XSS or stolen mobile refresh token | Short-lived access JWTs (15 min); `HttpOnly`, `Secure`, `SameSite=Lax/Strict` cookies on web; OS Keystore/SecureStore + biometric lock on Android; session mirror revocation. |
| **OAuth Misuse / Token Forwarding** | Forwarding user Finance JWT to an external MCP server | Per-user OAuth 2.0 PKCE in `services/external-mcp-gateway`; KMS credential refs; zero bearer-token forwarding between servers. |
| **SSRF / Exfiltration** | Malicious MCP URL targeting `169.254.169.254` or internal RFC1918 hosts | Strict domain allowlist, DNS resolution validation blocking private/link-local/loopback CIDRs, outbound firewall egress rules, redirects disabled by default. |
| **Replay & Duplicate Writes** | Replaying a signed transaction or approval request | Mandatory `Idempotency-Key` with request hash; approval `action_hash` + `version` check + terminal state transition inside DB transaction. |
| **Approval Tampering** | Modifying amount/recipient after user clicked approve | Canonical SHA-256 `action_hash` computed over `{action, target_id, target_version, canonical_params}`; any mismatch transitions approval to `INVALIDATED`. |
| **DoS / Abuse** | Unbounded pagination, expensive search, LLM cost blow-up | Hard server-side page caps; Redis sliding-window rate limits; per-agent tool-call/token/time caps; circuit breakers. |
| **Malicious Documents** | Poisoned PDF/image/CSV upload | Private storage (no public execute), MIME/magic-byte verification, size caps, malware scan status, worker sandbox parsing. |

---

## 2. Authentication & Session Architecture

- **Identity Provider:** Supabase Auth (OIDC / RS256 or ES256 JWKS verification in `services/api/app/auth/`) behind an abstract `IdentityProvider` interface.
- **Web Clients (`apps/mobile-web`, `apps/admin-web`):** Short-lived tokens with `HttpOnly`, `Secure`, `SameSite` cookies + CSRF double-submit token for cookie-authenticated mutations.
- **Android Client:** OAuth 2.0 PKCE stored in Android Keystore via `expo-secure-store`; optional biometric app lock (`expo-local-authentication`).
- **Session Revocation:** `security.user_sessions_mirror` tracks active sessions so logout, user suspension, break-glass response, or deletion immediately invalidates access.
- **MFA:** Supported for standard users; **mandatory** (TOTP / WebAuthn security key) for `SUPER_ADMIN`.

---

## 3. Dedicated `SUPER_ADMIN` Security Boundary

1. **Single Primary Owner Policy:** A partial unique index on `security.principal_roles (principal_type) WHERE principal_type = 'SUPER_ADMIN' AND is_active = true` prevents unauthorized creation of extra Super Admins.
2. **Bootstrap Only:** Provisioned via an authenticated, one-time deployment CLI (`python -m app.admin.bootstrap`) requiring an environment-supplied bootstrap token. **Zero public signup, zero hardcoded passwords, zero shared credentials, zero backdoors.**
3. **Hardened Sessions:** Shorter privileged session TTL (e.g., 15 min idle / 2 hr max), mandatory MFA, login anomaly alerts, and step-up reauthentication for:
   - Financial record corrections or reversals
   - User suspension / deletion initiation
   - Agent/MCP policy or tool approval
   - Break-glass activation
   - Bulk data export or recovery triggers
4. **Controlled User Data Inspection:** Every access to another user's financial data writes an append-only `security.admin_access_logs` row with `admin_id`, `target_user_id`, `data_category`, `access_reason`, `request_id`, `session_id`, and `operation`.
5. **Absolute Redaction Boundary:** Even `SUPER_ADMIN` cannot view plaintext passwords, OTPs, UPI PINs, refresh tokens, OAuth secrets, or private encryption keys.

### 3.1 Break-Glass Emergency Access

1. Requires valid `SUPER_ADMIN` session + step-up MFA + non-empty `incident_id` and `reason`.
2. Creates a `security.security_events` alert and notifies the designated security contact.
3. Grants **time-boxed** (`expires_at`, e.g., 60 min max) scoped emergency access only — **never disables RLS or audit logging globally**.
4. Logs every action performed under the break-glass session.
5. Automatically expires at `expires_at` and marks `review_status = 'REQUIRED'` for mandatory post-incident review.

---

## 4. Least-Privilege Policy Engine (RBAC + ABAC + Capabilities)

Authorization executes exclusively server-side in `services/api/app/security/policy.py` using explicit scopes (no broad `*` wildcards):

### 4.1 Scope Namespaces

- **Finance (User / Scoped Agents):**
  - `finance:summary:read`, `finance:accounts:read`, `finance:transactions:search`, `finance:transactions:read:selected`
  - `finance:transactions:draft`, `finance:transactions:write` *(human/approved only)*
  - `finance:budgets:read`, `finance:budgets:draft`, `finance:budgets:apply` *(human/approved only)*
  - `finance:subscriptions:read`, `finance:goals:read`, `finance:reports:read`
  - `finance:exports:request`, `finance:exports:execute` *(human/approved only)*
- **AI & Memory:** `ai:conversations:read`, `ai:conversations:write`, `ai:memory:read`, `ai:memory:write`, `ai:memory:delete`
- **External MCP (Isolated Namespace):** `mcp:connections:read`, `mcp:connections:manage`, `mcp:external:<server_key>:<tool_name>`
- **Super Admin (Isolated Namespace):**
  - `admin:users:read`, `admin:users:manage`, `admin:users:suspend`
  - `admin:finance:read`, `admin:finance:manage`, `admin:transactions:correct`
  - `admin:ai:manage`, `admin:agents:manage`, `admin:mcp:manage`
  - `admin:permissions:manage`, `admin:audit:read`, `admin:system:manage`
  - `admin:backups:manage`, `admin:data:export`, `admin:data:delete`, `admin:integrity:manage`

**Deny-by-default rule:** AI agents and MCP servers can **never** hold any `admin:*` scope.

---

## 5. Human Approval System

### 5.1 Risk Classification

| Risk Level | Examples | Execution Policy |
| :--- | :--- | :--- |
| `READ_ONLY` | Dashboard summary, transaction search, budget status | Auto-allowed if scoped & authorized |
| `LOW_IMPACT_DRAFT` | Create draft proposal, simulation | Auto-allowed (no ledger mutation) |
| `MEDIUM_MUTATION` | Update category/notes, apply budget change | Explicit human approval required |
| `HIGH_MUTATION` | Create/update/reverse transaction, bulk export, external send | Explicit human approval + step-up reauth when configured |

### 5.2 Exact Approval State Machine

```text
PROPOSED -> PENDING_APPROVAL -> APPROVED -> EXECUTING -> COMPLETED
                            \-> REJECTED                \-> FAILED
                            \-> EXPIRED
                            \-> INVALIDATED
```

### 5.3 Canonical Action Hash & 10-Step Execution Verification

`action_hash = SHA256(canonical_json({user_id, action_name, target_resource_type, target_resource_id, target_version, parameters}))`

When the user approves and execution triggers:
1. Reauthenticate (step-up MFA/biometric) where required by risk level.
2. Verify authenticated user owns the approval request.
3. Verify approval has not expired (`now() < expires_at`).
4. Recompute and verify `action_hash` matches byte-for-byte.
5. Verify current user permissions still allow the action.
6. Revalidate target resource exists and is in an eligible state.
7. Verify optimistic concurrency `version == target_version`.
8. Execute inside a DB transaction using the stored `idempotency_key`.
9. Transition approval state to `COMPLETED` (or `FAILED`) and record `approval_events` + `audit_events`.
10. Notify the user with the confirmed backend outcome.

**Anti-self-approval:** The approving `actor_id` must be a verified human principal and never an agent execution or MCP service identity. Any parameter edit automatically transitions the prior approval to `INVALIDATED`.

---

## 6. Append-Only Audit & Secret Hygiene

- `security.audit_events` grants `INSERT` and `SELECT` only (`UPDATE`/`DELETE` revoked at DB role level). Each row computes `row_hash = SHA256(prev_hash || canonical_row_fields)` for tamper evidence.
- Structured JSON logs pass through an automated redaction filter stripping `Authorization`, `Cookie`, `password`, `token`, `otp`, `upi_pin`, `secret`, `api_key`, and bank credentials.
- **Never collect or store:** bank login passwords, UPI PINs, OTPs, CVVs, or plaintext provider secrets.

---

## 7. Security Test Matrix

Automated tests in `tests/security/` (run in CI on every PR):

1. Cross-user BOLA tests across every `/api/v1/*` resource and cursor token.
2. PostgreSQL RLS bypass verification using `app_user_role`.
3. SQL injection payloads against search, filter, sort, and cursor endpoints.
4. Prompt injection harness via malicious transaction notes, OCR text, and mocked external MCP payloads.
5. External MCP SSRF tests (`127.0.0.1`, `169.254.169.254`, `10.0.0.0/8`, redirects).
6. Approval replay, expired approval, cross-user approval, and parameter-tamper invalidation tests.
7. Secret-leakage checks across logs, API error payloads, and built web bundles.
8. **All 15 mandatory Super Admin tests** (ordinary user denial, self-promotion block, agent/MCP admin denial, single-admin enforcement, audit logging, step-up enforcement, suspension session revocation, deletion revocation, orphan detection, idempotent cleanup, safe cleanup failure handling, bounded admin pagination, immutable audit log, break-glass auto-expiry).

# Performance & Scalability Strategy

> **Important Note:** All metrics below are **design targets to be verified via automated load tests** (Phase 9). No traffic volume or latency claim is asserted as achieved until backed by measured `k6`/`Locust` evidence on realistic seeded datasets.

---

## 1. Target SLOs (To Be Verified in Phase 9)

| Endpoint / Flow | Target `p50` | Target `p95` | Target `p99` | Error Rate |
| :--- | :-: | :-: | :-: | :-: |
| `GET /api/v1/dashboard/summary` | `< 60ms` | `< 180ms` | `< 350ms` | `< 0.1%` |
| `GET /api/v1/transactions` (30 rows, deep cursor) | `< 50ms` | `< 150ms` | `< 300ms` | `< 0.1%` |
| `GET /api/v1/transactions?q=...` (search) | `< 80ms` | `< 250ms` | `< 450ms` | `< 0.1%` |
| `POST /api/v1/transactions` (ledger + idempotency) | `< 70ms` | `< 200ms` | `< 400ms` | `< 0.1%` |
| `GET /api/v1/ai/conversations` (25 rows) | `< 40ms` | `< 120ms` | `< 250ms` | `< 0.1%` |
| `GET /api/v1/ai/conversations/{id}/messages` (30 rows) | `< 45ms` | `< 140ms` | `< 280ms` | `< 0.1%` |
| Admin paginated tables (30–50 rows) | `< 90ms` | `< 300ms` | `< 600ms` | `< 0.2%` |

---

## 2. Bounded Queries & Keyset Pagination

- **Zero Unbounded Reads:** Every list endpoint requires pagination with hard server-side maximums (30 default, 100 max). CI automated tests assert no collection endpoint returns unbounded rows.
- **Keyset Over Offset:** High-volume tables (`transactions`, `messages`, `conversations`, `audit_events`, `agent_executions`, `admin_access_logs`) use indexed tuple comparisons `(sort_col, id) < (:cursor_val, :cursor_id)` rather than `OFFSET`, keeping deep page latency constant.
- **Projections:** List endpoints return lightweight summary DTOs (no nested splits, full notes, or attachments until detail fetch).

---

## 3. Search Performance

- `finance.transactions.search_vector` (`TSVECTOR` + `GIN`) for keyword search + `pg_trgm` trigram index for partial merchant/notes matching.
- Client debounces search input (`300ms`), aborts in-flight requests via `AbortController`, and caches query keys cleanly in TanStack Query.

---

## 4. Safe Caching (Redis)

| Cache Target | Key Format | TTL | Invalidation Trigger |
| :--- | :--- | :-: | :--- |
| Dashboard summary | `dash:{user_id}:{period}:{currency}` | `60s` | Transaction/account/budget write for `user_id` |
| Categories | `cats:{user_id}` | `5m` | Category mutation |
| User preferences | `prefs:{user_id}` | `5m` | Profile update |
| Static FX/reference | `ref:currencies` | `24h` | Scheduled refresh |

**Rules:**
- Every user cache key embeds `user_id` (zero cross-user leakage).
- Dashboard responses include `computed_at` freshness metadata.
- **Never** cache authorization decisions indefinitely, and **never** treat Redis as authoritative financial truth.

---

## 5. Connection Pooling & Backpressure

- **PgBouncer (transaction mode)** sits in front of PostgreSQL 16.
- SQLAlchemy async pool sized conservatively per worker pod (`pool_size=10`, `max_overflow=5`) to prevent connection exhaustion during horizontal scaling.
- `statement_timeout = '5s'` on `app_user_role` API queries to prevent runaway queries.
- Request concurrency caps, Redis sliding-window rate limits, and Celery queue depth backpressure protect availability during spikes.

---

## 6. Background Jobs for Heavy Operations

Moved off the synchronous HTTP request path into Celery workers:
- Large CSV/XLSX/PDF report exports
- Statement imports & duplicate detection
- Receipt OCR & classification
- Recurring transaction generation
- Long-running AI analysis & scheduled summaries
- Orphan scans, integrity checks, and user deletion lifecycle processing

---

## 7. Responsive Frontend Smoothness

- **Virtualization:** `@shopify/flash-list` on Android and `@tanstack/react-virtual` on Web for transaction feeds, audit tables, and long chat threads.
- **Chat History:** Open conversations load only the latest 30 messages. Scrolling upward prepends older pages while preserving exact scroll anchor position and stable message keys.
- **Native Scroll Behavior:** Unobtrusive native scrollbars with zero nested scroll conflicts, zero horizontal overflow, and sticky headers where appropriate.
- **Network & Render Efficiency:** Route-level code splitting, skeleton loaders sized to final geometry (preventing layout shift), `AbortController` cancellation, selective memoization where profiling shows value, and background refresh indicators that never present stale numbers as live.

---

## 8. Load Testing Plan (Phase 9)

Using `k6` (HTTP load) and/or `Locust` (stateful multi-step user journeys) against a staging database seeded with realistic distributions (small users: ~100 txns, medium: ~5,000 txns, heavy: ~50,000+ txns, long chats: 500+ messages):

1. Concurrent logins & JWT verification
2. Concurrent dashboard summary loads
3. Deep cursor pagination across large transaction histories
4. Concurrent debounced transaction searches
5. Opening & scrolling long AI conversations
6. Concurrent AI run dispatches (with provider mock latency + timeout fault injection)
7. Concurrent transaction creation & idempotency collisions
8. Async background report export bursts
9. External MCP connection activity & timeout simulation
10. Database connection saturation & recovery tests

**Captured Metrics:** `p50`, `p95`, `p99` latency, throughput (RPS), error rate, CPU/RAM, DB query latency (`EXPLAIN ANALYZE` + `pg_stat_statements`), cache hit ratio, Celery queue depth, and failed job count.

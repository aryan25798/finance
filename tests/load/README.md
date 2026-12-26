# Load & Reliability Testing

- **`k6_scenarios.js`** — 10-scenario load test matching `docs/PERFORMANCE_STRATEGY.md`. Run against a **seeded staging environment** once `k6` is installed:
  ```bash
  k6 run -e BASE_URL=https://staging-api.example.com -e BEARER_TOKEN=<jwt> tests/load/k6_scenarios.js
  ```
- **`benchmark_local.py`** — Executable Python async smoke benchmark measuring real `p50`/`p95`/`p99`, cache hit behavior, and deep cursor pagination integrity against live Supabase + Upstash.

> Do **not** claim production scalability limits until `k6_scenarios.js` has been executed against a scaled staging database with realistic multi-tier data (100 / 5,000 / 50,000+ transactions per user).

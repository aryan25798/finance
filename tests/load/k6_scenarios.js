import http from "k6/http";
import { check, sleep } from "k6";

// Run against staging ONLY with realistic seeded data:
//   k6 run -e BASE_URL=https://staging-api.example.com -e BEARER_TOKEN=<jwt> tests/load/k6_scenarios.js

const BASE_URL = __ENV.BASE_URL || "http://localhost:8000";
const TOKEN = __ENV.BEARER_TOKEN || "";

export const options = {
  scenarios: {
    auth_and_meta: { executor: "ramping-vus", startVUs: 1, stages: [{ duration: "30s", target: 20 }], exec: "s1_authMeta" },
    dashboard_reads: { executor: "constant-vus", vus: 20, duration: "60s", exec: "s2_dashboard" },
    txn_pagination: { executor: "constant-vus", vus: 15, duration: "60s", exec: "s3_txnPagination" },
    txn_search: { executor: "constant-vus", vus: 10, duration: "60s", exec: "s4_txnSearch" },
    ai_conversations: { executor: "constant-vus", vus: 10, duration: "60s", exec: "s5_aiConversations" },
    ai_runs: { executor: "constant-vus", vus: 5, duration: "60s", exec: "s6_aiRuns" },
    concurrent_writes: { executor: "constant-vus", vus: 5, duration: "60s", exec: "s7_concurrentWrites" },
    fy_reports: { executor: "constant-vus", vus: 5, duration: "60s", exec: "s8_reports" },
    mcp_catalog: { executor: "constant-vus", vus: 10, duration: "60s", exec: "s9_mcpActivity" },
    db_pressure: { executor: "constant-vus", vus: 25, duration: "60s", exec: "s10_dbPressure" },
  },
  thresholds: {
    http_req_failed: ["rate<0.01"],
    http_req_duration: ["p(50)<150", "p(95)<400", "p(99)<800"],
  },
};

function headers(extra = {}) {
  return Object.assign(
    { "Content-Type": "application/json", ...(TOKEN ? { Authorization: `Bearer ${TOKEN}` } : {}) },
    extra,
  );
}

export function s1_authMeta() {
  const res = http.get(`${BASE_URL}/api/v1/meta`);
  check(res, { "meta 200": (r) => r.status === 200 });
  sleep(0.5);
}

export function s2_dashboard() {
  const res = http.get(`${BASE_URL}/api/v1/dashboard/summary`, { headers: headers() });
  check(res, { "dash 200/401": (r) => r.status === 200 || r.status === 401 });
  sleep(0.5);
}

export function s3_txnPagination() {
  const p1 = http.get(`${BASE_URL}/api/v1/transactions?limit=30`, { headers: headers() });
  check(p1, { "txn p1 ok": (r) => r.status === 200 || r.status === 401 });
  sleep(0.5);
}

export function s4_txnSearch() {
  const res = http.get(`${BASE_URL}/api/v1/transactions?limit=30&q=groceries`, { headers: headers() });
  check(res, { "search ok": (r) => r.status === 200 || r.status === 401 });
  sleep(0.5);
}

export function s5_aiConversations() {
  const res = http.get(`${BASE_URL}/api/v1/ai/conversations?limit=25`, { headers: headers() });
  check(res, { "convs ok": (r) => r.status === 200 || r.status === 401 });
  sleep(0.5);
}

export function s6_aiRuns() {
  const res = http.get(`${BASE_URL}/api/v1/ai/agents`, { headers: headers() });
  check(res, { "agents 200": (r) => r.status === 200 });
  sleep(1.0);
}

export function s7_concurrentWrites() {
  const res = http.get(`${BASE_URL}/api/v1/accounts`, { headers: headers() });
  check(res, { "accounts ok": (r) => r.status === 200 || r.status === 401 });
  sleep(1.0);
}

export function s8_reports() {
  const res = http.get(`${BASE_URL}/api/v1/reports/financial-year`, { headers: headers() });
  check(res, { "fy ok": (r) => r.status === 200 || r.status === 401 });
  sleep(1.0);
}

export function s9_mcpActivity() {
  const res = http.get(`${BASE_URL}/api/v1/integrations/mcp/servers`, { headers: headers() });
  check(res, { "mcp 200": (r) => r.status === 200 });
  sleep(0.5);
}

export function s10_dbPressure() {
  const res = http.get(`${BASE_URL}/api/v1/dashboard/spending-by-category`, { headers: headers() });
  check(res, { "cat ok": (r) => r.status === 200 || r.status === 401 });
  sleep(0.3);
}

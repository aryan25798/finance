import { FinanceApiClient } from "@pfp/api-client";

export interface AdminNavItem {
  readonly id: string;
  readonly label: string;
  readonly route: string;
  readonly requiredScope: string;
}

/**
 * Isolated Super Admin navigation (16 core modules + Data Integrity & Lifecycle).
 * Never mounted or bundled into apps/mobile-web.
 */
export const ADMIN_NAVIGATION: readonly AdminNavItem[] = [
  { id: "overview", label: "Overview", route: "/admin/overview", requiredScope: "admin:system:manage" },
  { id: "users", label: "User Management", route: "/admin/users", requiredScope: "admin:users:read" },
  { id: "finance", label: "Financial Data", route: "/admin/finance", requiredScope: "admin:finance:read" },
  { id: "transactions", label: "Transaction Management", route: "/admin/transactions", requiredScope: "admin:transactions:correct" },
  { id: "ai", label: "AI Management", route: "/admin/ai", requiredScope: "admin:ai:manage" },
  { id: "executions", label: "Agent Executions", route: "/admin/ai/executions", requiredScope: "admin:agents:manage" },
  { id: "mcp", label: "MCP Management", route: "/admin/mcp", requiredScope: "admin:mcp:manage" },
  { id: "policies", label: "Permissions and Policies", route: "/admin/policies", requiredScope: "admin:permissions:manage" },
  { id: "approvals", label: "Approval Management", route: "/admin/approvals", requiredScope: "admin:audit:read" },
  { id: "security-events", label: "Security Events", route: "/admin/security-events", requiredScope: "admin:audit:read" },
  { id: "audit-logs", label: "Audit Logs", route: "/admin/audit-logs", requiredScope: "admin:audit:read" },
  { id: "jobs", label: "Background Jobs", route: "/admin/jobs", requiredScope: "admin:system:manage" },
  { id: "db-health", label: "Database Health", route: "/admin/health/database", requiredScope: "admin:system:manage" },
  { id: "monitoring", label: "Platform Monitoring", route: "/admin/monitoring", requiredScope: "admin:system:manage" },
  { id: "backups", label: "Backups and Recovery", route: "/admin/backups", requiredScope: "admin:backups:manage" },
  { id: "config", label: "System Configuration", route: "/admin/settings", requiredScope: "admin:system:manage" },
  { id: "integrity", label: "Data Integrity & Lifecycle", route: "/admin/integrity", requiredScope: "admin:integrity:manage" },
] as const;

export class SuperAdminApiClient {
  private readonly client: FinanceApiClient;

  constructor(baseUrl: string, getAccessToken: () => Promise<string | null>) {
    this.client = new FinanceApiClient({ baseUrl, getAccessToken });
  }

  inspectUserAccounts(targetUserId: string, reason: string, limit = 30): Promise<{ items: unknown[] }> {
    if (reason.trim().length < 3) {
      throw new Error("A documented access reason is required to inspect user financial data.");
    }
    const qs = new URLSearchParams({ target_user_id: targetUserId, limit: String(Math.min(limit, 100)) });
    return this.client.request(`/api/v1/admin/finance/accounts?${qs.toString()}`, {
      headers: { "X-Admin-Reason": reason.trim() },
    });
  }

  startBreakGlass(incidentId: string, reason: string, durationMinutes = 30): Promise<{ id: string; expires_at: string }> {
    return this.client.request("/api/v1/admin/break-glass/start", {
      method: "POST",
      body: JSON.stringify({ incident_id: incidentId, reason, duration_minutes: durationMinutes }),
    });
  }

  runOrphanScan(): Promise<{ scan_run_id: string; status: string; findings_count: number }> {
    return this.client.request("/api/v1/admin/integrity/scan", { method: "POST" });
  }
}

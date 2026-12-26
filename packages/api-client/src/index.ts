import type { ApiErrorEnvelope } from "@pfp/shared-types";

export class ApiClientError extends Error {
  public readonly status: number;
  public readonly code: string;
  public readonly requestId: string;
  public readonly details: Record<string, unknown>;

  constructor(status: number, envelope: ApiErrorEnvelope) {
    super(envelope.error.message);
    this.name = "ApiClientError";
    this.status = status;
    this.code = envelope.error.code;
    this.requestId = envelope.error.request_id;
    this.details = envelope.error.details;
  }
}

export interface ApiClientOptions {
  baseUrl: string;
  getAccessToken?: () => Promise<string | null>;
}

export class FinanceApiClient {
  private readonly baseUrl: string;
  private readonly getAccessToken?: () => Promise<string | null>;

  constructor(options: ApiClientOptions) {
    this.baseUrl = options.baseUrl.replace(/\/+$/, "");
    this.getAccessToken = options.getAccessToken;
  }

  async request<T>(
    path: string,
    init: RequestInit & { idempotencyKey?: string; requestId?: string } = {},
  ): Promise<T> {
    const headers = new Headers(init.headers);
    if (!headers.has("Content-Type") && init.body) {
      headers.set("Content-Type", "application/json");
    }
    if (init.idempotencyKey) {
      headers.set("Idempotency-Key", init.idempotencyKey);
    }
    if (init.requestId) {
      headers.set("X-Request-ID", init.requestId);
    }
    if (this.getAccessToken) {
      const token = await this.getAccessToken();
      if (token) {
        headers.set("Authorization", `Bearer ${token}`);
      }
    }

    const res = await fetch(`${this.baseUrl}${path}`, {
      ...init,
      headers,
    });

    if (!res.ok) {
      let envelope: ApiErrorEnvelope = {
        error: {
          code: "HTTP_ERROR",
          message: `Request failed with status ${res.status}`,
          request_id: res.headers.get("X-Request-ID") ?? "unknown",
          details: {},
        },
      };
      try {
        const parsed = (await res.json()) as Partial<ApiErrorEnvelope>;
        if (parsed.error && typeof parsed.error.code === "string") {
          envelope = parsed as ApiErrorEnvelope;
        }
      } catch {
        // Keep safe fallback envelope
      }
      throw new ApiClientError(res.status, envelope);
    }

    return (await res.json()) as T;
  }
}

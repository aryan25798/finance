import { FinanceApiClient } from "@pfp/api-client";
import { appEnv } from "./env";
import { supabase } from "./supabase";

export const apiClient = new FinanceApiClient({
  baseUrl: appEnv.apiUrl,
  getAccessToken: async () => {
    if (!supabase) return null;
    const { data } = await supabase.auth.getSession();
    return data.session?.access_token ?? null;
  },
});

export function makeIdempotencyKey(prefix: string): string {
  const rand = Math.random().toString(36).slice(2, 12);
  return `${prefix}-${Date.now()}-${rand}`;
}

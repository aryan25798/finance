export const appEnv = {
  apiUrl: (process.env.EXPO_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/+$/, ""),
  supabaseUrl: process.env.EXPO_PUBLIC_SUPABASE_URL ?? "",
  supabasePublishableKey: process.env.EXPO_PUBLIC_SUPABASE_PUBLISHABLE_KEY ?? "",
} as const;

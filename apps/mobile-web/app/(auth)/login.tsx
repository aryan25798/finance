import React, { useState } from "react";
import { Platform, Pressable, StyleSheet, Text, TextInput, View } from "react-native";
import { useRouter } from "expo-router";
import { z } from "zod";
import { designTokens } from "@pfp/ui-kit";
import { isSupabaseConfigured, supabase } from "../../src/lib/supabase";

const AuthSchema = z.object({
  email: z.string().email("Enter a valid email address"),
  password: z.string().min(8, "Password must be at least 8 characters"),
});

export default function LoginScreen() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [mode, setMode] = useState<"signin" | "signup">("signin");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const handleSubmit = async () => {
    setError(null);
    setNotice(null);
    const parsed = AuthSchema.safeParse({ email, password });
    if (!parsed.success) {
      setError(parsed.error.issues[0]?.message ?? "Invalid input");
      return;
    }
    if (!supabase) {
      setError("Supabase environment variables are not configured for this build.");
      return;
    }
    setBusy(true);
    try {
      const emailRedirectTo =
        Platform.OS === "web" && typeof window !== "undefined"
          ? `${window.location.origin}/login`
          : undefined;
      const result =
        mode === "signin"
          ? await supabase.auth.signInWithPassword(parsed.data)
          : await supabase.auth.signUp({
              ...parsed.data,
              options: emailRedirectTo ? { emailRedirectTo } : undefined,
            });
      if (result.error) {
        setError(result.error.message);
      } else if (mode === "signup" && !result.data.session) {
        setNotice("Account created. Check your email to confirm your address, then sign in.");
      } else {
        router.replace("/");
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <View style={styles.root}>
      <View style={styles.card}>
        <Text style={styles.brand}>FinLedger</Text>
        <Text style={styles.subtitle}>
          {mode === "signin" ? "Sign in to your account" : "Create a secure account"}
        </Text>
        {!isSupabaseConfigured ? (
          <Text style={styles.warn}>
            Configure EXPO_PUBLIC_SUPABASE_URL and EXPO_PUBLIC_SUPABASE_PUBLISHABLE_KEY to sign in.
          </Text>
        ) : null}
        <TextInput
          style={styles.input}
          placeholder="Email address"
          autoCapitalize="none"
          keyboardType="email-address"
          value={email}
          onChangeText={setEmail}
          accessibilityLabel="Email address"
        />
        <TextInput
          style={styles.input}
          placeholder="Password (min 8 chars)"
          secureTextEntry
          value={password}
          onChangeText={setPassword}
          accessibilityLabel="Password"
        />
        {error ? <Text style={styles.errorText}>{error}</Text> : null}
        {notice ? <Text style={styles.noticeText}>{notice}</Text> : null}
        <Pressable
          onPress={handleSubmit}
          disabled={busy}
          style={[styles.btn, busy && { opacity: 0.6 }]}
          accessibilityRole="button"
        >
          <Text style={styles.btnText}>
            {busy ? "Please wait..." : mode === "signin" ? "Sign in" : "Create account"}
          </Text>
        </Pressable>
        <Pressable
          onPress={() => setMode(mode === "signin" ? "signup" : "signin")}
          accessibilityRole="button"
        >
          <Text style={styles.switchText}>
            {mode === "signin"
              ? "Need an account? Sign up"
              : "Already have an account? Sign in"}
          </Text>
        </Pressable>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: {
    flex: 1,
    justifyContent: "center",
    alignItems: "center",
    backgroundColor: designTokens.colors.bg,
    padding: 20,
  },
  card: {
    width: "100%",
    maxWidth: 400,
    backgroundColor: designTokens.colors.surface,
    borderRadius: designTokens.radii.lg,
    borderWidth: 1,
    borderColor: designTokens.colors.border,
    padding: 24,
    gap: 12,
  },
  brand: { fontSize: 26, fontWeight: "700", color: designTokens.colors.accent },
  subtitle: { fontSize: 14, color: designTokens.colors.textSecondary, marginBottom: 4 },
  warn: { fontSize: 12, color: designTokens.colors.warning, backgroundColor: "#FEF3C7", padding: 8, borderRadius: 6 },
  input: {
    borderWidth: 1,
    borderColor: designTokens.colors.border,
    borderRadius: designTokens.radii.sm,
    paddingHorizontal: 12,
    paddingVertical: 11,
    fontSize: 14,
    color: designTokens.colors.textPrimary,
    backgroundColor: "#FFFFFF",
  },
  errorText: { color: designTokens.colors.expense, fontSize: 13 },
  noticeText: { color: designTokens.colors.income, fontSize: 13 },
  btn: {
    backgroundColor: designTokens.colors.accent,
    paddingVertical: 12,
    borderRadius: designTokens.radii.sm,
    alignItems: "center",
    marginTop: 4,
  },
  btnText: { color: "#FFFFFF", fontWeight: "700", fontSize: 14 },
  switchText: { textAlign: "center", fontSize: 13, color: designTokens.colors.accent, marginTop: 4 },
});

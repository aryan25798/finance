import React, { Component, useEffect, useState } from "react";
import { StyleSheet, Text, View } from "react-native";
import { Stack, useRouter, useSegments } from "expo-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { SafeAreaProvider } from "react-native-safe-area-context";
import { StatusBar } from "expo-status-bar";
import { designTokens } from "@pfp/ui-kit";
import { isSupabaseConfigured, supabase } from "../src/lib/supabase";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      staleTime: 30_000,
    },
  },
});

class ErrorBoundary extends Component<
  { children: React.ReactNode },
  { hasError: boolean; message: string }
> {
  constructor(props: { children: React.ReactNode }) {
    super(props);
    this.state = { hasError: false, message: "" };
  }

  static getDerivedStateFromError(error: Error) {
    return { hasError: true, message: error.message || "Unexpected rendering error." };
  }

  override render() {
    if (this.state.hasError) {
      return (
        <View style={styles.errorRoot}>
          <Text style={styles.errorTitle}>Something went wrong</Text>
          <Text style={styles.errorMsg}>{this.state.message}</Text>
        </View>
      );
    }
    return this.props.children;
  }
}

function AuthGate({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const segments = useSegments();
  const [checked, setChecked] = useState(!isSupabaseConfigured);

  useEffect(() => {
    if (!supabase) return;
    let mounted = true;
    supabase.auth.getSession().then(({ data }) => {
      if (!mounted) return;
      const inAuthGroup = segments[0] === "(auth)";
      if (!data.session && !inAuthGroup) {
        router.replace("/login");
      }
      setChecked(true);
    });
    const { data: listener } = supabase.auth.onAuthStateChange((_event, session) => {
      const inAuthGroup = segments[0] === "(auth)";
      if (!session && !inAuthGroup) {
        router.replace("/login");
      } else if (session && inAuthGroup) {
        router.replace("/");
      }
    });
    return () => {
      mounted = false;
      listener.subscription.unsubscribe();
    };
  }, [router, segments]);

  if (!checked) {
    return (
      <View style={styles.errorRoot}>
        <Text style={styles.errorMsg}>Verifying session...</Text>
      </View>
    );
  }
  return <>{children}</>;
}

export default function RootLayout() {
  return (
    <ErrorBoundary>
      <SafeAreaProvider>
        <QueryClientProvider client={queryClient}>
          <StatusBar style="dark" />
          <AuthGate>
            <Stack screenOptions={{ headerShown: false }} />
          </AuthGate>
        </QueryClientProvider>
      </SafeAreaProvider>
    </ErrorBoundary>
  );
}

const styles = StyleSheet.create({
  errorRoot: {
    flex: 1,
    justifyContent: "center",
    alignItems: "center",
    backgroundColor: designTokens.colors.bg,
    padding: 24,
  },
  errorTitle: { fontSize: 18, fontWeight: "700", color: designTokens.colors.expense },
  errorMsg: { fontSize: 14, color: designTokens.colors.textSecondary, marginTop: 8 },
});

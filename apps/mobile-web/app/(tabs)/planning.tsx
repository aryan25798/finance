import React from "react";
import { ScrollView, StyleSheet, Text, View } from "react-native";
import { useQuery } from "@tanstack/react-query";
import { formatCurrency } from "@pfp/finance-core";
import { designTokens } from "@pfp/ui-kit";
import { apiClient } from "../../src/lib/api";
import { EmptyState, ErrorRetryCard, LoadingSkeleton, StatusBadge } from "../../src/components/StateViews";

interface GoalItem {
  id: string;
  name: string;
  target_amount: string;
  current_amount: string;
  currency: string;
  target_date: string | null;
  status: string;
}

interface SubscriptionItem {
  id: string;
  name: string;
  billing_cycle: string;
  amount: string;
  currency: string;
  next_renewal_date: string;
  status: string;
}

export default function PlanningScreen() {
  const goalsQ = useQuery({
    queryKey: ["goals"],
    queryFn: () => apiClient.request<{ items: GoalItem[] }>("/api/v1/goals"),
  });

  const subsQ = useQuery({
    queryKey: ["subscriptions"],
    queryFn: () => apiClient.request<{ items: SubscriptionItem[] }>("/api/v1/subscriptions"),
  });

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.heading}>Goals & Subscriptions</Text>

      <Text style={styles.sectionTitle}>Savings Goals</Text>
      {goalsQ.isLoading ? (
        <LoadingSkeleton />
      ) : goalsQ.isError ? (
        <ErrorRetryCard message={goalsQ.error.message} onRetry={() => void goalsQ.refetch()} />
      ) : (goalsQ.data?.items.length ?? 0) === 0 ? (
        <EmptyState title="No savings goals" description="Track emergency funds, travel, or big purchases." />
      ) : (
        goalsQ.data?.items.map((g) => (
          <View key={g.id} style={styles.card}>
            <View style={styles.row}>
              <Text style={styles.title}>{g.name}</Text>
              <StatusBadge status={g.status} />
            </View>
            <Text style={styles.meta}>
              {formatCurrency(g.current_amount, g.currency)} saved of {formatCurrency(g.target_amount, g.currency)}
            </Text>
          </View>
        ))
      )}

      <Text style={[styles.sectionTitle, { marginTop: 8 }]}>Subscriptions</Text>
      {subsQ.isLoading ? (
        <LoadingSkeleton />
      ) : subsQ.isError ? (
        <ErrorRetryCard message={subsQ.error.message} onRetry={() => void subsQ.refetch()} />
      ) : (subsQ.data?.items.length ?? 0) === 0 ? (
        <EmptyState title="No subscriptions" description="Add recurring bills to track upcoming renewals." />
      ) : (
        subsQ.data?.items.map((s) => (
          <View key={s.id} style={styles.card}>
            <View style={styles.row}>
              <Text style={styles.title}>{s.name}</Text>
              <Text style={styles.amount}>{formatCurrency(s.amount, s.currency)}</Text>
            </View>
            <Text style={styles.meta}>
              {s.billing_cycle} · Renews {s.next_renewal_date}
            </Text>
          </View>
        ))
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { padding: 20, gap: 12 },
  heading: { fontSize: 22, fontWeight: "700", color: designTokens.colors.textPrimary },
  sectionTitle: { fontSize: 16, fontWeight: "700", color: designTokens.colors.textPrimary },
  card: {
    backgroundColor: designTokens.colors.surface,
    borderRadius: designTokens.radii.md,
    borderWidth: 1,
    borderColor: designTokens.colors.border,
    padding: 16,
    gap: 6,
  },
  row: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  title: { fontSize: 15, fontWeight: "600", color: designTokens.colors.textPrimary },
  amount: { fontSize: 15, fontWeight: "700", color: designTokens.colors.textPrimary },
  meta: { fontSize: 12, color: designTokens.colors.textSecondary },
});

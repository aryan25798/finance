import React from "react";
import { ScrollView, StyleSheet, Text, View } from "react-native";
import { useQuery } from "@tanstack/react-query";
import { formatCurrency } from "@pfp/finance-core";
import { designTokens } from "@pfp/ui-kit";
import { apiClient } from "../../src/lib/api";
import { EmptyState, ErrorRetryCard, LoadingSkeleton, StatusBadge } from "../../src/components/StateViews";

interface BudgetItem {
  id: string;
  name: string;
  period_start: string;
  period_end: string;
  currency: string;
  effective_limit: string;
  spent_amount: string;
  remaining_amount: string;
  utilization_pct: string;
  status: string;
}

export default function BudgetsScreen() {
  const budgetsQ = useQuery({
    queryKey: ["budgets"],
    queryFn: () => apiClient.request<{ items: BudgetItem[] }>("/api/v1/budgets"),
  });

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.heading}>Budgets</Text>
      {budgetsQ.isLoading ? (
        <LoadingSkeleton />
      ) : budgetsQ.isError ? (
        <ErrorRetryCard message={budgetsQ.error.message} onRetry={() => void budgetsQ.refetch()} />
      ) : (budgetsQ.data?.items.length ?? 0) === 0 ? (
        <EmptyState title="No budgets configured" description="Create a monthly or weekly budget via the API to track utilization." />
      ) : (
        budgetsQ.data?.items.map((b) => {
          const pctNum = Math.min(100, Math.max(0, Number(b.utilization_pct)));
          return (
            <View key={b.id} style={styles.card}>
              <View style={styles.topRow}>
                <Text style={styles.title}>{b.name}</Text>
                <StatusBadge status={b.status} />
              </View>
              <Text style={styles.meta}>{b.period_start} to {b.period_end}</Text>
              <View style={styles.barTrack}>
                <View style={[styles.barFill, { width: `${pctNum}%` }]} />
              </View>
              <View style={styles.bottomRow}>
                <Text style={styles.meta}>
                  Spent {formatCurrency(b.spent_amount, b.currency)} of {formatCurrency(b.effective_limit, b.currency)}
                </Text>
                <Text style={styles.pct}>{b.utilization_pct}%</Text>
              </View>
            </View>
          );
        })
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { padding: 20, gap: 14 },
  heading: { fontSize: 22, fontWeight: "700", color: designTokens.colors.textPrimary },
  card: {
    backgroundColor: designTokens.colors.surface,
    borderRadius: designTokens.radii.md,
    borderWidth: 1,
    borderColor: designTokens.colors.border,
    padding: 16,
    gap: 8,
  },
  topRow: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  bottomRow: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  title: { fontSize: 15, fontWeight: "700", color: designTokens.colors.textPrimary },
  meta: { fontSize: 12, color: designTokens.colors.textSecondary },
  pct: { fontSize: 13, fontWeight: "700", color: designTokens.colors.textPrimary },
  barTrack: { height: 8, borderRadius: 999, backgroundColor: designTokens.colors.surfaceElevated, overflow: "hidden" },
  barFill: { height: 8, borderRadius: 999, backgroundColor: designTokens.colors.accent },
});

import React from "react";
import { ScrollView, StyleSheet, Text, View, useWindowDimensions } from "react-native";
import { useQuery } from "@tanstack/react-query";
import { formatCurrency } from "@pfp/finance-core";
import { designTokens } from "@pfp/ui-kit";
import { apiClient } from "../../src/lib/api";
import { EmptyState, ErrorRetryCard, LoadingSkeleton } from "../../src/components/StateViews";

interface DashboardSummary {
  currency: string;
  period_start: string;
  period_end: string;
  total_balance: string;
  total_income: string;
  total_expense: string;
  net_savings: string;
  computed_at: string;
  cache_hit?: boolean;
}

interface CategorySpendItem {
  category_id: string | null;
  category_name: string;
  total_amount: string;
  txn_count: number;
}

interface FinancialYearReport {
  financial_year: string;
  total_income: string;
  total_expense: string;
  net_savings: string;
}

interface UpcomingSub {
  id: string;
  name: string;
  amount: string;
  currency: string;
  next_renewal_date: string;
}

export default function DashboardScreen() {
  const { width } = useWindowDimensions();
  const isWide = width >= 900;

  const summaryQ = useQuery({
    queryKey: ["dashboard-summary"],
    queryFn: () => apiClient.request<DashboardSummary>("/api/v1/dashboard/summary"),
  });

  const catQ = useQuery({
    queryKey: ["spending-by-category"],
    queryFn: () =>
      apiClient.request<{ items: CategorySpendItem[] }>("/api/v1/dashboard/spending-by-category"),
  });

  const fyQ = useQuery({
    queryKey: ["fy-summary"],
    queryFn: () => apiClient.request<FinancialYearReport>("/api/v1/reports/financial-year"),
  });

  const subQ = useQuery({
    queryKey: ["upcoming-subscriptions"],
    queryFn: () =>
      apiClient.request<{ items: UpcomingSub[] }>("/api/v1/subscriptions/upcoming?days=30"),
  });

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.heading}>Financial Overview</Text>
      {summaryQ.isLoading ? (
        <LoadingSkeleton label="Loading dashboard summary" />
      ) : summaryQ.isError ? (
        <ErrorRetryCard
          message={summaryQ.error.message}
          onRetry={() => {
            void summaryQ.refetch();
          }}
        />
      ) : summaryQ.data ? (
        <>
          <Text style={styles.metaText}>
            Period {summaryQ.data.period_start} to {summaryQ.data.period_end} · Updated{" "}
            {new Date(summaryQ.data.computed_at).toLocaleTimeString()}
            {summaryQ.data.cache_hit ? " · Cached" : " · Live"}
          </Text>
          <View style={[styles.kpiGrid, isWide && styles.kpiGridWide]}>
            <View style={styles.kpiCard}>
              <Text style={styles.kpiLabel}>Total Balance</Text>
              <Text style={styles.kpiValue}>
                {formatCurrency(summaryQ.data.total_balance, summaryQ.data.currency)}
              </Text>
            </View>
            <View style={styles.kpiCard}>
              <Text style={styles.kpiLabel}>Income (excl. transfers)</Text>
              <Text style={[styles.kpiValue, { color: designTokens.colors.income }]}>
                {formatCurrency(summaryQ.data.total_income, summaryQ.data.currency)}
              </Text>
            </View>
            <View style={styles.kpiCard}>
              <Text style={styles.kpiLabel}>Expenses</Text>
              <Text style={[styles.kpiValue, { color: designTokens.colors.expense }]}>
                {formatCurrency(summaryQ.data.total_expense, summaryQ.data.currency)}
              </Text>
            </View>
            <View style={styles.kpiCard}>
              <Text style={styles.kpiLabel}>Net Savings</Text>
              <Text style={[styles.kpiValue, { color: designTokens.colors.accent }]}>
                {formatCurrency(summaryQ.data.net_savings, summaryQ.data.currency)}
              </Text>
            </View>
          </View>
        </>
      ) : null}

      <View style={[styles.twoCol, isWide && styles.twoColWide]}>
        <View style={styles.panel}>
          <Text style={styles.panelTitle}>Spending by Category</Text>
          {catQ.isLoading ? (
            <LoadingSkeleton />
          ) : catQ.isError ? (
            <ErrorRetryCard message={catQ.error.message} onRetry={() => void catQ.refetch()} />
          ) : (catQ.data?.items.length ?? 0) === 0 ? (
            <EmptyState
              title="No expenses yet"
              description="Posted expenses for this month will appear here."
            />
          ) : (
            catQ.data?.items.map((item) => (
              <View key={item.category_id ?? item.category_name} style={styles.rowItem}>
                <Text style={styles.rowTitle}>
                  {item.category_name} ({item.txn_count})
                </Text>
                <Text style={styles.rowAmount}>{formatCurrency(item.total_amount, "INR")}</Text>
              </View>
            ))
          )}
        </View>

        <View style={styles.panel}>
          <Text style={styles.panelTitle}>
            Upcoming Renewals (30d) {fyQ.data ? `· ${fyQ.data.financial_year}` : ""}
          </Text>
          {subQ.isLoading ? (
            <LoadingSkeleton />
          ) : subQ.isError ? (
            <ErrorRetryCard message={subQ.error.message} onRetry={() => void subQ.refetch()} />
          ) : (subQ.data?.items.length ?? 0) === 0 ? (
            <EmptyState
              title="No upcoming bills"
              description="Add recurring subscriptions under Planning."
            />
          ) : (
            subQ.data?.items.map((sub) => (
              <View key={sub.id} style={styles.rowItem}>
                <View>
                  <Text style={styles.rowTitle}>{sub.name}</Text>
                  <Text style={styles.metaText}>Due {sub.next_renewal_date}</Text>
                </View>
                <Text style={styles.rowAmount}>{formatCurrency(sub.amount, sub.currency)}</Text>
              </View>
            ))
          )}
        </View>
      </View>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { padding: 20, gap: 16 },
  heading: { fontSize: 22, fontWeight: "700", color: designTokens.colors.textPrimary },
  metaText: { fontSize: 12, color: designTokens.colors.textSecondary },
  kpiGrid: { gap: 12 },
  kpiGridWide: { flexDirection: "row", flexWrap: "wrap" },
  kpiCard: {
    flex: 1,
    minWidth: 200,
    backgroundColor: designTokens.colors.surface,
    borderRadius: designTokens.radii.md,
    borderWidth: 1,
    borderColor: designTokens.colors.border,
    padding: 16,
    gap: 6,
  },
  kpiLabel: { fontSize: 12, fontWeight: "600", color: designTokens.colors.textSecondary },
  kpiValue: { fontSize: 20, fontWeight: "700", color: designTokens.colors.textPrimary },
  twoCol: { gap: 16 },
  twoColWide: { flexDirection: "row" },
  panel: {
    flex: 1,
    backgroundColor: designTokens.colors.surface,
    borderRadius: designTokens.radii.md,
    borderWidth: 1,
    borderColor: designTokens.colors.border,
    padding: 16,
    gap: 12,
  },
  panelTitle: { fontSize: 15, fontWeight: "700", color: designTokens.colors.textPrimary },
  rowItem: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    paddingVertical: 8,
    borderBottomWidth: 1,
    borderBottomColor: designTokens.colors.surfaceElevated,
  },
  rowTitle: { fontSize: 14, fontWeight: "500", color: designTokens.colors.textPrimary },
  rowAmount: { fontSize: 14, fontWeight: "700", color: designTokens.colors.textPrimary },
});

import React, { useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { formatCurrency } from "@pfp/finance-core";
import { DecimalMoneySchema } from "@pfp/shared-validation";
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
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [limitAmt, setLimitAmt] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  const budgetsQ = useQuery({
    queryKey: ["budgets"],
    queryFn: () => apiClient.request<{ items: BudgetItem[] }>("/api/v1/budgets"),
  });

  const createBudget = useMutation({
    mutationFn: () => {
      const now = new Date();
      const start = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), 1))
        .toISOString()
        .slice(0, 10);
      const end = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() + 1, 0))
        .toISOString()
        .slice(0, 10);
      return apiClient.request("/api/v1/budgets", {
        method: "POST",
        body: JSON.stringify({
          name: name.trim(),
          period_type: "MONTHLY",
          period_start: start,
          period_end: end,
          currency: "INR",
          total_limit: limitAmt.trim(),
        }),
      });
    },
    onSuccess: () => {
      setName("");
      setLimitAmt("");
      setFormError(null);
      void qc.invalidateQueries({ queryKey: ["budgets"] });
    },
    onError: (err: Error) => setFormError(err.message),
  });

  const handleCreate = () => {
    if (!name.trim()) {
      setFormError("Budget name is required.");
      return;
    }
    const parsed = DecimalMoneySchema.safeParse(limitAmt.trim());
    if (!parsed.success || Number(limitAmt.trim()) <= 0) {
      setFormError("Enter a positive decimal budget limit.");
      return;
    }
    createBudget.mutate();
  };

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.heading}>Budgets</Text>

      <View style={styles.card}>
        <Text style={styles.title}>Create Monthly Budget</Text>
        <TextInput
          style={styles.input}
          placeholder="Budget name (e.g. Monthly Living)"
          value={name}
          onChangeText={setName}
        />
        <TextInput
          style={styles.input}
          placeholder="Monthly limit (INR)"
          value={limitAmt}
          onChangeText={setLimitAmt}
          keyboardType="decimal-pad"
        />
        {formError ? <Text style={styles.errText}>{formError}</Text> : null}
        <Pressable
          onPress={handleCreate}
          disabled={createBudget.isPending}
          style={styles.btn}
        >
          <Text style={styles.btnText}>
            {createBudget.isPending ? "Creating..." : "Create Budget"}
          </Text>
        </Pressable>
      </View>

      {budgetsQ.isLoading ? (
        <LoadingSkeleton />
      ) : budgetsQ.isError ? (
        <ErrorRetryCard message={budgetsQ.error.message} onRetry={() => void budgetsQ.refetch()} />
      ) : (budgetsQ.data?.items.length ?? 0) === 0 ? (
        <EmptyState
          title="No budgets configured"
          description="Create your first monthly budget above to track utilization."
        />
      ) : (
        budgetsQ.data?.items.map((b) => {
          const pctNum = Math.min(100, Math.max(0, Number(b.utilization_pct)));
          return (
            <View key={b.id} style={styles.card}>
              <View style={styles.topRow}>
                <Text style={styles.title}>{b.name}</Text>
                <StatusBadge status={b.status} />
              </View>
              <Text style={styles.meta}>
                {b.period_start} to {b.period_end}
              </Text>
              <View style={styles.barTrack}>
                <View style={[styles.barFill, { width: `${pctNum}%` }]} />
              </View>
              <View style={styles.bottomRow}>
                <Text style={styles.meta}>
                  Spent {formatCurrency(b.spent_amount, b.currency)} of{" "}
                  {formatCurrency(b.effective_limit, b.currency)}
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
  input: {
    borderWidth: 1,
    borderColor: designTokens.colors.border,
    borderRadius: designTokens.radii.sm,
    paddingHorizontal: 12,
    paddingVertical: 10,
    fontSize: 14,
  },
  btn: {
    backgroundColor: designTokens.colors.accent,
    paddingVertical: 11,
    borderRadius: designTokens.radii.sm,
    alignItems: "center",
  },
  btnText: { color: "#FFFFFF", fontWeight: "700", fontSize: 14 },
  errText: { color: designTokens.colors.expense, fontSize: 13 },
  topRow: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  bottomRow: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  title: { fontSize: 15, fontWeight: "700", color: designTokens.colors.textPrimary },
  meta: { fontSize: 12, color: designTokens.colors.textSecondary },
  pct: { fontSize: 13, fontWeight: "700", color: designTokens.colors.textPrimary },
  barTrack: {
    height: 8,
    borderRadius: 999,
    backgroundColor: designTokens.colors.surfaceElevated,
    overflow: "hidden",
  },
  barFill: { height: 8, borderRadius: 999, backgroundColor: designTokens.colors.accent },
});

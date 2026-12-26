import React, { useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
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

interface SimResult {
  months_to_goal: number | null;
  projected_amount: string;
  reachable: boolean;
}

export default function PlanningScreen() {
  const qc = useQueryClient();
  const [goalName, setGoalName] = useState("");
  const [goalTarget, setGoalTarget] = useState("");
  const [subName, setSubName] = useState("");
  const [subAmount, setSubAmount] = useState("");
  const [simMonthly, setSimMonthly] = useState("5000");
  const [simResult, setSimResult] = useState<SimResult | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const goalsQ = useQuery({
    queryKey: ["goals"],
    queryFn: () => apiClient.request<{ items: GoalItem[] }>("/api/v1/goals"),
  });

  const subsQ = useQuery({
    queryKey: ["subscriptions"],
    queryFn: () => apiClient.request<{ items: SubscriptionItem[] }>("/api/v1/subscriptions"),
  });

  const createGoal = useMutation({
    mutationFn: () =>
      apiClient.request("/api/v1/goals", {
        method: "POST",
        body: JSON.stringify({
          name: goalName.trim(),
          target_amount: goalTarget.trim(),
          currency: "INR",
        }),
      }),
    onSuccess: () => {
      setGoalName("");
      setGoalTarget("");
      setErr(null);
      void qc.invalidateQueries({ queryKey: ["goals"] });
    },
    onError: (e: Error) => setErr(e.message),
  });

  const contribute = useMutation({
    mutationFn: (goalId: string) =>
      apiClient.request(`/api/v1/goals/${goalId}/contributions`, {
        method: "POST",
        body: JSON.stringify({ amount: "1000.00" }),
      }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["goals"] }),
  });

  const simulate = useMutation({
    mutationFn: () =>
      apiClient.request<SimResult>("/api/v1/goals/simulate", {
        method: "POST",
        body: JSON.stringify({
          current_amount: "0",
          target_amount: goalTarget.trim() || "100000",
          monthly_contribution: simMonthly.trim() || "5000",
          annual_return_pct: "8",
        }),
      }),
    onSuccess: (res) => setSimResult(res),
  });

  const createSub = useMutation({
    mutationFn: () => {
      const next = new Date(Date.now() + 30 * 86_400_000).toISOString().slice(0, 10);
      return apiClient.request("/api/v1/subscriptions", {
        method: "POST",
        body: JSON.stringify({
          name: subName.trim(),
          billing_cycle: "MONTHLY",
          amount: subAmount.trim(),
          currency: "INR",
          next_renewal_date: next,
        }),
      });
    },
    onSuccess: () => {
      setSubName("");
      setSubAmount("");
      setErr(null);
      void qc.invalidateQueries({ queryKey: ["subscriptions"] });
      void qc.invalidateQueries({ queryKey: ["upcoming-subscriptions"] });
    },
    onError: (e: Error) => setErr(e.message),
  });

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.heading}>Goals & Subscriptions</Text>
      {err ? <Text style={styles.errText}>{err}</Text> : null}

      <View style={styles.card}>
        <Text style={styles.sectionTitle}>Create Savings Goal & Simulate</Text>
        <TextInput style={styles.input} placeholder="Goal name (e.g. Emergency Fund)" value={goalName} onChangeText={setGoalName} />
        <TextInput style={styles.input} placeholder="Target amount (INR)" value={goalTarget} onChangeText={setGoalTarget} keyboardType="decimal-pad" />
        <TextInput style={styles.input} placeholder="Monthly contribution for simulation" value={simMonthly} onChangeText={setSimMonthly} keyboardType="decimal-pad" />
        <View style={styles.btnRow}>
          <Pressable onPress={() => createGoal.mutate()} style={[styles.btn, { flex: 1 }]}>
            <Text style={styles.btnText}>Create Goal</Text>
          </Pressable>
          <Pressable onPress={() => simulate.mutate()} style={[styles.btnSecondary, { flex: 1 }]}>
            <Text style={styles.btnSecText}>Simulate (8% p.a.)</Text>
          </Pressable>
        </View>
        {simResult ? (
          <Text style={styles.meta}>
            {simResult.reachable
              ? `Estimated ${simResult.months_to_goal} months to reach target (projected ${formatCurrency(simResult.projected_amount, "INR")}).`
              : "Target not reachable within simulation window."}
          </Text>
        ) : null}
      </View>

      <Text style={styles.sectionTitle}>Savings Goals</Text>
      {goalsQ.isLoading ? (
        <LoadingSkeleton />
      ) : goalsQ.isError ? (
        <ErrorRetryCard message={goalsQ.error.message} onRetry={() => void goalsQ.refetch()} />
      ) : (goalsQ.data?.items.length ?? 0) === 0 ? (
        <EmptyState title="No savings goals" description="Create your first goal above." />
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
            <Pressable onPress={() => contribute.mutate(g.id)} style={styles.smallBtn}>
              <Text style={styles.smallBtnText}>+ ₹1,000 Contribution</Text>
            </Pressable>
          </View>
        ))
      )}

      <View style={[styles.card, { marginTop: 8 }]}>
        <Text style={styles.sectionTitle}>Add Subscription</Text>
        <TextInput style={styles.input} placeholder="Service name (e.g. Netflix)" value={subName} onChangeText={setSubName} />
        <TextInput style={styles.input} placeholder="Monthly amount (INR)" value={subAmount} onChangeText={setSubAmount} keyboardType="decimal-pad" />
        <Pressable onPress={() => createSub.mutate()} style={styles.btn}>
          <Text style={styles.btnText}>Add Subscription</Text>
        </Pressable>
      </View>

      <Text style={styles.sectionTitle}>Subscriptions</Text>
      {subsQ.isLoading ? (
        <LoadingSkeleton />
      ) : subsQ.isError ? (
        <ErrorRetryCard message={subsQ.error.message} onRetry={() => void subsQ.refetch()} />
      ) : (subsQ.data?.items.length ?? 0) === 0 ? (
        <EmptyState title="No subscriptions" description="Add recurring bills above." />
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
  btnRow: { flexDirection: "row", gap: 8 },
  btn: { backgroundColor: designTokens.colors.accent, paddingVertical: 11, borderRadius: designTokens.radii.sm, alignItems: "center" },
  btnText: { color: "#FFFFFF", fontWeight: "700", fontSize: 13 },
  btnSecondary: { borderWidth: 1, borderColor: designTokens.colors.accent, paddingVertical: 11, borderRadius: designTokens.radii.sm, alignItems: "center" },
  btnSecText: { color: designTokens.colors.accent, fontWeight: "700", fontSize: 13 },
  smallBtn: { alignSelf: "flex-start", borderWidth: 1, borderColor: designTokens.colors.border, paddingHorizontal: 10, paddingVertical: 5, borderRadius: 6 },
  smallBtnText: { fontSize: 12, fontWeight: "600", color: designTokens.colors.accent },
  errText: { color: designTokens.colors.expense, fontSize: 13 },
  row: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  title: { fontSize: 15, fontWeight: "600", color: designTokens.colors.textPrimary },
  amount: { fontSize: 15, fontWeight: "700", color: designTokens.colors.textPrimary },
  meta: { fontSize: 12, color: designTokens.colors.textSecondary },
});

import React, { useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { formatCurrency } from "@pfp/finance-core";
import { DecimalMoneySchema } from "@pfp/shared-validation";
import { designTokens } from "@pfp/ui-kit";
import { apiClient, makeIdempotencyKey } from "../../src/lib/api";
import { EmptyState, ErrorRetryCard, LoadingSkeleton } from "../../src/components/StateViews";

interface AccountItem {
  id: string;
  name: string;
  account_type: string;
  currency: string;
  current_balance: string;
  is_archived: boolean;
  version: number;
}

export default function AccountsScreen() {
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [balance, setBalance] = useState("0.00");
  const [accountType, setAccountType] = useState<"BANK" | "SAVINGS" | "CASH" | "WALLET" | "CREDIT_CARD">("BANK");
  const [formError, setFormError] = useState<string | null>(null);

  const accountsQ = useQuery({
    queryKey: ["accounts"],
    queryFn: () => apiClient.request<{ items: AccountItem[] }>("/api/v1/accounts"),
  });

  const createMutation = useMutation({
    mutationFn: () =>
      apiClient.request("/api/v1/accounts", {
        method: "POST",
        idempotencyKey: makeIdempotencyKey("acc"),
        body: JSON.stringify({
          name: name.trim(),
          account_type: accountType,
          currency: "INR",
          opening_balance: balance.trim(),
        }),
      }),
    onSuccess: () => {
      setName("");
      setBalance("0.00");
      setFormError(null);
      void qc.invalidateQueries({ queryKey: ["accounts"] });
      void qc.invalidateQueries({ queryKey: ["dashboard-summary"] });
    },
    onError: (err: Error) => setFormError(err.message),
  });

  const handleCreate = () => {
    if (!name.trim()) {
      setFormError("Account name is required.");
      return;
    }
    const parsedBal = DecimalMoneySchema.safeParse(balance.trim());
    if (!parsedBal.success) {
      setFormError(parsedBal.error.issues[0]?.message ?? "Invalid balance.");
      return;
    }
    createMutation.mutate();
  };

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.heading}>Accounts</Text>
      <View style={styles.card}>
        <Text style={styles.cardTitle}>Add Account</Text>
        <TextInput style={styles.input} placeholder="Account name (e.g. HDFC Savings)" value={name} onChangeText={setName} />
        <TextInput style={styles.input} placeholder="Opening balance (INR)" value={balance} onChangeText={setBalance} keyboardType="decimal-pad" />
        <View style={styles.pillRow}>
          {(["BANK", "SAVINGS", "CASH", "WALLET", "CREDIT_CARD"] as const).map((t) => (
            <Pressable key={t} onPress={() => setAccountType(t)} style={[styles.pill, accountType === t && styles.pillActive]}>
              <Text style={[styles.pillText, accountType === t && styles.pillTextActive]}>{t}</Text>
            </Pressable>
          ))}
        </View>
        {formError ? <Text style={styles.errText}>{formError}</Text> : null}
        <Pressable onPress={handleCreate} style={styles.btn} disabled={createMutation.isPending}>
          <Text style={styles.btnText}>{createMutation.isPending ? "Creating..." : "Create Account"}</Text>
        </Pressable>
      </View>

      {accountsQ.isLoading ? (
        <LoadingSkeleton />
      ) : accountsQ.isError ? (
        <ErrorRetryCard message={accountsQ.error.message} onRetry={() => void accountsQ.refetch()} />
      ) : (accountsQ.data?.items.length ?? 0) === 0 ? (
        <EmptyState title="No accounts yet" description="Create your first bank, cash, wallet, or card account above." />
      ) : (
        accountsQ.data?.items.map((acc) => (
          <View key={acc.id} style={styles.accRow}>
            <View>
              <Text style={styles.accName}>{acc.name}</Text>
              <Text style={styles.accMeta}>{acc.account_type} · v{acc.version}</Text>
            </View>
            <Text style={styles.accBal}>{formatCurrency(acc.current_balance, acc.currency)}</Text>
          </View>
        ))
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
    gap: 10,
  },
  cardTitle: { fontSize: 15, fontWeight: "700", color: designTokens.colors.textPrimary },
  input: {
    borderWidth: 1,
    borderColor: designTokens.colors.border,
    borderRadius: designTokens.radii.sm,
    paddingHorizontal: 12,
    paddingVertical: 10,
    fontSize: 14,
  },
  pillRow: { flexDirection: "row", flexWrap: "wrap", gap: 6 },
  pill: { paddingHorizontal: 10, paddingVertical: 6, borderRadius: 999, borderWidth: 1, borderColor: designTokens.colors.border },
  pillActive: { backgroundColor: designTokens.colors.accent, borderColor: designTokens.colors.accent },
  pillText: { fontSize: 12, color: designTokens.colors.textSecondary, fontWeight: "600" },
  pillTextActive: { color: "#FFFFFF" },
  errText: { color: designTokens.colors.expense, fontSize: 13 },
  btn: { backgroundColor: designTokens.colors.accent, paddingVertical: 11, borderRadius: designTokens.radii.sm, alignItems: "center" },
  btnText: { color: "#FFFFFF", fontWeight: "700", fontSize: 14 },
  accRow: {
    backgroundColor: designTokens.colors.surface,
    borderRadius: designTokens.radii.md,
    borderWidth: 1,
    borderColor: designTokens.colors.border,
    padding: 16,
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
  },
  accName: { fontSize: 15, fontWeight: "600", color: designTokens.colors.textPrimary },
  accMeta: { fontSize: 12, color: designTokens.colors.textSecondary, marginTop: 2 },
  accBal: { fontSize: 16, fontWeight: "700", color: designTokens.colors.textPrimary },
});

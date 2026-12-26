import React, { useEffect, useState } from "react";
import { FlatList, Pressable, StyleSheet, Text, TextInput, View } from "react-native";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { formatCurrency } from "@pfp/finance-core";
import type { CursorPage } from "@pfp/shared-types";
import { DecimalMoneySchema } from "@pfp/shared-validation";
import { designTokens } from "@pfp/ui-kit";
import { apiClient, makeIdempotencyKey } from "../../src/lib/api";
import { EmptyState, ErrorRetryCard, LoadingSkeleton, StatusBadge } from "../../src/components/StateViews";

interface TxnItem {
  id: string;
  account_id: string;
  txn_type: string;
  amount: string;
  signed_amount: string;
  currency: string;
  txn_date: string;
  description: string;
  status: string;
}

interface AccountItem {
  id: string;
  name: string;
  currency: string;
}

export default function TransactionsScreen() {
  const qc = useQueryClient();
  const [searchInput, setSearchInput] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [txnTypeFilter, setTxnTypeFilter] = useState<string>("");

  // Add form state
  const [showForm, setShowForm] = useState(false);
  const [newType, setNewType] = useState<"INCOME" | "EXPENSE" | "TRANSFER">("EXPENSE");
  const [amount, setAmount] = useState("");
  const [description, setDescription] = useState("");
  const [accountId, setAccountId] = useState("");
  const [destAccountId, setDestAccountId] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  useEffect(() => {
    const timer = setTimeout(() => setDebouncedQuery(searchInput.trim()), 300);
    return () => clearTimeout(timer);
  }, [searchInput]);

  const accountsQ = useQuery({
    queryKey: ["accounts"],
    queryFn: () => apiClient.request<{ items: AccountItem[] }>("/api/v1/accounts"),
  });

  useEffect(() => {
    const first = accountsQ.data?.items[0];
    if (!accountId && first) setAccountId(first.id);
    const second = accountsQ.data?.items[1];
    if (!destAccountId && second) setDestAccountId(second.id);
  }, [accountsQ.data, accountId, destAccountId]);

  const txnsQ = useInfiniteQuery({
    queryKey: ["transactions", debouncedQuery, txnTypeFilter],
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam, signal }) => {
      const params = new URLSearchParams({ limit: "30" });
      if (pageParam) params.set("cursor", pageParam);
      if (debouncedQuery) params.set("q", debouncedQuery);
      if (txnTypeFilter) params.set("txn_type", txnTypeFilter);
      return apiClient.request<CursorPage<TxnItem>>(`/api/v1/transactions?${params.toString()}`, {
        signal,
      });
    },
    getNextPageParam: (lastPage) =>
      lastPage.has_more && lastPage.next_cursor ? lastPage.next_cursor : undefined,
  });

  const invalidateFinance = () => {
    void qc.invalidateQueries({ queryKey: ["transactions"] });
    void qc.invalidateQueries({ queryKey: ["accounts"] });
    void qc.invalidateQueries({ queryKey: ["dashboard-summary"] });
    void qc.invalidateQueries({ queryKey: ["spending-by-category"] });
    void qc.invalidateQueries({ queryKey: ["budgets"] });
  };

  const createTxn = useMutation({
    mutationFn: () =>
      apiClient.request("/api/v1/transactions", {
        method: "POST",
        idempotencyKey: makeIdempotencyKey("txn"),
        body: JSON.stringify({
          account_id: accountId,
          destination_account_id: newType === "TRANSFER" ? destAccountId : undefined,
          txn_type: newType,
          amount: amount.trim(),
          currency: "INR",
          txn_date: new Date().toISOString().slice(0, 10),
          description: description.trim() || newType,
        }),
      }),
    onSuccess: () => {
      setAmount("");
      setDescription("");
      setFormError(null);
      setShowForm(false);
      invalidateFinance();
    },
    onError: (err: Error) => setFormError(err.message),
  });

  const reverseTxn = useMutation({
    mutationFn: (id: string) =>
      apiClient.request(`/api/v1/transactions/${id}/reverse`, {
        method: "POST",
        idempotencyKey: makeIdempotencyKey("rev"),
        body: JSON.stringify({ reason: "User requested reversal from web app" }),
      }),
    onSuccess: () => invalidateFinance(),
  });

  const handleSubmit = () => {
    if (!accountId) {
      setFormError("Create an account first under Accounts.");
      return;
    }
    const parsed = DecimalMoneySchema.safeParse(amount.trim());
    if (!parsed.success || Number(amount.trim()) <= 0) {
      setFormError("Enter a positive decimal amount (e.g. 450.00).");
      return;
    }
    if (newType === "TRANSFER" && (!destAccountId || destAccountId === accountId)) {
      setFormError("Select a different destination account for transfers.");
      return;
    }
    createTxn.mutate();
  };

  const items = txnsQ.data?.pages.flatMap((p) => p.items) ?? [];
  const accounts = accountsQ.data?.items ?? [];

  return (
    <View style={styles.container}>
      <View style={styles.headerRow}>
        <Text style={styles.heading}>Transactions</Text>
        <Pressable onPress={() => setShowForm((s) => !s)} style={styles.addBtn}>
          <Text style={styles.addBtnText}>{showForm ? "Close" : "+ New"}</Text>
        </Pressable>
      </View>

      {showForm ? (
        <View style={styles.formCard}>
          <View style={styles.filterRow}>
            {(["EXPENSE", "INCOME", "TRANSFER"] as const).map((t) => (
              <Pressable
                key={t}
                onPress={() => setNewType(t)}
                style={[styles.chip, newType === t && styles.chipActive]}
              >
                <Text style={[styles.chipText, newType === t && styles.chipTextActive]}>{t}</Text>
              </Pressable>
            ))}
          </View>
          <Text style={styles.label}>Account</Text>
          <View style={styles.filterRow}>
            {accounts.map((a) => (
              <Pressable
                key={a.id}
                onPress={() => setAccountId(a.id)}
                style={[styles.chip, accountId === a.id && styles.chipActive]}
              >
                <Text style={[styles.chipText, accountId === a.id && styles.chipTextActive]}>
                  {a.name}
                </Text>
              </Pressable>
            ))}
          </View>
          {newType === "TRANSFER" ? (
            <>
              <Text style={styles.label}>To Account</Text>
              <View style={styles.filterRow}>
                {accounts.map((a) => (
                  <Pressable
                    key={a.id}
                    onPress={() => setDestAccountId(a.id)}
                    style={[styles.chip, destAccountId === a.id && styles.chipActive]}
                  >
                    <Text style={[styles.chipText, destAccountId === a.id && styles.chipTextActive]}>
                      {a.name}
                    </Text>
                  </Pressable>
                ))}
              </View>
            </>
          ) : null}
          <TextInput
            style={styles.searchInput}
            placeholder="Amount (INR)"
            value={amount}
            onChangeText={setAmount}
            keyboardType="decimal-pad"
          />
          <TextInput
            style={styles.searchInput}
            placeholder="Description"
            value={description}
            onChangeText={setDescription}
          />
          {formError ? <Text style={styles.errText}>{formError}</Text> : null}
          <Pressable
            onPress={handleSubmit}
            disabled={createTxn.isPending}
            style={styles.submitBtn}
          >
            <Text style={styles.submitBtnText}>
              {createTxn.isPending ? "Saving..." : `Record ${newType}`}
            </Text>
          </Pressable>
        </View>
      ) : null}

      <TextInput
        style={styles.searchInput}
        placeholder="Search description or notes..."
        value={searchInput}
        onChangeText={setSearchInput}
        accessibilityLabel="Search transactions"
      />
      <View style={styles.filterRow}>
        {["", "INCOME", "EXPENSE", "TRANSFER"].map((t) => (
          <Pressable
            key={t || "ALL"}
            onPress={() => setTxnTypeFilter(t)}
            style={[styles.chip, txnTypeFilter === t && styles.chipActive]}
          >
            <Text style={[styles.chipText, txnTypeFilter === t && styles.chipTextActive]}>
              {t || "ALL"}
            </Text>
          </Pressable>
        ))}
      </View>

      {txnsQ.isLoading ? (
        <LoadingSkeleton label="Loading transactions" />
      ) : txnsQ.isError ? (
        <ErrorRetryCard message={txnsQ.error.message} onRetry={() => void txnsQ.refetch()} />
      ) : items.length === 0 ? (
        <EmptyState
          title="No transactions found"
          description="Use '+ New' above or try adjusting your filters."
        />
      ) : (
        <FlatList
          data={items}
          keyExtractor={(item) => item.id}
          contentContainerStyle={{ gap: 10, paddingBottom: 24 }}
          onEndReached={() => {
            if (txnsQ.hasNextPage && !txnsQ.isFetchingNextPage) {
              void txnsQ.fetchNextPage();
            }
          }}
          onEndReachedThreshold={0.4}
          renderItem={({ item }) => (
            <View style={styles.row}>
              <View style={{ flex: 1, gap: 4 }}>
                <Text style={styles.desc}>{item.description || item.txn_type}</Text>
                <View style={styles.metaRow}>
                  <Text style={styles.dateText}>{item.txn_date}</Text>
                  <StatusBadge status={item.status === "REVERSED" ? "REVERSED" : item.txn_type} />
                </View>
              </View>
              <View style={{ alignItems: "flex-end", gap: 6 }}>
                <Text
                  style={[
                    styles.amount,
                    {
                      color:
                        item.txn_type === "EXPENSE"
                          ? designTokens.colors.expense
                          : item.txn_type === "INCOME"
                            ? designTokens.colors.income
                            : designTokens.colors.textPrimary,
                    },
                  ]}
                >
                  {formatCurrency(item.signed_amount, item.currency)}
                </Text>
                {item.status === "POSTED" && item.txn_type !== "REVERSAL" ? (
                  <Pressable
                    onPress={() => reverseTxn.mutate(item.id)}
                    style={styles.revBtn}
                  >
                    <Text style={styles.revText}>Reverse</Text>
                  </Pressable>
                ) : null}
              </View>
            </View>
          )}
          ListFooterComponent={
            txnsQ.isFetchingNextPage ? (
              <LoadingSkeleton label="Loading more transactions" />
            ) : txnsQ.hasNextPage ? (
              <Pressable onPress={() => void txnsQ.fetchNextPage()} style={styles.loadMoreBtn}>
                <Text style={styles.loadMoreText}>Load more</Text>
              </Pressable>
            ) : null
          }
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, padding: 20, gap: 12 },
  headerRow: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  heading: { fontSize: 22, fontWeight: "700", color: designTokens.colors.textPrimary },
  addBtn: {
    backgroundColor: designTokens.colors.accent,
    paddingHorizontal: 14,
    paddingVertical: 8,
    borderRadius: designTokens.radii.sm,
  },
  addBtnText: { color: "#FFFFFF", fontWeight: "700", fontSize: 13 },
  formCard: {
    backgroundColor: designTokens.colors.surface,
    borderRadius: designTokens.radii.md,
    borderWidth: 1,
    borderColor: designTokens.colors.border,
    padding: 14,
    gap: 8,
  },
  label: { fontSize: 12, fontWeight: "600", color: designTokens.colors.textSecondary },
  searchInput: {
    borderWidth: 1,
    borderColor: designTokens.colors.border,
    borderRadius: designTokens.radii.sm,
    backgroundColor: designTokens.colors.surface,
    paddingHorizontal: 12,
    paddingVertical: 10,
    fontSize: 14,
  },
  submitBtn: {
    backgroundColor: designTokens.colors.accent,
    paddingVertical: 11,
    borderRadius: designTokens.radii.sm,
    alignItems: "center",
  },
  submitBtnText: { color: "#FFFFFF", fontWeight: "700", fontSize: 14 },
  errText: { color: designTokens.colors.expense, fontSize: 13 },
  filterRow: { flexDirection: "row", gap: 8, flexWrap: "wrap" },
  chip: {
    paddingHorizontal: 12,
    paddingVertical: 6,
    borderRadius: 999,
    borderWidth: 1,
    borderColor: designTokens.colors.border,
    backgroundColor: "#FFFFFF",
  },
  chipActive: { backgroundColor: designTokens.colors.accent, borderColor: designTokens.colors.accent },
  chipText: { fontSize: 12, fontWeight: "600", color: designTokens.colors.textSecondary },
  chipTextActive: { color: "#FFFFFF" },
  row: {
    backgroundColor: designTokens.colors.surface,
    borderRadius: designTokens.radii.md,
    borderWidth: 1,
    borderColor: designTokens.colors.border,
    padding: 14,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 12,
  },
  desc: { fontSize: 14, fontWeight: "600", color: designTokens.colors.textPrimary },
  metaRow: { flexDirection: "row", alignItems: "center", gap: 8 },
  dateText: { fontSize: 12, color: designTokens.colors.textSecondary },
  amount: { fontSize: 15, fontWeight: "700" },
  revBtn: { paddingHorizontal: 8, paddingVertical: 3, borderRadius: 4, borderWidth: 1, borderColor: designTokens.colors.border },
  revText: { fontSize: 11, fontWeight: "600", color: designTokens.colors.textSecondary },
  loadMoreBtn: { alignItems: "center", paddingVertical: 12 },
  loadMoreText: { color: designTokens.colors.accent, fontWeight: "600", fontSize: 13 },
});

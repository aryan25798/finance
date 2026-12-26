import React, { useEffect, useState } from "react";
import { FlatList, Pressable, StyleSheet, Text, TextInput, View } from "react-native";
import { useInfiniteQuery } from "@tanstack/react-query";
import { formatCurrency } from "@pfp/finance-core";
import type { CursorPage } from "@pfp/shared-types";
import { designTokens } from "@pfp/ui-kit";
import { apiClient } from "../../src/lib/api";
import { EmptyState, ErrorRetryCard, LoadingSkeleton, StatusBadge } from "../../src/components/StateViews";

interface TxnItem {
  id: string;
  txn_type: string;
  amount: string;
  signed_amount: string;
  currency: string;
  txn_date: string;
  description: string;
  status: string;
}

export default function TransactionsScreen() {
  const [searchInput, setSearchInput] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [txnTypeFilter, setTxnTypeFilter] = useState<string>("");

  // 300ms debounce so we never fire a request on every keystroke
  useEffect(() => {
    const timer = setTimeout(() => setDebouncedQuery(searchInput.trim()), 300);
    return () => clearTimeout(timer);
  }, [searchInput]);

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
    getNextPageParam: (lastPage) => (lastPage.has_more && lastPage.next_cursor ? lastPage.next_cursor : undefined),
  });

  const items = txnsQ.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <View style={styles.container}>
      <Text style={styles.heading}>Transactions</Text>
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
        <EmptyState title="No transactions found" description="Try adjusting your search or filters." />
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
  heading: { fontSize: 22, fontWeight: "700", color: designTokens.colors.textPrimary },
  searchInput: {
    borderWidth: 1,
    borderColor: designTokens.colors.border,
    borderRadius: designTokens.radii.sm,
    backgroundColor: designTokens.colors.surface,
    paddingHorizontal: 12,
    paddingVertical: 10,
    fontSize: 14,
  },
  filterRow: { flexDirection: "row", gap: 8, flexWrap: "wrap" },
  chip: { paddingHorizontal: 12, paddingVertical: 6, borderRadius: 999, borderWidth: 1, borderColor: designTokens.colors.border, backgroundColor: "#FFFFFF" },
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
  loadMoreBtn: { alignItems: "center", paddingVertical: 12 },
  loadMoreText: { color: designTokens.colors.accent, fontWeight: "600", fontSize: 13 },
});

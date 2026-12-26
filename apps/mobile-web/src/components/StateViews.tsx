import React from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";
import { designTokens } from "@pfp/ui-kit";

export function LoadingSkeleton({ label = "Loading data..." }: { label?: string }) {
  return (
    <View style={styles.skeletonBox} accessibilityRole="progressbar" accessibilityLabel={label}>
      <View style={[styles.skeletonLine, { width: "45%" }]} />
      <View style={[styles.skeletonLine, { width: "85%" }]} />
      <View style={[styles.skeletonLine, { width: "65%" }]} />
    </View>
  );
}

export function EmptyState({ title, description }: { title: string; description: string }) {
  return (
    <View style={styles.stateCard}>
      <Text style={styles.stateTitle}>{title}</Text>
      <Text style={styles.stateDesc}>{description}</Text>
    </View>
  );
}

export function ErrorRetryCard({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <View style={[styles.stateCard, styles.errorCard]} accessibilityRole="alert">
      <Text style={styles.errorTitle}>Could not load data</Text>
      <Text style={styles.stateDesc}>{message}</Text>
      <Pressable onPress={onRetry} style={styles.retryBtn} accessibilityRole="button">
        <Text style={styles.retryBtnText}>Retry</Text>
      </Pressable>
    </View>
  );
}

/** Never uses color alone to communicate financial status (always includes text label). */
export function StatusBadge({ status }: { status: string }) {
  const normalized = status.toUpperCase();
  const isDanger = normalized === "EXCEEDED" || normalized === "REVERSED" || normalized === "EXPENSE";
  const isWarn = normalized === "WARNING" || normalized === "PENDING";
  const bg = isDanger ? "#FEE2E2" : isWarn ? "#FEF3C7" : "#DCFCE7";
  const fg = isDanger
    ? designTokens.colors.expense
    : isWarn
      ? designTokens.colors.warning
      : designTokens.colors.income;
  return (
    <View style={[styles.badge, { backgroundColor: bg }]}>
      <Text style={[styles.badgeText, { color: fg }]}>{normalized}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  skeletonBox: {
    backgroundColor: designTokens.colors.surface,
    borderRadius: designTokens.radii.md,
    borderWidth: 1,
    borderColor: designTokens.colors.border,
    padding: designTokens.spacing.md,
    gap: 10,
  },
  skeletonLine: {
    height: 14,
    borderRadius: 6,
    backgroundColor: designTokens.colors.surfaceElevated,
  },
  stateCard: {
    backgroundColor: designTokens.colors.surface,
    borderRadius: designTokens.radii.md,
    borderWidth: 1,
    borderColor: designTokens.colors.border,
    padding: designTokens.spacing.lg,
    alignItems: "center",
    gap: 6,
  },
  errorCard: {
    borderColor: "#FECACA",
    backgroundColor: "#FEF2F2",
  },
  stateTitle: { fontSize: 16, fontWeight: "600", color: designTokens.colors.textPrimary },
  errorTitle: { fontSize: 16, fontWeight: "600", color: designTokens.colors.expense },
  stateDesc: { fontSize: 13, color: designTokens.colors.textSecondary, textAlign: "center" },
  retryBtn: {
    marginTop: 8,
    backgroundColor: designTokens.colors.accent,
    paddingHorizontal: 16,
    paddingVertical: 8,
    borderRadius: designTokens.radii.sm,
  },
  retryBtnText: { color: "#FFFFFF", fontWeight: "600", fontSize: 13 },
  badge: {
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderRadius: 999,
    alignSelf: "flex-start",
  },
  badgeText: { fontSize: 11, fontWeight: "700", letterSpacing: 0.3 },
});

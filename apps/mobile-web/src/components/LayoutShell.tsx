import React from "react";
import { Pressable, StyleSheet, Text, View, useWindowDimensions } from "react-native";
import { usePathname, useRouter } from "expo-router";
import { SafeAreaView } from "react-native-safe-area-context";
import { designTokens } from "@pfp/ui-kit";
import { supabase } from "../lib/supabase";

const NAV_ITEMS = [
  { label: "Dashboard", path: "/" },
  { label: "Accounts", path: "/accounts" },
  { label: "Transactions", path: "/transactions" },
  { label: "Budgets", path: "/budgets" },
  { label: "Planning", path: "/planning" },
  { label: "AI", path: "/ai" },
] as const;

export function LayoutShell({ children }: { children: React.ReactNode }) {
  const { width } = useWindowDimensions();
  const isDesktop = width >= 900;
  const pathname = usePathname();
  const router = useRouter();

  const handleSignOut = async () => {
    if (supabase) await supabase.auth.signOut();
    router.replace("/login");
  };

  if (isDesktop) {
    return (
      <View style={styles.desktopRoot}>
        <View style={styles.sidebar} accessibilityRole="menu">
          <Text style={styles.brand}>FinLedger</Text>
          <Text style={styles.brandSub}>Personal Finance (INR)</Text>
          <View style={styles.navList}>
            {NAV_ITEMS.map((item) => {
              const active = pathname === item.path;
              return (
                <Pressable
                  key={item.path}
                  onPress={() => router.push(item.path)}
                  style={[styles.navItem, active && styles.navItemActive]}
                  accessibilityRole="menuitem"
                >
                  <Text style={[styles.navLabel, active && styles.navLabelActive]}>
                    {item.label}
                  </Text>
                </Pressable>
              );
            })}
          </View>
          <Pressable onPress={handleSignOut} style={styles.signOutBtn} accessibilityRole="button">
            <Text style={styles.signOutText}>Sign out</Text>
          </Pressable>
        </View>
        <View style={styles.mainContent}>{children}</View>
      </View>
    );
  }

  return (
    <SafeAreaView style={styles.mobileRoot} edges={["top", "bottom"]}>
      <View style={styles.mobileHeader}>
        <Text style={styles.mobileBrand}>FinLedger</Text>
        <Pressable onPress={handleSignOut} accessibilityRole="button">
          <Text style={styles.mobileSignOut}>Sign out</Text>
        </Pressable>
      </View>
      <View style={styles.mainContent}>{children}</View>
      <View style={styles.bottomTabs} accessibilityRole="tablist">
        {NAV_ITEMS.map((item) => {
          const active = pathname === item.path;
          return (
            <Pressable
              key={item.path}
              onPress={() => router.push(item.path)}
              style={styles.tabItem}
              accessibilityRole="tab"
              accessibilityState={{ selected: active }}
            >
              <Text style={[styles.tabLabel, active && styles.tabLabelActive]} numberOfLines={1}>
                {item.label}
              </Text>
            </Pressable>
          );
        })}
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  desktopRoot: {
    flex: 1,
    flexDirection: "row",
    backgroundColor: designTokens.colors.bg,
  },
  sidebar: {
    width: 240,
    backgroundColor: designTokens.colors.surface,
    borderRightWidth: 1,
    borderRightColor: designTokens.colors.border,
    padding: designTokens.spacing.lg,
    justifyContent: "space-between",
  },
  brand: { fontSize: 22, fontWeight: "700", color: designTokens.colors.accent },
  brandSub: { fontSize: 12, color: designTokens.colors.textSecondary, marginTop: 2 },
  navList: { flex: 1, marginTop: 28, gap: 6 },
  navItem: { paddingHorizontal: 12, paddingVertical: 10, borderRadius: designTokens.radii.sm },
  navItemActive: { backgroundColor: "#CCFBF1" },
  navLabel: { fontSize: 14, fontWeight: "500", color: designTokens.colors.textSecondary },
  navLabelActive: { color: designTokens.colors.accent, fontWeight: "700" },
  signOutBtn: {
    borderWidth: 1,
    borderColor: designTokens.colors.border,
    paddingVertical: 10,
    borderRadius: designTokens.radii.sm,
    alignItems: "center",
  },
  signOutText: { fontSize: 13, fontWeight: "600", color: designTokens.colors.textSecondary },
  mobileRoot: { flex: 1, backgroundColor: designTokens.colors.bg },
  mobileHeader: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    paddingHorizontal: 16,
    paddingVertical: 12,
    backgroundColor: designTokens.colors.surface,
    borderBottomWidth: 1,
    borderBottomColor: designTokens.colors.border,
  },
  mobileBrand: { fontSize: 18, fontWeight: "700", color: designTokens.colors.accent },
  mobileSignOut: { fontSize: 13, fontWeight: "600", color: designTokens.colors.textSecondary },
  mainContent: { flex: 1, minWidth: 0 },
  bottomTabs: {
    flexDirection: "row",
    backgroundColor: designTokens.colors.surface,
    borderTopWidth: 1,
    borderTopColor: designTokens.colors.border,
    paddingVertical: 10,
  },
  tabItem: { flex: 1, alignItems: "center", minHeight: 36, justifyContent: "center" },
  tabLabel: { fontSize: 11, fontWeight: "500", color: designTokens.colors.textSecondary },
  tabLabelActive: { color: designTokens.colors.accent, fontWeight: "700" },
});

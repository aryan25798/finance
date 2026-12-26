import React from "react";
import { Slot } from "expo-router";
import { LayoutShell } from "../../src/components/LayoutShell";

export default function TabsLayout() {
  return (
    <LayoutShell>
      <Slot />
    </LayoutShell>
  );
}

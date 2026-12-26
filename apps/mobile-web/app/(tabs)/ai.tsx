import React, { useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { designTokens } from "@pfp/ui-kit";
import { apiClient } from "../../src/lib/api";
import { EmptyState, LoadingSkeleton, StatusBadge } from "../../src/components/StateViews";

interface RunResponse {
  execution_id: string;
  target_agent: string;
  status: string;
  tool_calls_count: number;
  assistant_message: { content: string };
}

interface ApprovalItem {
  id: string;
  action_name: string;
  risk_level: string;
  status: string;
  action_hash: string;
}

interface MemoryItem {
  id: string;
  memory_type: string;
  content: string;
}

export default function AiAndApprovalsScreen() {
  const qc = useQueryClient();
  const [prompt, setPrompt] = useState("");
  const [convId, setConvId] = useState<string | null>(null);
  const [lastReply, setLastReply] = useState<RunResponse | null>(null);
  const [memText, setMemText] = useState("");
  const [err, setErr] = useState<string | null>(null);

  const approvalsQ = useQuery({
    queryKey: ["approvals"],
    queryFn: () => apiClient.request<{ items: ApprovalItem[] }>("/api/v1/approvals"),
  });

  const memoryQ = useQuery({
    queryKey: ["ai-memory"],
    queryFn: () => apiClient.request<{ items: MemoryItem[] }>("/api/v1/ai/memory"),
  });

  const askMutation = useMutation({
    mutationFn: async () => {
      let activeConv = convId;
      if (!activeConv) {
        const created = await apiClient.request<{ id: string }>("/api/v1/ai/conversations", {
          method: "POST",
          body: JSON.stringify({ title: prompt.trim().slice(0, 60) || "Finance Chat" }),
        });
        activeConv = created.id;
        setConvId(activeConv);
      }
      return apiClient.request<RunResponse>(`/api/v1/ai/conversations/${activeConv}/runs`, {
        method: "POST",
        body: JSON.stringify({ prompt: prompt.trim() }),
      });
    },
    onSuccess: (res) => {
      setLastReply(res);
      setPrompt("");
      setErr(null);
    },
    onError: (e: Error) => setErr(e.message),
  });

  const decideMutation = useMutation({
    mutationFn: (args: { id: string; hash: string; decision: "APPROVE" | "REJECT" }) =>
      apiClient.request(`/api/v1/approvals/${args.id}/decision`, {
        method: "POST",
        body: JSON.stringify({
          decision: args.decision,
          expected_action_hash: args.hash,
          actor_type: "USER",
        }),
      }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["approvals"] }),
    onError: (e: Error) => setErr(e.message),
  });

  const addMemory = useMutation({
    mutationFn: () =>
      apiClient.request("/api/v1/ai/memory", {
        method: "POST",
        body: JSON.stringify({ memory_type: "PREFERENCE", content: memText.trim() }),
      }),
    onSuccess: () => {
      setMemText("");
      setErr(null);
      void qc.invalidateQueries({ queryKey: ["ai-memory"] });
    },
    onError: (e: Error) => setErr(e.message),
  });

  const delMemory = useMutation({
    mutationFn: (id: string) => apiClient.request(`/api/v1/ai/memory/${id}`, { method: "DELETE" }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["ai-memory"] }),
  });

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.heading}>AI Assistant & Approvals</Text>
      {err ? <Text style={styles.errText}>{err}</Text> : null}

      <View style={styles.card}>
        <Text style={styles.sectionTitle}>Ask Your Multi-Agent Finance Assistant</Text>
        <TextInput
          style={styles.input}
          placeholder="e.g. Show my financial summary or check my budgets"
          value={prompt}
          onChangeText={setPrompt}
        />
        <Pressable
          onPress={() => {
            if (prompt.trim()) askMutation.mutate();
          }}
          disabled={askMutation.isPending}
          style={styles.btn}
        >
          <Text style={styles.btnText}>{askMutation.isPending ? "Running..." : "Send"}</Text>
        </Pressable>
        {lastReply ? (
          <View style={styles.replyBox}>
            <Text style={styles.meta}>
              Routed to: {lastReply.target_agent} · Verified tool calls: {lastReply.tool_calls_count}
            </Text>
            <Text style={styles.body}>{lastReply.assistant_message.content}</Text>
          </View>
        ) : null}
      </View>

      <View style={styles.card}>
        <Text style={styles.sectionTitle}>Approval Center</Text>
        {approvalsQ.isLoading ? (
          <LoadingSkeleton />
        ) : (approvalsQ.data?.items.length ?? 0) === 0 ? (
          <EmptyState title="No approvals" description="Pending sensitive AI actions will appear here." />
        ) : (
          approvalsQ.data?.items.map((a) => (
            <View key={a.id} style={styles.itemRow}>
              <View style={{ flex: 1, gap: 4 }}>
                <Text style={styles.body}>{a.action_name}</Text>
                <StatusBadge status={a.status} />
              </View>
              {a.status === "PENDING_APPROVAL" ? (
                <View style={{ flexDirection: "row", gap: 6 }}>
                  <Pressable
                    onPress={() =>
                      decideMutation.mutate({ id: a.id, hash: a.action_hash, decision: "APPROVE" })
                    }
                    style={styles.approveBtn}
                  >
                    <Text style={styles.btnText}>Approve</Text>
                  </Pressable>
                  <Pressable
                    onPress={() =>
                      decideMutation.mutate({ id: a.id, hash: a.action_hash, decision: "REJECT" })
                    }
                    style={styles.rejectBtn}
                  >
                    <Text style={styles.btnText}>Reject</Text>
                  </Pressable>
                </View>
              ) : null}
            </View>
          ))
        )}
      </View>

      <View style={styles.card}>
        <Text style={styles.sectionTitle}>AI Memory Preferences</Text>
        <TextInput
          style={styles.input}
          placeholder="Add a non-sensitive preference (secrets blocked)"
          value={memText}
          onChangeText={setMemText}
        />
        <Pressable
          onPress={() => {
            if (memText.trim()) addMemory.mutate();
          }}
          style={styles.btn}
        >
          <Text style={styles.btnText}>Save Preference</Text>
        </Pressable>
        {(memoryQ.data?.items ?? []).map((m) => (
          <View key={m.id} style={styles.itemRow}>
            <Text style={[styles.body, { flex: 1 }]}>{m.content}</Text>
            <Pressable onPress={() => delMemory.mutate(m.id)}>
              <Text style={styles.errText}>Delete</Text>
            </Pressable>
          </View>
        ))}
      </View>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { padding: 20, gap: 14 },
  heading: { fontSize: 22, fontWeight: "700", color: designTokens.colors.textPrimary },
  sectionTitle: { fontSize: 16, fontWeight: "700", color: designTokens.colors.textPrimary },
  card: {
    backgroundColor: designTokens.colors.surface,
    borderRadius: designTokens.radii.md,
    borderWidth: 1,
    borderColor: designTokens.colors.border,
    padding: 16,
    gap: 10,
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
  approveBtn: { backgroundColor: designTokens.colors.income, paddingHorizontal: 10, paddingVertical: 6, borderRadius: 6 },
  rejectBtn: { backgroundColor: designTokens.colors.expense, paddingHorizontal: 10, paddingVertical: 6, borderRadius: 6 },
  btnText: { color: "#FFFFFF", fontWeight: "700", fontSize: 13 },
  replyBox: { backgroundColor: designTokens.colors.surfaceElevated, padding: 12, borderRadius: 8, gap: 4 },
  itemRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    paddingVertical: 8,
    borderBottomWidth: 1,
    borderBottomColor: designTokens.colors.surfaceElevated,
    gap: 8,
  },
  meta: { fontSize: 12, color: designTokens.colors.textSecondary },
  body: { fontSize: 14, color: designTokens.colors.textPrimary },
  errText: { color: designTokens.colors.expense, fontSize: 13 },
});

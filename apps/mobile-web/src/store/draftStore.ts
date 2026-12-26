import { create } from "zustand";

export interface OfflineTransactionDraft {
  id: string;
  accountId: string;
  txnType: "INCOME" | "EXPENSE" | "TRANSFER";
  amount: string;
  txnDate: string;
  description: string;
  createdAt: string;
}

interface DraftStoreState {
  drafts: OfflineTransactionDraft[];
  addDraft: (draft: OfflineTransactionDraft) => void;
  removeDraft: (id: string) => void;
  clearDrafts: () => void;
}

export const useDraftStore = create<DraftStoreState>((set) => ({
  drafts: [],
  addDraft: (draft) => set((state) => ({ drafts: [draft, ...state.drafts] })),
  removeDraft: (id) => set((state) => ({ drafts: state.drafts.filter((d) => d.id !== id) })),
  clearDrafts: () => set({ drafts: [] }),
}));

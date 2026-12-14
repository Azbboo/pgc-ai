"use client";

import { useQueryClient } from "@tanstack/react-query";
import { create } from "zustand";
import { useNotebook } from "@/hooks/useNotebook";
import { researchNotesApi, type ResearchNoteDraft } from "@/lib/researchNotesApi";
import { useAuthStore } from "@/stores/useAuthStore";

type SessionBook = { temporary: ResearchNoteDraft[]; saving: boolean };
const useSessionBook = create<SessionBook>(() => ({ temporary: [], saving: false }));

useAuthStore.subscribe((current, previous) => {
  if (current.authUser?.user_id !== previous.authUser?.user_id) {
    useSessionBook.setState({ temporary: [], saving: false });
  }
});

export function useReplayWriter() {
  const owner = useAuthStore(s => s.authUser?.user_id);
  const token = useAuthStore(s => s.accessToken);
  const client = useQueryClient();
  const saving = useSessionBook(s => s.saving);

  async function save(draft: ResearchNoteDraft) {
    const current = () => useAuthStore.getState().authUser?.user_id === owner;
    if (!current() || useSessionBook.getState().saving) return false;
    if (!owner && !token) {
      useSessionBook.setState(s => ({ temporary: [draft, ...s.temporary] }));
      return true;
    }
    if (!owner || !token) return false;
    useSessionBook.setState({ saving: true });
    try {
      const key = ["user", owner, "notebook"];
      await client.cancelQueries({ queryKey: key });
      if (!current()) return false;
      const result = await researchNotesApi.create(token, draft);
      if (!current()) return false;
      client.setQueryData(key, result);
      return true;
    } catch {
      return false;
    } finally {
      if (current()) useSessionBook.setState({ saving: false });
    }
  }
  return { owner, save, saving };
}

export function useReplayNotes() {
  const book = useNotebook();
  const temporary = useSessionBook(s => s.temporary);
  const owner = useAuthStore(s => s.authUser?.user_id);
  return { book, owner, entries: owner ? book.data?.notes ?? [] : temporary };
}

import type { QueryClient } from "@tanstack/react-query";
import { afterJournalCheck } from "@/components/alerts/checkJournal";
import { publishMemberChange } from "@/hooks/useMemberChanges";
import { useAuthStore } from "@/stores/useTerminalStore";
import type { Journal } from "./journal";

/** Every A-share book of one account shares a revision, including the aggregate view. */
export async function acceptJournal(cache: QueryClient, owner: string, data: Journal) {
  if (useAuthStore.getState().authUser?.user_id !== owner) return false;
  const { account } = data;
  const book = data.book_id ?? "main";
  const key = ["trade-journal", owner, account, book];
  await cache.cancelQueries({ queryKey: key });
  if (useAuthStore.getState().authUser?.user_id !== owner) return false;
  cache.setQueryData<Journal>(key, (old) => (old && old.revision > data.revision ? old : data));
  void cache.invalidateQueries({
    queryKey: ["trade-journal", owner, account],
    predicate: (q) => q.queryKey[3] !== book,
  });
  for (const area of ["capital-balance", "close-preparation"])
    void cache.invalidateQueries({ queryKey: [area, owner] });
  publishMemberChange(owner, "journal");
  afterJournalCheck(cache, owner, data.discipline_check);
  return true;
}

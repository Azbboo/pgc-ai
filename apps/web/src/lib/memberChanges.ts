import { useAuthStore } from "@/stores/useAuthStore";
import { isReadOnlySession } from "./authSession";
import { request, type RequestOptions } from "./httpClient";

export type Change = "book" | "plans" | "journal" | "ranking" | "research" | "advisor" | "alerts";
export const openChannels = new Map<string, BroadcastChannel>();
export const current = (owner: string) => useAuthStore.getState().authUser?.user_id === owner;
export const channelName = (owner: string) => "pgc-personal:" + owner;

// The message is a hint only. Each window reads fresh records using its own active session.
export function publishMemberChange(owner: string | undefined, area: Change) {
  if (!owner || !current(owner) || typeof BroadcastChannel === "undefined") return;
  let channel: BroadcastChannel | undefined;
  try {
    const own = openChannels.get(owner);
    if (own) return own.postMessage(area);
    channel = new BroadcastChannel(channelName(owner));
    channel.postMessage(area);
  } catch {
    // Browsers blocking cross-window storage can still use local invalidation.
  } finally {
    channel?.close();
  }
}

/** A confirmed change to the personal lists invalidates other tabs. Never echo the session or the payload. */
export async function saveMemberList<T>(path: string, options: RequestOptions): Promise<T> {
  const before = useAuthStore.getState();
  const owner = before.authUser?.user_id;
  const startGeneration = before.generation;
  if (isReadOnlySession(before.authUser, options.token) || !owner || !options.token || before.accessToken !== options.token)
    throw new Error("请登录个人账户后再试");
  const result = await request<T>(path, options);
  const after = useAuthStore.getState();
  if (
    !after.accessToken ||
    after.authUser?.user_id !== owner ||
    after.generation !== startGeneration ||
    isReadOnlySession(after.authUser, after.accessToken)
  ) {
    throw new Error("账户已切换");
  }
  publishMemberChange(owner, "book");
  return result;
}

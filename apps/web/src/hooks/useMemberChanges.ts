"use client";

import { useEffect } from "react";
import { useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

import { type Change, channelName, current, openChannels, publishMemberChange } from "@/lib/memberChanges";
export { publishMemberChange };

export async function refreshMemberViews(client: QueryClient, owner: string, area: Change) {
  if (!current(owner)) return;
  if (area === "plans" || area === "alerts" || area === "book")
    void client.invalidateQueries({ queryKey: ["today-plan-desk", owner] });
  if (area !== "ranking") void client.invalidateQueries({ queryKey: ["close-preparation", owner] });
  if (area !== "advisor" && area !== "ranking" && area !== "research")
    void client.invalidateQueries({ queryKey: ["research-events", owner, "decisions"] });
  if (area === "advisor") {
    await Promise.all([
      client.invalidateQueries({ queryKey: ["advisor", owner] }),
      client.invalidateQueries({
        predicate: (q) =>
          q.queryKey[2] === owner && (q.queryKey[0] === "agent" || q.queryKey[0] === "stock-verdict"),
      }),
      refreshMemberViews(client, owner, "book"),
      refreshMemberViews(client, owner, "plans"),
    ]);
    return;
  }
  if (area === "book" || area === "alerts") {
    void client.invalidateQueries({ queryKey: ["member-inbox", owner] });
    if (area === "alerts") {
      await client.invalidateQueries({ queryKey: ["us-night", owner] });
      return;
    }
  }
  if (area === "book") {
    await client.invalidateQueries({ queryKey: ["user", "session-bundle", owner] });
    return;
  }
  if (area === "research") {
    await Promise.all([
      client.invalidateQueries({ queryKey: ["user", owner] }),
      client.invalidateQueries({ queryKey: ["research-events", owner] }),
    ]);
    return;
  }
  const keys =
    area === "ranking"
      ? ["screen-ranking"]
      : area === "plans"
        ? ["personal-plans", "plan-history", "trade-journal"]
        : [
            "trade-journal",
            "member-inbox",
            "capital",
            "capital-balance",
            "us-trades",
            "us-rules",
            "us-night",
          ];
  await Promise.all(keys.map((key) => client.invalidateQueries({ queryKey: [key, owner] })));
}

export function useMemberChanges() {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const client = useQueryClient();
  useEffect(() => {
    if (!owner) return;
    let timer: number | undefined;
    let publish = false;
    let scheduled: Change = "journal";
    const queue = (area: Change, outgoing: boolean) => {
      if (!current(owner)) return;
      if (area === "plans") scheduled = area;
      publish ||= outgoing;
      if (timer !== undefined) return;
      timer = window.setTimeout(() => {
        timer = undefined;
        if (publish) publishMemberChange(owner, scheduled);
        void refreshMemberViews(client, owner, scheduled);
        publish = false;
        scheduled = "journal";
      }, 80);
    };
    const unsubscribe = useTerminalStore.subscribe((s, prev) => {
      if (s.researchPool !== prev.researchPool || s.slots !== prev.slots || s.sopPicks !== prev.sopPicks)
        queue("plans", true);
    });
    let channel: BroadcastChannel | undefined;
    try {
      channel = new BroadcastChannel(channelName(owner));
      openChannels.set(owner, channel);
      channel.onmessage = ({ data }) => {
        if (data === "alerts") void refreshMemberViews(client, owner, "alerts");
        if (data === "advisor") void refreshMemberViews(client, owner, "advisor");
        if (data === "book") void refreshMemberViews(client, owner, "book");
        if (data === "research") void refreshMemberViews(client, owner, "research");
        if (data === "ranking") void refreshMemberViews(client, owner, "ranking");
        if (data === "plans" || data === "journal") queue(data, false);
      };
    } catch {
      // The Zustand subscription is sufficient in a standalone window.
    }
    return () => {
      window.clearTimeout(timer);
      if (openChannels.get(owner) === channel) openChannels.delete(owner);
      channel?.close();
      unsubscribe();
    };
  }, [client, owner]);
}

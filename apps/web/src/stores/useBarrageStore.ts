"use client";

import { create } from "zustand";
import type {
  ApiBarrageFeedResponse, ApiBarrageHotSymbol, ApiBarrageMention,
  ApiBarrageMessageItem, ApiBarrageReactResponse,
} from "@pgc-ai/api-contract";
import type { BarrageChannel } from "@/lib/barrageApi";

export const BARRAGE_PREFS_KEY = "pgc_barrage_prefs_v1";
export interface BarragePreferences {
  mode: "overlay" | "drawer" | "off";
  lanes: 1 | 2 | 3;
  opacity: 0.6 | 0.8 | 0.85 | 0.95;
  channelScope: "FOLLOW" | BarrageChannel;
}

export type FloatingBarrage = { item: ApiBarrageMessageItem; lane: number };
type Reaction = Omit<ApiBarrageReactResponse, "liked_by_me"> & { liked_by_me?: boolean };

function preferences(value: Partial<BarragePreferences>): BarragePreferences {
  const { mode, lanes, opacity, channelScope } = value;
  return {
    mode: mode === "drawer" || mode === "off" ? mode : "overlay",
    lanes: lanes === 1 || lanes === 3 ? lanes : 2,
    opacity: opacity === 0.6 || opacity === 0.8 || opacity === 0.95 ? opacity : 0.85,
    channelScope: channelScope === "CN_A" || channelScope === "US" || channelScope === "ALL"
      ? channelScope : "FOLLOW",
  };
}

function readPreferences() {
  try {
    return preferences(JSON.parse(localStorage.getItem(BARRAGE_PREFS_KEY) || "{}"));
  } catch {
    return preferences({});
  }
}

function session() {
  return {
    drawerOpen: false, enabled: true, connected: false, onlineCount: 0,
    mutedUntil: null as string | null, muteReason: "",
    symbolFilter: null as ApiBarrageMention | null,
    hotSymbols: [] as ApiBarrageHotSymbol[],
    items: [] as ApiBarrageMessageItem[],
    floatingQueue: [] as FloatingBarrage[],
    feedError: false,
    feedChannel: null as BarrageChannel | null,
  };
}

type Store = BarragePreferences & ReturnType<typeof session> & {
  setPreferences: (patch: Partial<BarragePreferences>) => void;
  openDrawer: () => void;
  closeDrawer: () => void;
  toggleDrawer: () => void;
  setSymbolFilter: (symbol: ApiBarrageMention | null) => void;
  hydrateFeed: (feed: ApiBarrageFeedResponse) => void;
  pushIncoming: (item: ApiBarrageMessageItem, float?: boolean) => void;
  applyReaction: (event: Reaction) => void;
  removeMessage: (id: string) => void;
  finishFlight: (id: string) => void;
  setEnabled: (enabled: boolean) => void;
  resetSession: () => void;
};

export function inChannel(channel: BarrageChannel, incoming: BarrageChannel) {
  return channel === "ALL" || incoming === "ALL" || incoming === channel;
}

export function mentionsStock(item: ApiBarrageMessageItem, symbol?: string) {
  return !symbol || item.symbol === symbol || item.mentions.some((entry) => entry.symbol === symbol);
}

// Leave the visible capsule in each lane undisturbed when a burst fills the queue.
function enqueue(state: Store, item: ApiBarrageMessageItem) {
  const queue = state.floatingQueue.slice();
  const counts = Array<number>(state.lanes).fill(0);
  for (const entry of queue) counts[entry.lane]++;
  if (queue.length >= 12) {
    const waiting = queue.findIndex(({ lane }, i) => queue.findIndex((entry) => entry.lane === lane) < i);
    const [removed] = queue.splice(waiting, 1);
    counts[removed.lane]--;
  }
  const lane = counts.indexOf(Math.min(...counts));
  return [...queue, { item, lane }];
}

export const useBarrageStore = create<Store>((set, get) => ({
  ...readPreferences(),
  ...session(),
  setPreferences(patch) {
    const current = get();
    const prefs = preferences({ ...current, ...patch });
    // Only preference changes touch storage. Incoming messages never serialize session data.
    try {
      localStorage.setItem(BARRAGE_PREFS_KEY, JSON.stringify(prefs));
    } catch { /* Restricted browser storage. Keep the in-memory preference. */ }
    set({
      ...prefs,
      ...(prefs.mode !== "overlay" || prefs.lanes !== current.lanes ? { floatingQueue: [] } : {}),
      ...(prefs.channelScope !== current.channelScope
        ? { symbolFilter: null, items: [], hotSymbols: [], floatingQueue: [] } : {}),
      ...(prefs.mode === "off" ? { ...session(), drawerOpen: current.drawerOpen, enabled: current.enabled } : {}),
    });
  },
  openDrawer: () => set({ drawerOpen: true }),
  closeDrawer: () => set({ drawerOpen: false }),
  toggleDrawer: () => set((s) => ({ drawerOpen: !s.drawerOpen })),
  setSymbolFilter: (symbolFilter) => set({ symbolFilter }),
  hydrateFeed: (feed) => set({
    feedChannel: feed.channel, feedError: false, enabled: feed.enabled, onlineCount: feed.online_count,
    mutedUntil: feed.muted_until, muteReason: feed.mute_reason, hotSymbols: feed.hot_symbols.slice(0, 5),
    items: feed.items.slice(0, 50), ...(!feed.enabled ? { floatingQueue: [] } : {}),
  }),
  pushIncoming: (item, float = true) => set((s) => {
    if (s.mode === "off" || !s.enabled || (s.feedChannel && !inChannel(s.feedChannel, item.channel)) ||
        s.items.some((entry) => entry.message_id === item.message_id) ||
        s.floatingQueue.some((entry) => entry.item.message_id === item.message_id)) return s;
    return {
      items: [item, ...s.items].slice(0, 50),
      ...(s.mode === "overlay" && float ? { floatingQueue: enqueue(s, item) } : {}),
    };
  }),
  applyReaction: ({ message_id, like_count, liked_by_me }) => set((s) => {
    const update = (item: ApiBarrageMessageItem) => item.message_id !== message_id ? item :
      { ...item, like_count, liked_by_me: liked_by_me ?? item.liked_by_me };
    return {
      items: s.items.map(update),
      floatingQueue: s.floatingQueue.map(({ item, lane }) => ({ item: update(item), lane })),
    };
  }),
  removeMessage: (id) => set((s) => ({
    items: s.items.filter((entry) => entry.message_id !== id),
    floatingQueue: s.floatingQueue.filter(({ item }) => item.message_id !== id),
  })),
  finishFlight: (id) => set((s) => ({
    floatingQueue: s.floatingQueue.filter(({ item }) => item.message_id !== id),
  })),
  setEnabled: (enabled) => set({ enabled, ...(!enabled ? { floatingQueue: [] } : {}) }),
  resetSession: () => set(session()),
}));

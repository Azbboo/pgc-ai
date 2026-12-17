"use client";

import { create } from "zustand";
import type {
  ApiBarrageFeedResponse, ApiBarrageHotSymbol, ApiBarrageMention,
  ApiBarrageMessageItem, ApiBarrageReactResponse,
} from "@pgc-ai/api-contract";
import type { BarrageChannel, BarrageSource } from "@/lib/barrageApi";

export const BARRAGE_PREFS_KEY = "pgc_barrage_prefs_v1";
export const BARRAGE_MOBILE_QUERY = "(max-width: 639px)";
export interface BarragePreferences {
  mode: "overlay" | "drawer" | "off";
  lanes: 1 | 2 | 3 | 12;
  opacity: 0.6 | 0.8 | 0.85 | 0.95;
  channelScope: "FOLLOW" | BarrageChannel;
  showStrategySignals: boolean;
}

export type FloatingBarrage = {
  item: ApiBarrageMessageItem;
  lane: number;
  delayMs: number;
  releaseAt: number;
  durationSec: number;
};
type Reaction = Omit<ApiBarrageReactResponse, "liked_by_me"> & { liked_by_me?: boolean };
type LocalReaction = Pick<ApiBarrageReactResponse, "like_count" | "liked_by_me"> & { seq: number };
type BarrageConfig = { enabled?: boolean; strategySignalsEnabled?: boolean };
const sessionHistoryLimit = 200;

function preferences(value: Partial<BarragePreferences>): BarragePreferences {
  const { mode, lanes, opacity, channelScope } = value;
  const normalizedLanes =
    lanes === 1 || lanes === 3 || lanes === 12 ? lanes : (lanes as number) === 6 ? 12 : 2;
  return {
    mode: mode === "drawer" || mode === "off" ? mode : "overlay",
    lanes: normalizedLanes,
    opacity: opacity === 0.6 || opacity === 0.8 || opacity === 0.95 ? opacity : 0.85,
    channelScope: channelScope === "CN_A" || channelScope === "US" || channelScope === "ALL"
      ? channelScope : "FOLLOW",
    showStrategySignals: value.showStrategySignals !== false,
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
    strategySignalsEnabled: true, sourceFilter: "ALL" as BarrageSource,
    mutedUntil: null as string | null, muteReason: "",
    symbolFilter: null as ApiBarrageMention | null,
    hotSymbols: [] as ApiBarrageHotSymbol[],
    items: [] as ApiBarrageMessageItem[],
    floatingQueue: [] as FloatingBarrage[],
    floatedIds: [] as string[],
    reactionSeq: 0,
    localReactions: {} as Record<string, LocalReaction>,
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
  setSourceFilter: (sourceFilter: BarrageSource) => void;
  hydrateFeed: (feed: ApiBarrageFeedResponse) => void;
  pushIncoming: (item: ApiBarrageMessageItem, float?: boolean) => void;
  applyReaction: (event: Reaction) => void;
  removeMessage: (id: string) => void;
  finishFlight: (id: string) => void;
  setConfig: (patch: BarrageConfig) => void;
  setEnabled: (enabled: boolean) => void;
  resetSession: () => void;
};

export function inChannel(channel: BarrageChannel, incoming: BarrageChannel) {
  return channel === "ALL" || incoming === "ALL" || incoming === channel;
}

export function mentionsStock(item: ApiBarrageMessageItem, symbol?: string) {
  return !symbol || item.symbol === symbol || item.mentions.some((entry) => entry.symbol === symbol);
}

function inSource(source: BarrageSource, item: ApiBarrageMessageItem) {
  return source === "ALL" || source === (item.stance === "SIGNAL" ? "SIGNAL" : "TRADER");
}

function withoutSignals(queue: FloatingBarrage[]) {
  return queue.filter(({ item }) => item.stance !== "SIGNAL");
}

function configured(state: Store, patch: BarrageConfig) {
  const enabled = patch.enabled ?? state.enabled;
  const strategySignalsEnabled = patch.strategySignalsEnabled ?? state.strategySignalsEnabled;
  return {
    enabled, strategySignalsEnabled,
    floatingQueue: !enabled ? [] : strategySignalsEnabled ? state.floatingQueue : withoutSignals(state.floatingQueue),
  };
}

export function barrageLaneCount(lanes: BarragePreferences["lanes"], mobile: boolean) {
  return mobile ? Math.min(lanes, lanes === 12 ? 4 : 2) : lanes;
}

// Schedule on the displayed lanes so simultaneous signals never share a mobile track.
function enqueue(state: Store, item: ApiBarrageMessageItem) {
  const now = Date.now();
  const mobile = typeof window !== "undefined" && !!window.matchMedia?.(BARRAGE_MOBILE_QUERY).matches;
  const lanes = barrageLaneCount(state.lanes, mobile);
  const limit = state.lanes >= 6 ? 48 : 16;
  const queue = state.floatingQueue.slice();
  if (queue.length >= limit) {
    let dropIdx = -1;
    for (let i = queue.length - 1; i >= 0; i--) {
      if (queue[i].delayMs > 0) {
        dropIdx = i;
        break;
      }
    }
    queue.splice(dropIdx >= 0 ? dropIdx : 0, 1);
  }
  const laneReady = Array<number>(lanes).fill(now);
  for (const entry of queue) {
    const lane = entry.lane % lanes;
    laneReady[lane] = Math.max(laneReady[lane], entry.releaseAt);
  }
  let lane = 0;
  for (let i = 1; i < lanes; i++) {
    if (laneReady[i] < laneReady[lane]) lane = i;
  }
  const startAt = Math.max(now, laneReady[lane]);
  const textWeight =
    item.content.length +
    (item.symbol_name ? item.symbol_name.length + 7 : 0) +
    (item.like_count > 0 ? 4 : 0);
  const durationSec = Number((13.5 + Math.min(4.5, item.content.length / 14)).toFixed(2));
  // A full-width capsule clears the right edge halfway through its flight.
  const clearanceMs = Math.round(mobile ? durationSec * 500 : 3200 + Math.min(3600, textWeight * 65));
  return [...queue, { item, lane, delayMs: Math.max(0, startAt - now), releaseAt: startAt + clearanceMs, durationSec }];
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
      ...(current.showStrategySignals && !prefs.showStrategySignals
        ? { floatingQueue: withoutSignals(current.floatingQueue) } : {}),
      ...(prefs.mode !== "overlay" || prefs.lanes !== current.lanes ? { floatingQueue: [] } : {}),
      ...(prefs.channelScope !== current.channelScope
        ? { symbolFilter: null, items: [], hotSymbols: [], floatingQueue: [] } : {}),
      ...(prefs.mode === "off" ? {
        ...session(), drawerOpen: current.drawerOpen, enabled: current.enabled,
        strategySignalsEnabled: current.strategySignalsEnabled,
      } : {}),
    });
  },
  openDrawer: () => set({ drawerOpen: true }),
  closeDrawer: () => set({ drawerOpen: false }),
  toggleDrawer: () => set((s) => ({ drawerOpen: !s.drawerOpen })),
  setSymbolFilter: (symbolFilter) => set({ symbolFilter }),
  setSourceFilter: (sourceFilter) => set((s) => s.sourceFilter === sourceFilter ? s : {
    sourceFilter, items: s.items.filter((item) => inSource(sourceFilter, item)), feedError: false,
  }),
  hydrateFeed: (feed) => set((s) => ({
    ...configured(s, { enabled: feed.enabled, strategySignalsEnabled: feed.strategy_signals_enabled ?? true }),
    feedChannel: feed.channel, feedError: false, onlineCount: feed.online_count,
    mutedUntil: feed.muted_until, muteReason: feed.mute_reason, hotSymbols: feed.hot_symbols.slice(0, 5),
    items: feed.items.filter((item) => inSource(s.sourceFilter, item)).slice(0, 50),
  })),
  pushIncoming: (item, float = true) => set((s) => {
    if (s.mode === "off" || !s.enabled || (s.feedChannel && !inChannel(s.feedChannel, item.channel))) return s;
    // A snapshot can fill the drawer before the first broadcast, and filters can hide a live capsule.
    const id = item.message_id;
    const showInFeed = inSource(s.sourceFilter, item) && !s.items.some((entry) => entry.message_id === id);
    const alreadyFloated = s.floatedIds.includes(id) || s.floatingQueue.some((entry) => entry.item.message_id === id);
    const showOnScreen = s.mode === "overlay" && float && !alreadyFloated &&
      (item.stance !== "SIGNAL" || (s.showStrategySignals && s.strategySignalsEnabled));
    if (!showInFeed && !showOnScreen) return s;
    return {
      ...(showInFeed ? { items: [item, ...s.items].slice(0, 50) } : {}),
      ...(showOnScreen ? {
        floatingQueue: enqueue(s, item),
        floatedIds: [...s.floatedIds, id].slice(-sessionHistoryLimit),
      } : {}),
    };
  }),
  applyReaction: ({ message_id, like_count, liked_by_me }) => set((s) => {
    if (s.mode === "off") return s;
    const update = (item: ApiBarrageMessageItem) => item.message_id !== message_id ? item :
      { ...item, like_count, liked_by_me: liked_by_me ?? item.liked_by_me };
    const changes = {
      items: s.items.map(update),
      floatingQueue: s.floatingQueue.map((entry) => ({ ...entry, item: update(entry.item) })),
    };
    if (liked_by_me === undefined) return changes;
    const reactionSeq = s.reactionSeq + 1;
    const localReactions = { ...s.localReactions, [message_id]: { like_count, liked_by_me, seq: reactionSeq } };
    const ids = Object.keys(localReactions);
    if (ids.length > sessionHistoryLimit) {
      const oldest = ids.reduce((a, b) => localReactions[a].seq < localReactions[b].seq ? a : b);
      delete localReactions[oldest];
    }
    return { ...changes, localReactions, reactionSeq };
  }),
  removeMessage: (id) => set((s) => ({
    items: s.items.filter((entry) => entry.message_id !== id),
    floatingQueue: s.floatingQueue.filter(({ item }) => item.message_id !== id),
  })),
  finishFlight: (id) => set((s) => ({
    floatingQueue: s.floatingQueue.filter(({ item }) => item.message_id !== id),
  })),
  setConfig: (patch) => set((s) => configured(s, patch)),
  setEnabled: (enabled) => get().setConfig({ enabled }),
  resetSession: () => set(session()),
}));

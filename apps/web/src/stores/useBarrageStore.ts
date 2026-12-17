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
type Reaction = Omit<ApiBarrageReactResponse, "liked_by_me"> & {
  liked_by_me?: boolean;
  baseWsSeq?: number;
  baseLoadSeq?: number;
};
type ReactionState = {
  like_count?: number;
  liked_by_me?: boolean;
  localSeq: number;
  countSeq: number;
  wsSeq: number;
  wsHistory?: Array<{ seq: number; count: number }>;
  hydrateLoadSeq?: number;
  touchSeq: number;
};
type ReactionPatch = { message_id: string } & Partial<Omit<ReactionState, "touchSeq">>;
type BarrageConfig = { enabled?: boolean; strategySignalsEnabled?: boolean };
const sessionHistoryLimit = 200;
const wsHistoryLimit = 16;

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
    countSeq: 0,
    loadSeq: 0,
    reconcileSeq: 0,
    reconcileId: null as string | null,
    touchSeq: 0,
    reactions: {} as Record<string, ReactionState>,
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
  beginFeedLoad: () => number;
  hydrateFeed: (feed: ApiBarrageFeedResponse, loadSeq?: number, preserveRows?: boolean) => void;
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

function mapChanged<T>(items: T[], update: (item: T) => T) {
  const next = items.map(update);
  return next.some((item, i) => item !== items[i]) ? next : items;
}

// Cache reads and snapshots refresh recency without advancing the local or broadcast clocks.
function rememberReactions(state: Store, patches: ReactionPatch[]) {
  if (!patches.length) return {};
  const reactions = { ...state.reactions };
  let touchSeq = state.touchSeq;
  for (const { message_id, ...patch } of patches) {
    const previous = reactions[message_id] ?? { localSeq: 0, countSeq: 0, wsSeq: 0 };
    reactions[message_id] = { ...previous, ...patch, touchSeq: ++touchSeq };
  }
  const ids = Object.keys(reactions);
  if (ids.length > sessionHistoryLimit) {
    ids.sort((a, b) => reactions[a].touchSeq - reactions[b].touchSeq);
    for (const id of ids.slice(0, -sessionHistoryLimit)) delete reactions[id];
  }
  return { reactions, touchSeq };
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
  beginFeedLoad: () => {
    const loadSeq = get().loadSeq + 1;
    set({ loadSeq });
    return loadSeq;
  },
  hydrateFeed: (feed, loadSeq, preserveRows = false) => set((s) => {
    const config = configured(s, { enabled: feed.enabled, strategySignalsEnabled: feed.strategy_signals_enabled ?? true });
    // Background refreshes can update an overlay-only message but never change drawer membership.
    const existing = preserveRows ? new Set([
      ...s.items.map((item) => item.message_id), ...config.floatingQueue.map(({ item }) => item.message_id),
    ]) : null;
    // A targeted snapshot can finish after its capsule has left the screen.
    if (existing && loadSeq !== undefined && s.reconcileId) existing.add(s.reconcileId);
    const rows = existing ? feed.items.filter((item) => existing.has(item.message_id))
      : feed.items.filter((item) => inSource(s.sourceFilter, item)).slice(0, 50);
    const items = rows.map((item) => item.like_count === 0 && item.liked_by_me ? { ...item, liked_by_me: false } : item);
    const visible = new Map(items.map((item) => [item.message_id, item]));
    const patches = items.map(({ message_id, liked_by_me, like_count }) => ({
      message_id, liked_by_me, like_count,
      ...(loadSeq === undefined ? {} : { hydrateLoadSeq: Math.max(s.reactions[message_id]?.hydrateLoadSeq ?? 0, loadSeq) }),
    }));
    function sync(item: ApiBarrageMessageItem) {
      const row = visible.get(item.message_id);
      if (!row) return item;
      const { liked_by_me, like_count } = row;
      const is_self = preserveRows ? item.is_self : row.is_self;
      if (item.liked_by_me === liked_by_me && item.like_count === like_count && item.is_self === is_self) return item;
      return { ...item, liked_by_me, like_count, is_self };
    }
    return {
      ...config, ...rememberReactions(s, patches),
      ...(preserveRows ? {} : { feedChannel: feed.channel, feedError: false, onlineCount: feed.online_count }),
      mutedUntil: feed.muted_until, muteReason: feed.mute_reason, hotSymbols: feed.hot_symbols.slice(0, 5),
      items: preserveRows ? mapChanged(s.items, sync) : items,
      floatingQueue: mapChanged(config.floatingQueue, (entry) => {
        const item = sync(entry.item);
        return item === entry.item ? entry : { ...entry, item };
      }),
    };
  }),
  pushIncoming: (item, float = true) => set((s) => {
    if (s.mode === "off" || !s.enabled || (s.feedChannel && !inChannel(s.feedChannel, item.channel))) return s;
    // A snapshot can fill the drawer before the first broadcast, and filters can hide a live capsule.
    const id = item.message_id;
    const row = s.items.find((entry) => entry.message_id === id);
    const capsule = s.floatingQueue.find((entry) => entry.item.message_id === id);
    const showInFeed = inSource(s.sourceFilter, item) && !row;
    const alreadyFloated = s.floatedIds.includes(id) || !!capsule;
    const showOnScreen = s.mode === "overlay" && float && !alreadyFloated &&
      (item.stance !== "SIGNAL" || (s.showStrategySignals && s.strategySignalsEnabled));
    if (!showInFeed && !showOnScreen) return s;
    const existing = row ?? capsule?.item;
    const known = s.reactions[id];
    const like_count = known?.like_count ?? existing?.like_count ?? item.like_count;
    const hydrated = {
      ...item,
      is_self: item.is_self || existing?.is_self || false,
      like_count,
      liked_by_me: like_count === 0 ? false : (known?.liked_by_me ?? existing?.liked_by_me ?? item.liked_by_me),
    };
    return {
      ...(known ? rememberReactions(s, [{ message_id: id }]) : {}),
      ...(showInFeed ? { items: [hydrated, ...s.items].slice(0, 50) } : {}),
      ...(showOnScreen ? {
        floatingQueue: enqueue(s, hydrated),
        floatedIds: [...s.floatedIds, id].slice(-sessionHistoryLimit),
      } : {}),
    };
  }),
  applyReaction: ({ message_id, like_count, liked_by_me, baseWsSeq, baseLoadSeq }) => set((s) => {
    if (s.mode === "off") return s;
    const prev = s.reactions[message_id];
    const existingCount = prev?.like_count;
    const local = liked_by_me !== undefined;
    if (liked_by_me && baseWsSeq !== undefined) {
      const events = (prev?.wsHistory ?? []).filter((event) => event.seq > baseWsSeq);
      const own = events.findIndex((event) => event.count === like_count);
      const zeroAfterOwn = own >= 0 && events.slice(own + 1).some((event) => event.count === 0);
      const latest = events.at(-1)?.count;
      // A zero after the matching broadcast cancels this like, even if its receipt is still in flight.
      if (zeroAfterOwn && latest === 0) return s;
      const postClickZeroSnap = baseLoadSeq !== undefined && (prev?.hydrateLoadSeq ?? 0) > baseLoadSeq &&
        existingCount === 0 && prev?.liked_by_me === false && latest === 0;
      // Public counts cannot identify who liked again, or whether the matching broadcast was missed.
      if ((zeroAfterOwn && (latest ?? 0) > 0) || postClickZeroSnap) {
        return { reconcileSeq: s.reconcileSeq + 1, reconcileId: message_id };
      }
    }
    // Public totals can fall as well as rise. An acknowledged like still requires at least one.
    const hasNewerWsCount = local && baseWsSeq !== undefined && (prev?.wsSeq ?? 0) > baseWsSeq &&
      existingCount !== undefined && (!liked_by_me || existingCount >= 1);
    const count = hasNewerWsCount ? existingCount : like_count;
    const choice = count === 0 ? false : liked_by_me;
    const countSeq = hasNewerWsCount ? s.countSeq : s.countSeq + 1;
    const reactionSeq = local ? s.reactionSeq + 1 : s.reactionSeq;
    const patch = {
      message_id,
      ...(hasNewerWsCount ? {} : { like_count: count, countSeq }),
      ...(choice === undefined ? {} : { liked_by_me: choice }),
      ...(local ? { localSeq: reactionSeq } : {
        wsSeq: countSeq,
        wsHistory: [...(prev?.wsHistory ?? []), { seq: countSeq, count }].slice(-wsHistoryLimit),
      }),
    };
    function update(item: ApiBarrageMessageItem) {
      const liked = choice ?? item.liked_by_me;
      if (item.message_id !== message_id || (item.like_count === count && item.liked_by_me === liked)) return item;
      return { ...item, like_count: count, liked_by_me: liked };
    }
    return {
      ...rememberReactions(s, [patch]), reactionSeq, countSeq,
      items: mapChanged(s.items, update),
      floatingQueue: mapChanged(s.floatingQueue, (entry) => {
        const item = update(entry.item);
        return item === entry.item ? entry : { ...entry, item };
      }),
    };
  }),
  removeMessage: (id) => set((s) => {
    const reactions = { ...s.reactions };
    delete reactions[id];
    return {
      reactions,
      items: s.items.filter((entry) => entry.message_id !== id),
      floatingQueue: s.floatingQueue.filter(({ item }) => item.message_id !== id),
    };
  }),
  finishFlight: (id) => set((s) => ({
    floatingQueue: s.floatingQueue.filter(({ item }) => item.message_id !== id),
  })),
  setConfig: (patch) => set((s) => configured(s, patch)),
  setEnabled: (enabled) => get().setConfig({ enabled }),
  resetSession: () => set(session()),
}));

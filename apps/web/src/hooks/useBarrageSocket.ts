"use client";

import { useEffect } from "react";
import type { ApiBarrageMessageItem } from "@pgc-ai/api-contract";
import { barrageApi, type BarrageChannel } from "@/lib/barrageApi";
import { checkSocketPasswordRequirement, resolveWsBase } from "@/lib/httpClient";
import { inChannel, mentionsStock, useBarrageStore } from "@/stores/useBarrageStore";
import { performLocalLogout, useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

type Frame =
  | { type: "barrage_ready"; enabled: boolean; strategy_signals_enabled?: boolean; online_count: number }
  | { type: "pong"; online_count: number }
  | { type: "barrage_config"; enabled?: boolean; strategy_signals_enabled?: boolean }
  | { type: "force_logout"; reason: string }
  | { type: "barrage_new"; channel: BarrageChannel; item: ApiBarrageMessageItem }
  | { type: "barrage_react"; channel: BarrageChannel; message_id: string; like_count: number }
  | { type: "barrage_delete"; channel: BarrageChannel; message_id: string };

const state = useBarrageStore.getState;
const update = useBarrageStore.setState;
const backoff = [2000, 5000, 10000];

function channel(): BarrageChannel {
  const scope = state().channelScope;
  return scope === "FOLLOW" ? useTerminalStore.getState().marketMode : scope;
}

// One connection per visible session. Changing sheets, days or filters only changes the subscription.
export function connectBarrage() {
  let socket: WebSocket | null = null;
  let heartbeat: number | undefined;
  let retry: number | undefined;
  let refresh: number | undefined;
  let request: AbortController | null = null;
  let failures = 0;
  let stopped = false;
  let waitingForToken = false;
  let pending: {
    deleted: Set<string>; counts: Map<string, number>; online?: number;
    enabled?: boolean; strategySignalsEnabled?: boolean;
  } | null = null;

  function disconnect() {
    window.clearInterval(heartbeat);
    window.clearTimeout(retry);
    window.clearTimeout(refresh);
    refresh = undefined;
    request?.abort();
    request = null;
    pending = null;
    const old = socket;
    socket = null;
    old?.close();
    update({ connected: false, onlineCount: 0, floatingQueue: [] });
  }

  async function load(metadataOnly = false) {
    if (stopped || !state().connected || !socket || (metadataOnly && request)) return;
    request?.abort();
    const controller = new AbortController();
    request = controller;
    const active = channel();
    const symbol = state().symbolFilter?.symbol;
    const source = state().sourceFilter;
    const startReactionSeq = state().reactionSeq;
    const before = new Map(state().items.map((item) => [item.message_id, item]));
    pending = { deleted: new Set(), counts: new Map() };
    try {
      const feed = await barrageApi.getRecent({ channel: active, symbol, source, signal: controller.signal });
      if (controller.signal.aborted || !pending || feed.channel !== active || state().sourceFilter !== source) return;
      const enabled = pending.enabled ?? feed.enabled;
      const strategySignalsEnabled = pending.strategySignalsEnabled ??
        feed.strategy_signals_enabled ?? state().strategySignalsEnabled;
      if (metadataOnly) {
        state().setConfig({ enabled, strategySignalsEnabled });
        update({ hotSymbols: feed.hot_symbols.slice(0, 5), mutedUntil: feed.muted_until, muteReason: feed.mute_reason });
        return;
      }
      // A snapshot may arrive after broadcasts or our own post. Preserve those changes,
      // including deletes for rows we had not received when the delete arrived.
      const live = new Map(state().items.map((item) => [item.message_id, item]));
      const added = state().items.filter((item) => !before.has(item.message_id) && mentionsStock(item, symbol));
      const rows = feed.items.filter(({ message_id: id }) => !pending?.deleted.has(id) &&
        !(before.has(id) && !live.has(id)) && !(live.has(id) && !before.has(id)));
      // An echo may also have added the capsule to the drawer while the request was pending.
      const items = [...added, ...rows].map((item) => {
        const id = item.message_id;
        const local = state().localReactions[id];
        if (local && local.seq > startReactionSeq) {
          return { ...item, liked_by_me: local.liked_by_me, like_count: pending?.counts.get(id) ?? local.like_count };
        }
        const latest = live.get(id);
        if (latest && latest !== before.get(id)) return latest;
        return { ...item, like_count: pending?.counts.get(id) ?? item.like_count };
      });
      state().hydrateFeed({
        ...feed, enabled, strategy_signals_enabled: strategySignalsEnabled, online_count: pending.online ?? feed.online_count,
        items,
      });
    } catch {
      if (!controller.signal.aborted && !metadataOnly) update({ feedError: true });
    } finally {
      if (request === controller) {
        request = null;
        pending = null;
      }
    }
  }

  function refreshHot() {
    if (refresh !== undefined) return;
    refresh = window.setTimeout(() => {
      refresh = undefined;
      if (request) refreshHot();
      else void load(true);
    }, 1500);
  }

  function subscribe() {
    if (stopped) return;
    const active = channel();
    if (active !== state().feedChannel) {
      update({ feedChannel: active, items: [], hotSymbols: [], floatingQueue: [], symbolFilter: null });
    }
    if (socket?.readyState !== WebSocket.OPEN || !state().connected) return;
    socket.send(JSON.stringify({ type: "channel", channel: active }));
    void load();
  }

  function expired() {
    stopped = true;
    disconnect();
    performLocalLogout();
    useTerminalStore.getState().pushToast({ title: "登录状态已失效，请重新登录", tone: "warn" });
  }

  function configure(enabled?: boolean, strategySignalsEnabled?: boolean) {
    if (pending) {
      if (enabled !== undefined) pending.enabled = enabled;
      if (strategySignalsEnabled !== undefined) pending.strategySignalsEnabled = strategySignalsEnabled;
    }
    state().setConfig({ enabled, strategySignalsEnabled });
  }

  function receive(frame: Frame) {
    if (!frame || ("channel" in frame && !inChannel(channel(), frame.channel))) return;
    switch (frame.type) {
      case "barrage_ready": {
        failures = 0;
        configure(frame.enabled, frame.strategy_signals_enabled ?? true);
        update({ connected: true, onlineCount: frame.online_count });
        subscribe();
        let pings = 0;
        window.clearInterval(heartbeat);
        heartbeat = window.setInterval(() => {
          if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: "ping" }));
          if (state().feedError) void load();
          else if (++pings % 3 === 0 && state().drawerOpen) void load(true);
        }, 20000);
        break;
      }
      case "pong":
        if (pending) pending.online = frame.online_count;
        update({ onlineCount: frame.online_count });
        break;
      case "barrage_new":
        if (!frame.item?.message_id || !Array.isArray(frame.item.mentions)) return;
        state().pushIncoming(frame.item, useTerminalStore.getState().activeView !== "replay");
        if (frame.item.stance !== "SIGNAL" && (frame.item.mentions.length || frame.item.symbol)) refreshHot();
        break;
      case "barrage_react":
        pending?.counts.set(frame.message_id, frame.like_count);
        state().applyReaction(frame);
        break;
      case "barrage_delete":
        pending?.deleted.add(frame.message_id);
        state().removeMessage(frame.message_id);
        refreshHot();
        break;
      case "barrage_config":
        configure(frame.enabled, frame.strategy_signals_enabled);
        break;
      case "force_logout":
        expired();
    }
  }

  function reconnect() {
    disconnect();
    if (stopped || document.hidden) return;
    retry = window.setTimeout(connect, backoff[Math.min(failures++, backoff.length - 1)]);
  }

  function connect() {
    if (stopped || waitingForToken || document.hidden || socket) return;
    window.clearTimeout(retry);
    try {
      const ws = new WebSocket(resolveWsBase().split(/[?#]/)[0].replace(/\/+$/, "") + "/barrage");
      socket = ws;
      ws.onmessage = (event) => {
        if (socket !== ws) return;
        let frame: Frame;
        try { frame = JSON.parse(event.data); } catch { return; }
        if (frame && typeof frame === "object") receive(frame);
      };
      ws.onclose = (event) => {
        if (socket !== ws) return;
        if (event.code === 1008) {
          waitingForToken = true;
          disconnect();
          void checkSocketPasswordRequirement();
        } else if (event.code === 4001) {
          stopped = true;
          if (useAuthStore.getState().authUser) expired();
          else disconnect();
        } else reconnect();
      };
    } catch {
      reconnect();
    }
  }

  const visible = () => document.hidden ? disconnect() : connect();
  const unwatch = useBarrageStore.subscribe((next, prev) => {
    if (stopped) return;
    if (next.mode === "off") {
      stopped = true;
      disconnect();
      return;
    }
    // Clearing an obsolete stock filter during a channel change is part of the same subscription.
    if (next.feedChannel !== prev.feedChannel) return;
    if (next.channelScope !== prev.channelScope || next.symbolFilter?.symbol !== prev.symbolFilter?.symbol) {
      subscribe();
    } else if (next.sourceFilter !== prev.sourceFilter) {
      void load();
    } else if (next.drawerOpen && !prev.drawerOpen) void load(true);
  });
  const unwatchMarket = useTerminalStore.subscribe((next, prev) => {
    if (stopped) return;
    if (next.privacyMode || next.hideResearch || next.hideSymbols) {
      stopped = true;
      disconnect();
      return;
    }
    if (next.activeView === "replay" && prev.activeView !== "replay") update({ floatingQueue: [] });
    if (next.marketMode !== prev.marketMode && state().channelScope === "FOLLOW") subscribe();
  });
  const unwatchSession = useAuthStore.subscribe((next, prev) => {
    if (next.generation !== prev.generation) {
      stopped = true;
      disconnect();
    } else if (!stopped && next.authUser && next.accessToken !== prev.accessToken) {
      // The account can stay the same while its cookie and session ID rotate.
      waitingForToken = !next.accessToken || Boolean(next.authUser.must_change_password);
      failures = 0;
      disconnect();
      connect();
    }
  });
  document.addEventListener("visibilitychange", visible);
  connect();
  return () => {
    stopped = true;
    document.removeEventListener("visibilitychange", visible);
    unwatch();
    unwatchMarket();
    unwatchSession();
    disconnect();
  };
}

export function useBarrageSocket(allowed: boolean) {
  const off = useBarrageStore((s) => s.mode === "off");
  const generation = useAuthStore((s) => s.generation);
  useEffect(() => {
    if (!allowed) {
      state().closeDrawer();
      return;
    }
    if (off || (generation && !useAuthStore.getState().authUser)) return;
    return connectBarrage();
  }, [allowed, off, generation]);
}

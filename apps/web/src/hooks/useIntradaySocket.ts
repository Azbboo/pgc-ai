"use client";

import { checkSocketPasswordRequirement } from "@/lib/httpClient";
import { initialMarketFrame, marketWindow } from "./marketWindow";
import { useEffect, useRef } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { allowsInterruption, localTime } from "@/components/alerts/memberAlerts";
import { signalAlert } from "@/components/alerts/channels";
import { resolveWsBase } from "@/lib/api";
import {
  performLocalLogout,
  useAuthStore,
  useRealtimeTickStore,
  useTerminalStore,
} from "@/stores/useTerminalStore";
import {
  dispatchIntradayWsFrame,
  FORCE_LOGOUT_CLOSE_CODE,
  processIntradayWsClose,
} from "./intradaySocketHelpers";

export {
  dispatchIntradayWsFrame,
  processIntradayWsClose,
  shouldStopReconnectOnClose,
} from "./intradaySocketHelpers";

/** Real-time WebSocket client pushing live quotes, radar flashes, AI Sentinel cards & monitor rule alerts. */
export function useIntradaySocket(enabled = true) {
  const cache = useQueryClient();
  const streamMode = useRealtimeTickStore((s) => s.streamMode);
  const activeSymbol = useTerminalStore((s) => s.activeSymbol);
  const authUserId = useAuthStore((s) => s.authUser?.user_id ?? null);
  const accessToken = useAuthStore((s) => s.accessToken);
  const setWsStatus = useRealtimeTickStore((s) => s.setWsStatus);
  const applyLiveTicks = useRealtimeTickStore((s) => s.applyLiveTicks);
  const pushLiveFlash = useRealtimeTickStore((s) => s.pushLiveFlash);
  const pushSentinel = useRealtimeTickStore((s) => s.pushSentinel);
  const pushRuleAlert = useRealtimeTickStore((s) => s.pushRuleAlert);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const lastToastRef = useRef<Record<string, number>>({});
  const forceLoggedOutRef = useRef(false);
  const prevAuthUserIdRef = useRef<string | null>(authUserId);
  const wsRef = useRef<WebSocket | null>(null);
  const activeSymbolRef = useRef<string>(activeSymbol);
  activeSymbolRef.current = activeSymbol;

  useEffect(() => {
    if (authUserId && authUserId !== prevAuthUserIdRef.current) {
      forceLoggedOutRef.current = false;
    }
    prevAuthUserIdRef.current = authUserId;

    if (!enabled || streamMode !== "LIVE") {
      setWsStatus(false, enabled ? "已暂停推送" : "已切换市场");
      return;
    }
    if (forceLoggedOutRef.current) {
      setWsStatus(false, "会话已下线");
      return;
    }

    let ws: WebSocket | null = null;
    let reconnectTimer: number | null = null;
    let alive = true;
    let localForceLoggedOut = false;

    const clearReconnectTimer = () => {
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
        reconnectTimer = null;
      }
    };

    const triggerForceLogout = (reason: string) => {
      if (localForceLoggedOut) return;
      localForceLoggedOut = true;
      forceLoggedOutRef.current = true;
      clearReconnectTimer();
      setWsStatus(false, "会话已下线");
      performLocalLogout();
      pushToast({
        title: "会话已失效，请重新登录",
        description: reason,
        tone: "warn",
      });
    };

    const connect = () => {
      let awaitingViewer = true;
      if (!alive || localForceLoggedOut || forceLoggedOutRef.current) return;
      try {
        const base = resolveWsBase().split(/[?#]/)[0].replace(/\/+$/, "");
        ws = new WebSocket(base + "/intraday-flash");
      } catch {
        setWsStatus(false);
        return;
      }

      ws.onopen = () => {
        if (alive && !localForceLoggedOut) {
          wsRef.current = ws;
          setWsStatus(true);
          const sym = activeSymbolRef.current.trim().toUpperCase();
          if (sym && ws) {
            try {
              ws.send(JSON.stringify({ type: "subscribe", symbols: [sym] }));
            } catch {
              // ignore initial subscribe send error
            }
          }
        }
      };

      ws.onmessage = (evt) => {
        if (!alive || (useAuthStore.getState().authUser?.user_id ?? null) !== authUserId) return;
        if (awaitingViewer) {
          const state = initialMarketFrame(evt.data, authUserId);
          if (state === "mismatch") {
            closeForUnload();
            setWsStatus(false, "账户待核对");
            pushToast({
              title: "已暂停行情推送",
              description: "请刷新页面，核对当前登录的账户。",
              tone: "warn",
            });
            return;
          }
          awaitingViewer = false;
        }
        const result = dispatchIntradayWsFrame(evt.data, {
          onAuctionUpdated: () => {
            if (useTerminalStore.getState().marketMode !== "CN_A") return;
            for (const queryKey of [["auction", "matrix"], ["auction", "dates"], ["market", "auction-list"]]) {
              void cache.invalidateQueries({ queryKey });
            }
          },
          onSessionStatus: (label) => setWsStatus(true, label),
          onTicks: (ticks) => applyLiveTicks(ticks),
          onFlash: (event) => pushLiveFlash(event as never),
          onSentinel: (payload) => pushSentinel(payload),
          onRuleTriggered: (payload) => {
            if (!authUserId || useAuthStore.getState().authUser?.user_id !== authUserId) return;
            const store = useTerminalStore.getState();
            if (store.privacyMode || store.hideSymbols || store.hideResearch || store.marketMode !== "CN_A")
              return;
            void cache.invalidateQueries({ queryKey: ["member-inbox", authUserId, "CN_A"] });
            const key = `${authUserId}-${payload.rule_id}-${payload.symbol}`;
            const now = Date.now();
            pushRuleAlert({
              id: payload.event_id || `ra-${now}-${payload.rule_id}`,
              ...payload,
              ts: localTime(payload.observed_at),
            });
            if (!allowsInterruption(payload, store.privacyMode, store.marketMode)) return;
            if (!lastToastRef.current[key] || now - lastToastRef.current[key] > 45000) {
              signalAlert(payload);
              lastToastRef.current[key] = now;
              pushToast({
                title: payload.priority === 1 ? "个人风险提醒" : "预案条件待核验",
                description: payload.message,
                tone: payload.severity === "danger" ? "danger" : "warn",
              });
            }
          },
          onForceLogout: (reason) => {
            triggerForceLogout(reason);
            try {
              ws?.close(FORCE_LOGOUT_CLOSE_CODE, "force_logout");
            } catch {
              // ignore close errors
            }
          },
        });
        if (result === "force_logout") {
          clearReconnectTimer();
        }
      };

      ws.onclose = (evt) => {
        if (!alive) return;
        if (evt?.code === 1008) {
          setWsStatus(false);
          void checkSocketPasswordRequirement();
          return;
        }
        processIntradayWsClose({
          code: evt?.code,
          reason: evt?.reason,
          alreadyForceLoggedOut: localForceLoggedOut || forceLoggedOutRef.current,
          onForceLogout: triggerForceLogout,
          onDisconnected: () => setWsStatus(false, localForceLoggedOut ? "会话已下线" : undefined),
          scheduleReconnect: () => {
            clearReconnectTimer();
            reconnectTimer = window.setTimeout(connect, 4000);
          },
        });
      };

      ws.onerror = () => ws?.close();
    };

    const closeForUnload = () => {
      alive = false;
      clearReconnectTimer();
      wsRef.current = null;
      if (ws) {
        ws.onopen = null;
        ws.onmessage = null;
        ws.onclose = null;
        ws.onerror = null;
        ws.close();
        ws = null;
      }
    };

    const dispose = marketWindow(closeForUnload, () => {
      if ((useAuthStore.getState().authUser?.user_id ?? null) !== authUserId) return;
      alive = true;
      connect();
    });
    connect();
    return () => {
      dispose();
      setWsStatus(false);
    };
  }, [
    cache,
    enabled,
    streamMode,
    authUserId,
    accessToken,
    setWsStatus,
    applyLiveTicks,
    pushLiveFlash,
    pushSentinel,
    pushRuleAlert,
    pushToast,
  ]);

  useEffect(() => {
    const ws = wsRef.current;
    const sym = activeSymbol.trim().toUpperCase();
    if (!enabled || streamMode !== "LIVE" || !ws || ws.readyState !== WebSocket.OPEN || !sym) {
      return;
    }
    try {
      ws.send(JSON.stringify({ type: "subscribe", symbols: [sym] }));
    } catch {
      // ignore send errors on closing socket
    }
  }, [activeSymbol, enabled, streamMode]);
}

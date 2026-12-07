"use client";

import { useEffect, useRef } from "react";
import type { ApiUsFlowEventItem, ApiUsQuoteBundleResponse } from "@pgc-ai/api-contract";
import { resolveUsWsUrl } from "@/lib/usApi";
import {
  performLocalLogout,
  useAuthStore,
  useRealtimeTickStore,
  useTerminalStore,
  type UsSessionStatus,
} from "@/stores/useTerminalStore";

import {
  DEFAULT_FORCE_LOGOUT_REASON,
  FORCE_LOGOUT_CLOSE_CODE,
  shouldStopReconnectOnClose,
} from "./intradaySocketHelpers";

/** Real-time US options & quotes stream hook, strictly gated on US market mode. */
export function useUsOptionsSocket(enabled: boolean) {
  const streamMode = useRealtimeTickStore((s) => s.streamMode);
  const accessToken = useAuthStore((s) => s.accessToken);
  const authUserId = useAuthStore((s) => s.authUser?.user_id ?? null);

  const setUsWsStatus = useRealtimeTickStore((s) => s.setUsWsStatus);
  const applyUsTick = useRealtimeTickStore((s) => s.applyUsTick);
  const pushUsFlowEvent = useRealtimeTickStore((s) => s.pushUsFlowEvent);
  const pushUsRuleAlert = useRealtimeTickStore((s) => s.pushUsRuleAlert);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const lastToastRef = useRef<Record<string, number>>({});
  const forceLoggedOutRef = useRef(false);
  const prevAuthUserIdRef = useRef<string | null>(authUserId);

  useEffect(() => {
    if (authUserId && authUserId !== prevAuthUserIdRef.current) {
      forceLoggedOutRef.current = false;
    }
    prevAuthUserIdRef.current = authUserId;

    if (!enabled || streamMode !== "LIVE") {
      setUsWsStatus(false);
      return;
    }
    if (forceLoggedOutRef.current) {
      setUsWsStatus(false);
      return;
    }

    let ws: WebSocket | null = null;
    let reconnectTimer: number | null = null;
    let pingTimer: number | null = null;
    let alive = true;
    let localForceLoggedOut = false;

    const clearTimers = () => {
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
        reconnectTimer = null;
      }
      if (pingTimer !== null) {
        window.clearInterval(pingTimer);
        pingTimer = null;
      }
    };

    const triggerForceLogout = (reason: string) => {
      if (localForceLoggedOut) return;
      localForceLoggedOut = true;
      forceLoggedOutRef.current = true;
      clearTimers();
      setUsWsStatus(false);
      performLocalLogout();
      pushToast({
        title: "会话已失效，请重新登录",
        description: reason,
        tone: "warn",
      });
    };

    const connect = () => {
      if (!alive || localForceLoggedOut || forceLoggedOutRef.current) return;
      try {
        void authUserId;
        ws = new WebSocket(resolveUsWsUrl(accessToken));
      } catch {
        setUsWsStatus(false);
        return;
      }

      ws.onopen = () => {
        if (!alive) return;
        setUsWsStatus(true);
        pingTimer = window.setInterval(() => {
          if (ws && ws.readyState === WebSocket.OPEN) {
            try {
              ws.send(JSON.stringify({ type: "ping" }));
            } catch {
              // ignore
            }
          }
        }, 25000);
      };

      ws.onmessage = (evt) => {
        if (!alive) return;
        try {
          const msg = JSON.parse(String(evt.data)) as Record<string, unknown>;
          const msgType = String(msg.type || "");
          const isDelayed = typeof msg.is_delayed === "boolean" ? msg.is_delayed : undefined;
          const delayMinutes =
            typeof msg.delay_minutes === "number" ? msg.delay_minutes : undefined;
          const sourceMode = typeof msg.source_mode === "string" ? msg.source_mode : undefined;
          const session =
            msg.session && typeof msg.session === "object"
              ? (msg.session as UsSessionStatus)
              : undefined;

          if (msgType === "session_status" || msgType === "heartbeat" || msgType === "pong") {
            setUsWsStatus(true, { session, isDelayed, delayMinutes, sourceMode });
          } else if (msgType === "us_tick" && msg.payload && typeof msg.payload === "object") {
            applyUsTick(msg.payload as ApiUsQuoteBundleResponse);
          } else if (msgType === "us_flow" && msg.payload && typeof msg.payload === "object") {
            pushUsFlowEvent(msg.payload as ApiUsFlowEventItem);
          } else if (msgType === "rule_triggered" && msg.payload && typeof msg.payload === "object") {
            const p = msg.payload as Record<string, unknown>;
            const ruleId = String(p.rule_id || "");
            const symbol = String(p.symbol || "");
            const message = String(p.message || "期权盯盘规则已触发");
            const now = Date.now();
            pushUsRuleAlert({
              id: `us-ra-${now}-${ruleId}`,
              rule_id: ruleId,
              symbol,
              underlying_symbol: p.underlying_symbol ? String(p.underlying_symbol) : undefined,
              name: String(p.name || symbol),
              rule_type: String(p.rule_type || ""),
              threshold: Number(p.threshold || 0),
              price: typeof p.price === "number" ? p.price : null,
              iv: typeof p.iv === "number" ? p.iv : null,
              message,
              triggered_at: String(p.triggered_at || new Date().toLocaleTimeString("zh-CN", { hour12: false })),
            });
            const key = `${ruleId}-${symbol}`;
            if (!lastToastRef.current[key] || now - lastToastRef.current[key] > 45000) {
              lastToastRef.current[key] = now;
              pushToast({
                title: `美股盯盘触发 · ${symbol}`,
                description: message,
                tone: "warn",
              });
            }
          } else if (msgType === "force_logout") {
            const reason =
              typeof msg.reason === "string" && msg.reason.trim()
                ? msg.reason.trim()
                : DEFAULT_FORCE_LOGOUT_REASON;
            triggerForceLogout(reason);
            try {
              ws?.close(FORCE_LOGOUT_CLOSE_CODE, "force_logout");
            } catch {
              // ignore
            }
          }
        } catch {
          // ignore malformed frames
        }
      };

      ws.onclose = (evt) => {
        clearTimers();
        if (!alive) return;
        if (shouldStopReconnectOnClose(evt?.code, localForceLoggedOut || forceLoggedOutRef.current)) {
          if (!localForceLoggedOut) {
            triggerForceLogout(evt?.reason || DEFAULT_FORCE_LOGOUT_REASON);
          }
          setUsWsStatus(false);
          return;
        }
        setUsWsStatus(false);
        reconnectTimer = window.setTimeout(connect, 4000);
      };

      ws.onerror = () => ws?.close();
    };

    const closeForUnload = () => {
      alive = false;
      clearTimers();
      if (ws) {
        ws.onopen = null;
        ws.onmessage = null;
        ws.onclose = null;
        ws.onerror = null;
        ws.close();
        ws = null;
      }
    };

    window.addEventListener("pagehide", closeForUnload);
    connect();
    return () => {
      window.removeEventListener("pagehide", closeForUnload);
      closeForUnload();
      setUsWsStatus(false);
    };
  }, [
    enabled,
    streamMode,
    accessToken,
    authUserId,
    setUsWsStatus,
    applyUsTick,
    pushUsFlowEvent,
    pushUsRuleAlert,
    pushToast,
  ]);
}

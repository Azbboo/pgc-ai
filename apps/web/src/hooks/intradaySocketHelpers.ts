import type { LiveTick } from "@/types/core";

export interface IntradayRuleTriggeredPayload {
  rule_id: string;
  event_id?: string;
  priority?: number;
  interrupt?: boolean;
  sound?: boolean;
  desktop?: boolean;
  observed_at?: string;
  symbol: string;
  name: string;
  severity: "gold" | "danger";
  live_price: number;
  live_pct: number;
  message: string;
}

export interface IntradaySentinelPayload {
  id: string;
  symbol: string;
  title: string;
  content: string;
  ts: string;
}

export interface IntradayWsCallbacks {
  onAuctionUpdated?: (payload: Record<string, unknown>) => void;
  onSessionStatus: (label: string) => void;
  onTicks: (ticks: LiveTick[]) => void;
  onFlash: (event: Record<string, unknown>) => void;
  onSentinel: (payload: IntradaySentinelPayload) => void;
  onRuleTriggered: (payload: IntradayRuleTriggeredPayload) => void;
  onForceLogout: (reason: string) => void;
}

export const FORCE_LOGOUT_CLOSE_CODE = 4001;
export const DEFAULT_FORCE_LOGOUT_REASON = "登录状态已失效，请重新登录";

export function shouldStopReconnectOnClose(closeCode: number | undefined, forceLoggedOut: boolean): boolean {
  return forceLoggedOut || closeCode === FORCE_LOGOUT_CLOSE_CODE;
}

export function dispatchIntradayWsFrame(
  rawData: unknown,
  callbacks: IntradayWsCallbacks
): "force_logout" | "handled" | "ignored" {
  let msg: Record<string, unknown>;
  try {
    const parsed = JSON.parse(String(rawData));
    if (!parsed || typeof parsed !== "object") return "ignored";
    msg = parsed as Record<string, unknown>;
  } catch {
    return "ignored";
  }

  const type = String(msg.type || "");
  if (type === "force_logout") {
    const reason =
      typeof msg.reason === "string" && msg.reason.trim() ? msg.reason.trim() : DEFAULT_FORCE_LOGOUT_REASON;
    callbacks.onForceLogout(reason);
    return "force_logout";
  }

  if (type === "auction_matrix_ready" || type === "auction_ai_ready" || type === "auction_snapshot_ready") {
    callbacks.onAuctionUpdated?.(msg);
    return "handled";
  }

  if (type === "session_status" || type === "heartbeat") {
    callbacks.onSessionStatus(String(msg.label || "行情待核"));
    return "handled";
  }

  if (type === "vwap_tick" && Array.isArray(msg.ticks)) {
    callbacks.onTicks(msg.ticks as LiveTick[]);
    return "handled";
  }

  if (type === "anomaly_flash" && msg.event && typeof msg.event === "object") {
    callbacks.onFlash(msg.event as Record<string, unknown>);
    return "handled";
  }

  if (type === "sentinel_push") {
    callbacks.onSentinel({
      id: String(msg.id || Date.now()),
      symbol: String(msg.symbol || ""),
      title: String(msg.title || "盘中盯盘哨兵"),
      content: String(msg.content || ""),
      ts: String(msg.ts || ""),
    });
    return "handled";
  }

  if (type === "rule_triggered") {
    callbacks.onRuleTriggered({
      rule_id: String(msg.rule_id || ""),
      ...(typeof msg.event_id === "string"
        ? {
            event_id: msg.event_id,
            priority: Number(msg.priority),
            interrupt: msg.interrupt === true,
            sound: msg.sound === true,
            desktop: msg.desktop === true,
            observed_at: String(msg.observed_at || ""),
          }
        : {}),
      symbol: String(msg.symbol || ""),
      name: String(msg.name || ""),
      severity: msg.severity === "danger" ? "danger" : "gold",
      live_price: Number(msg.live_price || 0),
      live_pct: Number(msg.live_pct || 0),
      message: String(msg.message || ""),
    });
    return "handled";
  }

  return "ignored";
}

export function processIntradayWsClose(opts: {
  code?: number;
  reason?: string;
  alreadyForceLoggedOut: boolean;
  onForceLogout: (reason: string) => void;
  onDisconnected: () => void;
  scheduleReconnect: () => void;
}): { stoppedReconnect: boolean } {
  if (shouldStopReconnectOnClose(opts.code, opts.alreadyForceLoggedOut)) {
    if (!opts.alreadyForceLoggedOut) {
      const reason = opts.reason && opts.reason.trim() ? opts.reason.trim() : DEFAULT_FORCE_LOGOUT_REASON;
      opts.onForceLogout(reason);
    }
    opts.onDisconnected();
    return { stoppedReconnect: true };
  }

  opts.onDisconnected();
  opts.scheduleReconnect();
  return { stoppedReconnect: false };
}

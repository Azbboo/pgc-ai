"use client";

import { useState } from "react";
import type { ApiBarrageMention, ApiBarrageMessageItem } from "@pgc-ai/api-contract";
import { barrageApi } from "@/lib/barrageApi";
import { openBarrageSymbol } from "@/lib/barrageNavigation";
import { fmtPct } from "@/lib/formatters";
import { useBarrageStore } from "@/stores/useBarrageStore";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

export const stances = {
  CHAT: { label: "闲聊", dot: "bg-optic" },
  BULL: { label: "看多", dot: "bg-up" },
  RELAY: { label: "打板", dot: "bg-gold" },
  BEAR: { label: "避险", dot: "bg-down" },
};

export function mentionList(item: ApiBarrageMessageItem): ApiBarrageMention[] {
  if (item.mentions.length) return item.mentions;
  return item.symbol && item.symbol_market
    ? [{ symbol: item.symbol, name: item.symbol_name, market: item.symbol_market }] : [];
}

export function localTime(timestamp: string, date = false) {
  const time = new Date(timestamp);
  return Number.isFinite(time.getTime()) ? time.toLocaleString("zh-CN", {
    ...(date ? { year: "numeric", month: "2-digit", day: "2-digit" } as const : {}),
    hour: "2-digit", minute: "2-digit", hour12: false,
  }) : "--";
}

export function openStock(stock: ApiBarrageMention) {
  const { activeView: routeView, marketMode } = useTerminalStore.getState();
  openBarrageSymbol(stock, { routeView, marketMode });
}

export function askToLogin() {
  useBarrageStore.getState().closeDrawer();
  useTerminalStore.getState().openGuestAuthGate("登录参与互动");
}

export function Change({ value }: { value?: number | null }) {
  if (value == null || !Number.isFinite(value)) return null;
  const tone = value > 0 ? "text-up" : value < 0 ? "text-down" : "text-ink2";
  return <span className={"font-mono-num tabular-nums " + tone}>{fmtPct(value)}</span>;
}

export function StockChip({ stock }: { stock: ApiBarrageMention }) {
  return (
    <button type="button" onClick={() => openStock(stock)} title={stock.symbol}
      className="inline-flex max-w-full shrink-0 items-center gap-1 rounded-full bg-optic/10 px-2 py-1 text-[11px] font-medium leading-4 text-optic hover:bg-optic/20">
      <span className="max-w-[6em] truncate">{stock.name || stock.symbol}</span>
      <Change value={stock.pct_chg} />
    </button>
  );
}

export function ReactButton({ item }: { item: ApiBarrageMessageItem }) {
  const [busy, setBusy] = useState(false);
  const enabled = useBarrageStore((s) => s.enabled);
  async function react() {
    const { authUser, generation } = useAuthStore.getState();
    if (!authUser) return askToLogin();
    setBusy(true);
    try {
      const result = await barrageApi.react(item.message_id);
      if (generation === useAuthStore.getState().generation) useBarrageStore.getState().applyReaction(result);
    } catch {
      useTerminalStore.getState().pushToast({ title: "共鸣未更新，请稍后再试", tone: "warn" });
    } finally {
      setBusy(false);
    }
  }
  return (
    <button type="button" aria-pressed={item.liked_by_me} disabled={busy || !enabled}
      aria-label={(item.liked_by_me ? "取消共鸣" : "共鸣 +1") + "，已有 " + item.like_count + " 赞"}
      onClick={react}
      className={"font-mono-num shrink-0 rounded-full border px-2 py-1 text-[11px] leading-4 tabular-nums hover:bg-gold/10 aria-pressed:bg-gold/15 aria-pressed:text-gold " +
        (item.like_count >= 3 ? "border-gold/60 text-gold" : "border-hairline text-ink2")}>
      +1{item.like_count > 0 && <span className="ml-1.5">{item.like_count}</span>}
    </button>
  );
}

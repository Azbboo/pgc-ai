"use client";

import { UsMarketAccessContext } from "@/hooks/usePublicConfig";
import { useContext, useState } from "react";
import { Flame, MessageCircle, TrendingDown, TrendingUp, Zap } from "lucide-react";
import type { ApiBarrageMention, ApiBarrageMessageItem } from "@pgc-ai/api-contract";
import { barrageApi } from "@/lib/barrageApi";
import { openBarrageSymbol } from "@/lib/barrageNavigation";
import { fmtPct } from "@/lib/formatters";
import { useBarrageStore } from "@/stores/useBarrageStore";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

export const userStances = {
  CHAT: {
    label: "闲聊",
    title: "大厅闲聊",
    icon: MessageCircle,
    badge: "border-optic/25 bg-optic/10 text-optic",
    iconClass: "text-optic",
  },
  BULL: {
    label: "看多",
    title: "看多 · 低吸",
    icon: TrendingUp,
    badge: "border-up/35 bg-up/15 text-up",
    iconClass: "text-up",
  },
  RELAY: {
    label: "打板",
    title: "打板 · 接力",
    icon: Flame,
    badge: "border-gold/40 bg-gold/15 text-gold",
    iconClass: "text-gold",
  },
  BEAR: {
    label: "看空",
    title: "看空 · 避险",
    icon: TrendingDown,
    badge: "border-down/35 bg-down/15 text-down",
    iconClass: "text-down",
  },
} as const;

export const stances = {
  ...userStances,
  SIGNAL: {
    label: "策略",
    title: "策略出股信号",
    icon: Zap,
    badge: "border-optic/40 bg-optic/15 text-optic",
  },
} as const;

const resonanceBadge = {
  label: "共振",
  title: "多策略共振出股",
  icon: Zap,
  badge: "border-gold/50 bg-gold/15 text-gold",
};

export function StanceBadge({ stance, resonance, compact = false }: {
  stance: ApiBarrageMessageItem["stance"]; resonance?: boolean; compact?: boolean;
}) {
  const meta = stance === "SIGNAL" && resonance ? resonanceBadge : stances[stance];
  const Icon = meta.icon;
  const iconOnly = compact && stance === "CHAT";
  return (
    <span
      title={meta.title}
      aria-label={meta.label}
      className={"inline-flex shrink-0 items-center gap-1 rounded-full border font-semibold leading-none " +
        (iconOnly ? "p-1 " : "px-1.5 py-0.5 text-[11px] ") + meta.badge}
    >
      <Icon size={12} strokeWidth={2.3} aria-hidden="true" />
      {!iconOnly && <span>{meta.label}</span>}
    </span>
  );
}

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

export function openStock(stock: ApiBarrageMention, canAccessUsMarket: boolean) {
  const { activeView: routeView, marketMode } = useTerminalStore.getState();
  openBarrageSymbol(stock, { routeView, marketMode, canAccessUsMarket });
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
  const canAccessUsMarket = useContext(UsMarketAccessContext);
  return (
    <button type="button" onClick={() => openStock(stock, canAccessUsMarket)} title={stock.symbol}
      className="inline-flex max-w-full shrink-0 items-center gap-1 rounded-full bg-optic/10 px-2 py-1 text-[11px] font-medium leading-4 text-optic hover:bg-optic/15">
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
      const { reactions, loadSeq: baseLoadSeq } = useBarrageStore.getState();
      const baseWsSeq = reactions[item.message_id]?.wsSeq ?? 0;
      const result = await barrageApi.react(item.message_id);
      if (generation === useAuthStore.getState().generation) {
        useBarrageStore.getState().applyReaction({ ...result, baseWsSeq, baseLoadSeq });
      }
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
      className={"font-mono-num shrink-0 rounded-full border px-2 py-1 text-[11px] leading-4 tabular-nums " +
        (item.like_count >= 3 ? "border-gold/60 " : "border-hairline ") +
        (item.liked_by_me ? "bg-gold/15 text-gold" : item.like_count >= 3
          ? "hover:bg-gold/10 text-gold" : "hover:bg-gold/10 text-ink2")}>
      +1{item.like_count > 0 && <span className="ml-1.5">{item.like_count}</span>}
    </button>
  );
}

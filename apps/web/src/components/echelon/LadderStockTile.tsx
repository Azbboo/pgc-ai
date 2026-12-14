"use client";

import { Crosshair, FolderPlus, LoaderCircle } from "lucide-react";
import { useEffect, useRef, useState, type MouseEvent } from "react";
import { buildAnchorTactical } from "@/components/workstation/tacticalModel";
import { api } from "@/lib/api";
import { fmtPct } from "@/lib/formatters";
import { validTicker } from "@/lib/routes";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { EchelonResponse } from "@/types/terminal";

type Stock = EchelonResponse["ladder_tiers"][number]["stocks"][number];

export interface LadderActions {
  onSelectStock: (symbol: string) => void;
  onQuickBattlePlan: (e: MouseEvent, symbol: string, name: string) => void;
  onContextMenuStock: (e: MouseEvent, symbol: string, name: string) => void;
  onTactical?: (symbol: string) => void;
  pendingSymbol?: string;
}

// Ladder rows contain returns, not prices. Resolve one unadjusted quote only on explicit launch.
async function ladderDraft(symbol: string, day: string) {
  if (!day || !validTicker(symbol, "CN_A")) return null;
  const data = await api.kline(symbol, "day", "6m", { adjust: "none" });
  if (
    data.symbol !== symbol || data.period !== "day" || data.adj_applied ||
    (data.adjust_mode && data.adjust_mode !== "none") || data.stale_reason ||
    (data.latest_trade_date ?? data.bars.at(-1)?.iso) !== day
  ) return null;
  return buildAnchorTactical(data.quote.price);
}

export function useLadderTactical(day: string, historical: boolean) {
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const mode = useTerminalStore((s) => s.echelonMode);
  const [pendingSymbol, setPending] = useState<string>();
  const request = useRef<symbol | null>(null);
  useEffect(() => {
    setPending(undefined);
    return () => { request.current = null; };
  }, [day, historical, hidden, mode]);

  const launch = async (symbol: string) => {
    const id = Symbol(symbol);
    request.current = id;
    setPending(symbol);
    const levels = await ladderDraft(symbol, day).catch(() => null);
    if (id !== request.current) return;
    setPending(undefined);
    const state = useTerminalStore.getState();
    if (
      state.activeView !== "echelon" || state.rollingDays[state.dayIdx]?.iso !== day ||
      state.rollingDays.at(-1)?.iso !== day || state.echelonMode !== mode
    ) return;
    if (!levels) {
      state.pushToast({ title: "暂时无法核对当日价格，请稍后重试", tone: "warn" });
      return;
    }
    state.openTacticalSeed({ symbol, sourceLabel: "梯队推演", ...levels, navigate: true });
  };

  return { pendingSymbol, onTactical: hidden || historical || !day ? undefined : launch };
}

function driverEdge(driver: string) {
  if (driver === "hard") return "border-l-up";
  if (driver === "pos") return "border-l-gold";
  if (driver === "meta") return "border-l-purpleWarn";
  return "border-l-optic";
}

export function LadderStockTile({
  stock, detail, onSelectStock, onContextMenuStock, onQuickBattlePlan, onTactical, pendingSymbol,
}: LadderActions & { stock: Stock; detail?: boolean }) {
  const { name, symbol, pct_chg: change, seal_time: seal } = stock;
  const busy = pendingSymbol === symbol;
  return (
    <div
      className={`group flex min-w-0 max-w-full items-center gap-1 rounded-[4px] border border-hairline border-l-2 pr-1 transition-colors hover:border-optic/60 hover:bg-subtle/70 ${
        detail ? "bg-app/70" : "bg-app/75"
      } ${driverEdge(stock.drv_class)}`}
      onContextMenu={(e) => onContextMenuStock(e, symbol, name)}
    >
      <button
        type="button"
        data-preview-symbol={symbol}
        data-stock-name={name}
        onClick={() => onSelectStock(symbol)}
        className="min-w-0 flex-1 px-2 py-1.5 text-left"
      >
        <span className="flex items-baseline gap-1.5">
          <b className="truncate text-xs text-ink1 group-hover:text-optic">{name}</b>
          {detail && <span className="font-mono-num text-[10px] text-ink2">{symbol.split(".")[0]}</span>}
          <b className={`font-mono-num ml-auto text-[11px] ${change > 0 ? "text-up" : change < 0 ? "text-down" : "text-ink2"}`}>
            {fmtPct(change)}
          </b>
        </span>
        <span className="mt-0.5 flex items-center gap-1.5 text-[10px] text-ink2">
          <span className="truncate" title={stock.theme_name}>{stock.theme_name}</span>
          {seal && seal !== "—" && <span className="font-mono-num shrink-0">封{seal}</span>}
          <span className="shrink-0">{stock.drv_label}</span>
        </span>
        {detail && stock.note && <span className="mt-1 block truncate text-[11px] text-ink2" title={stock.note}>{stock.note}</span>}
      </button>
      <div className={`flex shrink-0 items-center text-ink2 ${detail ? "flex-col" : ""}`}>
        {onTactical && validTicker(symbol, "CN_A") && (
          <button
            type="button"
            title={`${name} · 带入当日价格展开战术推演`}
            aria-label="战术推演"
            disabled={busy}
            onClick={() => onTactical(symbol)}
            className="grid size-7 place-items-center rounded text-optic hover:bg-optic/10"
          >
            {busy ? <LoaderCircle size={14} className="motion-safe:animate-spin" /> : <Crosshair size={14} />}
          </button>
        )}
        <button
          type="button"
          title={`${name} · 加入明日作战池`}
          aria-label="加入明日作战池"
          onClick={(e) => onQuickBattlePlan(e, symbol, name)}
          className="flex h-7 min-w-7 items-center justify-center gap-1 rounded px-1 text-[10px] hover:bg-optic/10 hover:text-optic"
        >
          <FolderPlus size={14} />
          {detail && "入池"}
        </button>
      </div>
    </div>
  );
}

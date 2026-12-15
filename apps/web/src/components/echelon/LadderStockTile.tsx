"use client";

import { Crosshair, FolderPlus, LoaderCircle } from "lucide-react";
import type { MouseEvent } from "react";
import { useRankingTactical } from "@/components/workstation/useRankingTactical";
import { fmtPct } from "@/lib/formatters";
import { validTicker } from "@/lib/routes";
import type { EchelonResponse } from "@/types/terminal";

type Stock = EchelonResponse["ladder_tiers"][number]["stocks"][number];

export interface LadderActions {
  onSelectStock: (symbol: string) => void;
  onQuickBattlePlan: (e: MouseEvent, symbol: string, name: string) => void;
  onContextMenuStock: (e: MouseEvent, symbol: string, name: string) => void;
  onTactical?: (symbol: string) => void;
  pendingSymbol?: string;
}

export function useLadderTactical(day: string, historical: boolean) {
  return useRankingTactical(day, historical, "echelon");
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
      className={`pgc-quiet-row group relative flex min-w-0 max-w-full items-center gap-1 rounded-[4px] border border-hairline border-l-2 pr-1 transition-colors hover:border-optic/60 hover:bg-subtle/70 ${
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
          <b className="truncate text-xs text-ink1 group-hover:text-optic group-focus-within:text-optic">{name}</b>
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
      <div
        aria-busy={busy}
        className={`pgc-tile-actions flex shrink-0 items-center gap-0.5 text-ink2 ${busy ? "" : "pgc-quiet-actions"} ${detail ? "flex-col" : ""}`}
      >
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
          title={`${name} · 加入待买预案`}
          aria-label="加入待买预案"
          onClick={(e) => onQuickBattlePlan(e, symbol, name)}
          className="flex h-7 min-w-7 items-center justify-center gap-1 rounded px-1 text-[10px] hover:bg-optic/10 hover:text-optic"
        >
          <FolderPlus size={14} />
          {detail && <span className="whitespace-nowrap">+预案</span>}
        </button>
      </div>
    </div>
  );
}

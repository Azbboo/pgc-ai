"use client";

import { History } from "lucide-react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { tradeReplayHref, type Fill } from "./journal";

export function TradeReplayLink({ fill, showName = false }: { fill: Fill; showName?: boolean }) {
  if (!tradeReplayHref(fill)) return null;
  const label = "用 " + fill.name + " 开启 K 线盲测练盘";
  return (
    <button
      type="button"
      title={label}
      aria-label={label}
      onClick={() => useTerminalStore.getState().openDrillModal({ symbol: fill.symbol, mode: "target" })}
      className="inline-flex min-h-8 items-center gap-1.5 whitespace-nowrap rounded-subtle bg-optic/10 px-2 text-optic hover:bg-optic/20 focus-visible:outline focus-visible:outline-optic"
    >
      <History size={14} />
      {showName ? fill.name : "K 线练盘"}
    </button>
  );
}

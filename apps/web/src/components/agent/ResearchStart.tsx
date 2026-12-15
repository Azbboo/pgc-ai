"use client";

import Link from "next/link";
import { ArrowUpRight, CandlestickChart, FilePenLine, Star, FolderPlus } from "lucide-react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { CopilotStart } from "@/components/workstation/CopilotStart";
import { ResearchHistory } from "./ResearchHistory";
import styles from "@/components/workstation/CopilotConversation.module.css";

/** The stock on the desk is a starting point, never an automatic selection. */
export function ResearchStart({
  selected,
  onAsk,
  onWatch,
  onAdd,
  onPlan,
}: {
  selected: string;
  onAsk: (prompt: string, symbol: string) => void;
  onAdd: (symbol: string) => void;
  onPlan: (symbol: string) => void;
  onWatch: (symbol: string) => void;
}) {
  const symbol = useTerminalStore((s) => selected || s.activeSymbol);
  if (!/^\d{6}\.(SH|SZ|BJ)$/.test(symbol)) {
    return (
      <section className="pgc-surface grid min-h-40 place-items-center lg:col-span-7">
        <Link className="desk-button" href="/theme">
          从板块热力图选择研究对象 <ArrowUpRight size={14} />
        </Link>
      </section>
    );
  }
  return (
    <section
      className={
        styles.conversation +
        " pgc-surface flex min-h-0 flex-col max-lg:![container-type:inline-size] max-lg:[&>div]:!overflow-visible max-lg:[&>div]:!flex-auto lg:col-span-7 lg:h-full" +
        (selected ? " max-lg:-order-1" : "")
      }
    >
      <header className="flex min-h-9 shrink-0 flex-wrap items-center gap-2 border-b border-hairline bg-rail/50 px-4 py-2 text-xs">
        <h2 className="font-semibold text-ink1 max-sm:hidden">
          {selected ? "研究中的股票" : "看盘中的股票"}
        </h2>
        <span className="font-mono-num text-ink2 max-sm:hidden">{symbol.slice(0, 6)}</span>
        <button className="desk-button ml-auto max-sm:ml-0" onClick={() => onWatch(symbol)}>
          <CandlestickChart size={14} />
          看行情
        </button>
        {selected && (
          <>
            <button className="desk-button" onClick={() => onAdd(symbol)}>
              <Star size={14} />
              加自选
            </button>
            <button className="desk-button" onClick={() => onPlan(symbol)}>
              <FolderPlus size={14} />
              加待买预案
            </button>
          </>
        )}
        <Link className="desk-button bg-subtle" href={"/research?symbol=" + encodeURIComponent(symbol)}>
          <FilePenLine size={14} />
          写笔记
        </Link>
      </header>
      <CopilotStart
        key={symbol}
        symbol={symbol}
        renderHistory={(reading) => <ResearchHistory reading={reading} />}
        name={symbol.slice(0, 6)}
        disabled={false}
        onAsk={(prompt) => onAsk(prompt, symbol)}
      />
    </section>
  );
}

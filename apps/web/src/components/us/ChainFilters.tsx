"use client";

import { useLayoutEffect, useRef } from "react";
import type { ApiUsExpirationItem, ApiUsOptionChainResponse } from "@pgc-ai/api-contract";
import { useTerminalStore, type UsCycleFilter } from "@/stores/useTerminalStore";
import { OptionTermTooltip } from "./OptionTermTooltip";
import { marketStatus, matchesCycle, resolveExpiry } from "./usMarketState";
import { easternStamp } from "./usSession";

export interface ChainProps {
  expirations: ApiUsExpirationItem[];
  chain: ApiUsOptionChainResponse | null;
  loading: boolean;
}

const cycles: Record<UsCycleFilter, string> = {
  ALL: "全部",
  "0DTE": "当日到期",
  WEEKLY: "周度",
  MONTHLY: "月度",
};

export function ChainFilters({ expirations, chain, loading }: ChainProps) {
  const cycle = useTerminalStore((s) => s.usCycleFilter);
  const setCycle = useTerminalStore((s) => s.setUsCycleFilter);
  const active = useTerminalStore((s) => s.usSelectedExpiration);
  const setExpiration = useTerminalStore((s) => s.setUsSelectedExpiration);
  const dates = expirations.filter((e) => matchesCycle(e, cycle));
  const strip = useRef<HTMLDivElement>(null);
  const selected = active || chain?.expiration;
  useLayoutEffect(() => {
    const box = strip.current;
    const button = box?.querySelector<HTMLElement>('[aria-pressed="true"]');
    if (!box || !button) return;
    const reveal = () => {
      const left = button.getBoundingClientRect().left - box.getBoundingClientRect().left;
      if (left < 0 || left + button.offsetWidth > box.clientWidth)
        box.scrollLeft += left - (box.clientWidth - button.offsetWidth) / 2;
    };
    const observer = new ResizeObserver(reveal);
    observer.observe(box);
    reveal();
    return () => observer.disconnect();
  }, [selected, cycle, dates.length]);
  const stamp = easternStamp(chain?.as_of) || chain?.trade_date;
  return (
    <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 border-b border-hairline px-2 py-1 text-xs">
      <div role="group" aria-label="到期周期" className="flex gap-0.5 rounded-subtle border border-hairline bg-rail p-0.5">
        {(Object.keys(cycles) as UsCycleFilter[]).map((id) => (
          <button
            type="button"
            key={id}
            aria-pressed={cycle === id}
            onClick={() => {
              setCycle(id);
              setExpiration(resolveExpiry(expirations, id, active) ?? null);
            }}
            className="h-7 rounded-subtle px-2.5 font-medium text-ink2 hover:text-ink1 aria-pressed:bg-panel aria-pressed:text-optic"
          >
            {id === "0DTE" ? <OptionTermTooltip term="0DTE" /> : cycles[id]}
          </button>
        ))}
      </div>
      {chain && (
        <span className="font-mono-num ml-auto text-[11px] text-ink2" title="期权报价时间">
          <span
            className={
              chain.is_delayed === false && chain.source_mode === "advanced_live" ? "text-optic" : "text-gold"
            }
          >
            {marketStatus(chain)}
          </span>
          {stamp ? " · 美东 " + stamp : " · 时间待核"}
        </span>
      )}
      {dates.length > 0 ? (
        <div ref={strip} className="flex w-full gap-1.5 overflow-x-auto" role="group" aria-label="选择到期日">
          {dates.map((exp) => (
            <button
              key={exp.expiration}
              type="button"
              aria-pressed={selected === exp.expiration}
              onClick={() => setExpiration(exp.expiration)}
              className="font-mono-num shrink-0 rounded-subtle px-2 py-1 text-ink2 hover:bg-subtle aria-pressed:bg-gold/10 aria-pressed:text-[color:color-mix(in_srgb,var(--gold)_85%,var(--ink-1))]"
            >
              {exp.expiration} · {exp.dte === 0 ? "今日到期" : exp.dte + " 天"}
            </button>
          ))}
        </div>
      ) : (
        !loading &&
        cycle !== "ALL" && (
          <span role="status" className="text-gold">
            暂无{cycles[cycle]}合约，试试其他周期
          </span>
        )
      )}
    </div>
  );
}

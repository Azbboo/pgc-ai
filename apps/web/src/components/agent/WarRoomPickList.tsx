"use client";

import { ChartCandlestick } from "lucide-react";
import { m } from "motion/react";
import { fmtPct, fmtPrice, safeNum } from "@/lib/formatters";
import { MOTION_TRANSITIONS } from "@/lib/motionPresets";
import type { AgentPickItem } from "@/types/tradingAgent";
import { BoardBadge, SetupBadge } from "./SetupControls";
import { pickSetup } from "./pickSetup";
import { gradeCls, gradeTitle, shortCode } from "./warRoomFormat";

const columns =
  "grid grid-cols-[minmax(0,1fr)_62px_72px] items-center gap-x-1 pl-3 sm:grid-cols-[minmax(0,1fr)_76px_90px] sm:pl-4";

export function WarRoomPickList({
  picks,
  collapsingIds,
  selected,
  onSelect,
  onInspect,
}: {
  picks: AgentPickItem[];
  collapsingIds?: ReadonlySet<string>;
  selected: string;
  onSelect: (pick: AgentPickItem) => void;
  onInspect: (pick: AgentPickItem) => void;
}) {
  return (
    <div>
      <div className={`${columns} sticky top-0 z-[1] border-b border-hairline bg-rail/60 py-2 pr-10 text-right text-[11px] text-ink2 backdrop-blur-md`}>
        <span className="text-left">名称 / 行业</span>
        <span>入选价</span>
        <span>当日涨跌</span>
      </div>
      {picks.map((pick) => {
        const exiting = Boolean(collapsingIds?.has(pick.pick_id));
        const active = !exiting && selected.toUpperCase() === pick.symbol.toUpperCase();
        const setup = pickSetup(pick);
        const px = safeNum(pick.quant_facts?.price);
        const pct = safeNum(pick.quant_facts?.pct_chg, NaN);
        const rr = safeNum(pick.rr_ratio);
        const strike = safeNum(pick.strike_low);
        const stop = safeNum(pick.stop_price);
        const rowClass = `relative flex items-stretch border-b border-[color:color-mix(in_srgb,var(--line)_80%,transparent)] transition-colors ${
          active
            ? "bg-optic/10 before:pointer-events-none before:absolute before:inset-y-0 before:left-0 before:w-[2.5px] before:bg-optic"
            : "hover:bg-subtle"
        }`;
        const content = (
          <>
            <button
              type="button"
              disabled={exiting}
              onClick={() => {
                if (!exiting) onSelect(pick);
              }}
              aria-pressed={active}
              className={`${columns} min-w-0 flex-1 gap-y-1 py-2 text-right text-[13px]`}
            >
              <span className="flex min-w-0 items-center gap-1.5 text-left">
                <strong className={`truncate text-sm font-semibold ${active ? "text-[var(--control-label)]" : "text-ink1"}`}>
                  {pick.name}
                </strong>
                <span className="font-mono-num text-[11px] text-ink2">{shortCode(pick.symbol)}</span>
              </span>
              <span className="font-mono-num font-semibold">{px > 0 ? fmtPrice(px) : "—"}</span>
              <span
                className={`font-mono-num font-semibold ${pct > 0 ? "text-up" : pct < 0 ? "text-down" : "text-ink2"}`}
              >
                {fmtPct(pct)}
              </span>
              <span className="col-span-3 flex min-w-0 items-center gap-1.5 text-[11px] text-ink2">
                <SetupBadge setup={setup} />
                <span className={`shrink-0 rounded-subtle border px-1.5 py-px font-medium ${gradeCls(pick.grade)}`}>
                  {gradeTitle(pick.grade)}
                </span>
                <BoardBadge boards={pick.quant_facts?.boards} />
                <span className="truncate">{pick.industry}</span>
              </span>
              <span className="col-span-3 flex min-w-0 items-center gap-2 text-[11px] text-ink2">
                <span className="truncate text-left" title={setup.reason}>{setup.reason}</span>
                <span className="ml-auto shrink-0">
                  低吸{" "}
                  <span className={`font-mono-num ${strike > 0 ? "text-gold" : "text-ink2"}`}>
                    {strike > 0 ? fmtPrice(strike) : "—"}
                  </span>
                </span>
                <span className="shrink-0">
                  止损{" "}
                  <span className={`font-mono-num ${stop > 0 ? "text-down" : "text-ink2"}`}>
                    {stop > 0 ? fmtPrice(stop) : "—"}
                  </span>
                </span>
                {rr > 0 && (
                  <span className="hidden shrink-0 2xl:inline" title="按低吸区上沿计算">
                    低吸盈亏比 <span className="font-mono-num text-ink1">{fmtPrice(rr, 1)}:1</span>
                  </span>
                )}
              </span>
            </button>
            <button
              type="button"
              disabled={exiting}
              title={`查看${pick.name}的走势与情报`}
              className="flex w-10 shrink-0 items-center justify-center text-ink2 hover:bg-optic/10 hover:text-optic"
              onClick={() => {
                if (!exiting) onInspect(pick);
              }}
            >
              <ChartCandlestick size={16} />
            </button>
          </>
        );
        if (exiting) {
          return (
            <m.article
              key={pick.pick_id}
              data-exiting="true"
              aria-hidden="true"
              initial={{ opacity: 1, height: "auto" }}
              animate={{ opacity: 0, height: 0 }}
              transition={MOTION_TRANSITIONS.rowCollapse}
              className={`${rowClass} pointer-events-none overflow-hidden`}
            >
              {content}
            </m.article>
          );
        }
        return (
          <article key={pick.pick_id} className={rowClass}>
            {content}
          </article>
        );
      })}
    </div>
  );
}

"use client";

import type { HoldingsMode, HoldingsScope } from "@/types/terminal";
import type { HoldingsViewMode } from "./holdingsController";

interface HoldingsWorkbarPopoverProps {
  viewMode: HoldingsViewMode;
  days: 10 | 20 | 30;
  mode: HoldingsMode;
  scope: HoldingsScope;
  includeExit: boolean;
  search: string;
  onChangeViewMode: (v: HoldingsViewMode) => void;
  onChangeDays: (d: 10 | 20 | 30) => void;
  onChangeMode: (m: HoldingsMode) => void;
  onChangeScope: (s: HoldingsScope) => void;
  onChangeIncludeExit: (v: boolean) => void;
  onChangeSearch: (q: string) => void;
}

export function HoldingsWorkbarPopover({
  viewMode,
  days,
  mode,
  scope,
  includeExit,
  search,
  onChangeViewMode,
  onChangeDays,
  onChangeMode,
  onChangeScope,
  onChangeIncludeExit,
  onChangeSearch,
}: HoldingsWorkbarPopoverProps) {
  return (
    <div className="space-y-2.5 text-[11px]">
      <div className="flex items-center justify-between gap-2 lg:hidden">
        <span className="font-semibold text-ink2">排行视角</span>
        <div className="flex items-center gap-1 rounded-subtle border border-hairline bg-subtle p-0.5">
          {(["stocks", "traders"] as const).map((view) => (
            <button
              key={view}
              type="button"
              aria-pressed={viewMode === view}
              onClick={() => onChangeViewMode(view)}
              className="rounded-subtle px-2 py-0.5 font-semibold aria-pressed:bg-panel aria-pressed:text-optic"
            >
              {view === "stocks" ? "个股持仓" : "游资组合"}
            </button>
          ))}
        </div>
      </div>
      <div className="flex items-center justify-between gap-2 lg:hidden">
        <span className="font-semibold text-ink2">回溯窗口</span>
        <div className="flex items-center rounded-subtle border border-hairline bg-subtle p-0.5">
          {([10, 20, 30] as const).map((d) => (
            <button
              key={d}
              type="button"
              aria-pressed={days === d}
              onClick={() => onChangeDays(d)}
              className="font-mono-num rounded-subtle px-2 py-0.5 aria-pressed:bg-panel aria-pressed:text-optic"
            >
              {d}日
            </button>
          ))}
        </div>
      </div>
      <div className="space-y-1">
        <span className="font-semibold text-ink2">持仓金额口径</span>
        <div className="flex rounded-subtle border border-hairline bg-subtle p-0.5">
          {(["calibrated", "raw_net"] as const).map((m) => (
            <button
              key={m}
              type="button"
              onClick={() => onChangeMode(m)}
              aria-pressed={mode === m}
              className="flex-1 rounded-subtle px-2 py-1 hover:text-ink1 aria-pressed:bg-panel aria-pressed:font-semibold aria-pressed:text-gold"
              title={m === "calibrated" ? "按建仓日后收盘涨跌幅估算现值" : "统计期内龙虎榜累计买入减卖出"}
            >
              {m === "calibrated" ? "估算现值" : "原始净额"}
            </button>
          ))}
        </div>
      </div>
      <div className="space-y-1">
        <span className="font-semibold text-ink2">席位范围</span>
        <div role="group" aria-label="席位范围" className="grid grid-cols-3 rounded-subtle border border-hairline bg-subtle p-0.5">
          {(
            [
              ["hotmoney", "高可信游资"],
              ["hotmoney_inst", "游资与机构"],
              ["all_active", "全部活跃席位"],
            ] as const
          ).map(([value, label]) => (
            <button
              key={value}
              type="button"
              aria-pressed={scope === value}
              onClick={() => onChangeScope(value)}
              className="rounded-subtle px-1 py-1 text-center hover:text-ink1 aria-pressed:bg-panel aria-pressed:font-semibold aria-pressed:text-optic"
            >
              {label}
            </button>
          ))}
        </div>
      </div>
      <label className="flex cursor-pointer items-center justify-between gap-2 rounded-subtle border border-hairline bg-subtle px-2.5 py-1.5 text-ink1">
        <span>含疑似离场仓位</span>
        <input
          type="checkbox"
          checked={includeExit}
          onChange={(e) => onChangeIncludeExit(e.target.checked)}
          className="accent-optic"
        />
      </label>
      <div className="space-y-1 lg:hidden">
        <span className="font-semibold text-ink2">搜股票 / 代码 / 游资</span>
        <input
          type="search"
          aria-label="移动端搜股票、代码或游资"
          placeholder="搜股票 / 代码 / 游资"
          value={search}
          onChange={(e) => onChangeSearch(e.target.value)}
          className="h-7 w-full rounded-subtle border border-hairline bg-subtle px-2 text-ink1 focus:border-optic"
        />
      </div>
    </div>
  );
}

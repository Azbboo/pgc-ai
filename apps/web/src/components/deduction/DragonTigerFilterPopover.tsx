"use client";

import type { ReactNode } from "react";
import { X } from "lucide-react";
import {
  CAMP_LABELS,
  FLAG_LABELS,
  type BoardCategory,
  type BoardFilter,
} from "./lhbHelpers";

interface DragonTigerFilterPopoverProps {
  categories: readonly (readonly [BoardCategory, string, number])[];
  filter: BoardFilter;
  activeFilterCount: number;
  realMainToggle: ReactNode;
  onSelectCategory: (cat: BoardCategory) => void;
  onChangeQuery: (q: string) => void;
  onResetAll: () => void;
}

export function DragonTigerFilterPopover({
  categories,
  filter,
  activeFilterCount,
  realMainToggle,
  onSelectCategory,
  onChangeQuery,
  onResetAll,
}: DragonTigerFilterPopoverProps) {
  return (
    <div className="space-y-2.5 text-[11px]">
      <div className="space-y-1">
        <span className="font-semibold text-ink2">上榜结构分类</span>
        <div className="flex flex-wrap gap-1">
          {categories.map(([category, label, count]) => (
            <button
              key={category}
              type="button"
              aria-pressed={filter.category === category}
              onClick={() => onSelectCategory(category)}
              className="rounded-subtle border border-hairline bg-subtle px-2 py-1 text-ink2 hover:text-ink1 aria-pressed:border-optic/50 aria-pressed:bg-optic/10 aria-pressed:text-optic"
            >
              {label} <span className="font-mono-num">{count}</span>
            </button>
          ))}
        </div>
      </div>
      <div className="flex items-center justify-between gap-2">
        <span className="font-semibold text-ink2">屏蔽量化·拉萨</span>
        {realMainToggle}
      </div>
      <div className="space-y-1">
        <span className="font-semibold text-ink2">搜索代码/名称/题材</span>
        <input
          type="search"
          value={filter.query}
          placeholder="搜索代码/名称/题材"
          aria-label="移动端搜索代码/名称/题材"
          onChange={(e) => onChangeQuery(e.target.value)}
          className="h-7 w-full rounded-subtle border border-hairline bg-subtle px-2 text-ink1 focus:border-optic"
        />
      </div>
      {activeFilterCount > 0 && (
        <button
          type="button"
          onClick={onResetAll}
          className="w-full rounded-subtle border border-hairline py-1 text-center font-semibold text-optic hover:bg-subtle"
        >
          重置全部筛选
        </button>
      )}
    </div>
  );
}

interface DeepLinkBarProps {
  camp: BoardFilter["camp"];
  flag: BoardFilter["flag"];
  focusSymbol: string;
  onClearCamp: () => void;
  onClearFlag: () => void;
  onClearSymbol: () => void;
  onResetAll: () => void;
}

export function DragonTigerDeepLinkBar({
  camp,
  flag,
  focusSymbol,
  onClearCamp,
  onClearFlag,
  onClearSymbol,
  onResetAll,
}: DeepLinkBarProps) {
  if (!camp && !flag && !focusSymbol) return null;
  return (
    <div
      role="region"
      aria-label="当前深链筛选"
      className="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-hairline bg-panel px-3 py-1.5 text-[11px]"
    >
      {camp && (
        <button
          type="button"
          onClick={onClearCamp}
          className="inline-flex items-center gap-1 rounded-subtle border border-optic/50 bg-optic/15 px-2 py-0.5 font-semibold text-optic hover:bg-optic/20"
        >
          阵营：{CAMP_LABELS[camp]}
          <X className="h-3 w-3" />
        </button>
      )}
      {flag && (
        <button
          type="button"
          onClick={onClearFlag}
          className="inline-flex items-center gap-1 rounded-subtle border border-gold/50 bg-gold/15 px-2 py-0.5 font-semibold text-gold hover:bg-gold/20"
        >
          标记：{FLAG_LABELS[flag]}
          <X className="h-3 w-3" />
        </button>
      )}
      {focusSymbol && (
        <button
          type="button"
          onClick={onClearSymbol}
          className="font-mono-num inline-flex items-center gap-1 rounded-subtle border border-up/50 bg-up/15 px-2 py-0.5 font-semibold text-up hover:bg-up/20"
        >
          定位：{focusSymbol}
          <X className="h-3 w-3" />
        </button>
      )}
      <button
        type="button"
        onClick={onResetAll}
        className="ml-auto text-ink2 hover:text-optic hover:underline"
      >
        清除筛选
      </button>
    </div>
  );
}

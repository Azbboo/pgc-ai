"use client";

import { Download, Search, X } from "lucide-react";
import type { MarketSearchHit } from "@/types/market";
import type {
  SafetySpaceDayCell,
  SafetySpaceFilterKey,
  SafetySpaceMatrixResponse,
  SafetySpaceMode,
  SafetySpacePoolKey,
  SafetySpaceSortKey,
} from "@/types/theme";

const POOL_TABS: Array<{ key: SafetySpacePoolKey; label: string }> = [
  { key: "limit_10", label: "10%涨停池" },
  { key: "limit_20", label: "20%双创池" },
  { key: "limit_30", label: "30%北交所" },
  { key: "ladder_2plus", label: "连板高标池" },
  { key: "hot_10d", label: "近10日牛股池" },
  { key: "watchlist", label: "我的自选/作战池" },
];

const SORT_OPTIONS: Array<{ key: SafetySpaceSortKey; label: string }> = [
  { key: "cum_10d", label: "按 T+10 累计可涨" },
  { key: "t1_pct", label: "按明日安全空间" },
  { key: "consec_limit", label: "按可连续涨停天数" },
  { key: "boards", label: "按当前连板数" },
  { key: "danger_first", label: "高危逼近红线优先" },
];

const INDEX_ASSUMPTIONS: Array<{ val: number; label: string }> = [
  { val: -1.0, label: "弱市 -1%" },
  { val: 0.0, label: "走平 0%" },
  { val: 1.0, label: "强市 +1%" },
];

export function bottleneckLabel(code: SafetySpaceDayCell["bottleneck"]): string {
  if (code === "10D_100") return "受限于 10日+100% 红线";
  if (code === "30D_200") return "受限于 30日+200% 红线";
  return "红线畅通可封板";
}

function fmtSigned(v: number, digits = 2): string {
  const safe = Number.isFinite(v) ? v : 0;
  return `${safe >= 0 ? "+" : ""}${safe.toFixed(digits)}%`;
}

interface Props {
  pool: SafetySpacePoolKey;
  onPoolChange: (pool: SafetySpacePoolKey) => void;
  mode: SafetySpaceMode;
  onModeChange: (mode: SafetySpaceMode) => void;
  assumedIdx: number;
  onAssumedIdxChange: (val: number) => void;
  sortBy: SafetySpaceSortKey;
  onSortByChange: (val: SafetySpaceSortKey) => void;
  filterMode: SafetySpaceFilterKey;
  onFilterModeChange: (val: SafetySpaceFilterKey) => void;
  searchQ: string;
  onSearchQChange: (val: string) => void;
  searchHits: MarketSearchHit[];
  onClearSearch: () => void;
  onPinStock: (hit: MarketSearchHit) => void;
  data: SafetySpaceMatrixResponse | null;
  tradeDate: string;
  hoveredCell: { name: string; cell: SafetySpaceDayCell } | null;
  onExportPoster: () => void;
}

export function SafetySpaceToolbar({
  pool,
  onPoolChange,
  mode,
  onModeChange,
  assumedIdx,
  onAssumedIdxChange,
  sortBy,
  onSortByChange,
  filterMode,
  onFilterModeChange,
  searchQ,
  onSearchQChange,
  searchHits,
  onClearSearch,
  onPinStock,
  data,
  tradeDate,
  hoveredCell,
  onExportPoster,
}: Props) {
  const rowCount = data?.rows.length ?? 0;

  return (
    <div className="panel-card space-y-2.5 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          {POOL_TABS.map((tab) => (
            <button
              key={tab.key}
              type="button"
              onClick={() => onPoolChange(tab.key)}
              className={`rounded-md px-2.5 py-1 text-xs font-medium transition-colors ${
                pool === tab.key
                  ? "bg-up/15 font-bold text-up ring-1 ring-up/40"
                  : "bg-subtle text-ink2 hover:text-ink1"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-3 text-[11px]">
          <div className="flex items-center gap-2 text-ink2">
            <span className="flex items-center gap-1">
              <i className="inline-block h-3 w-4 rounded-sm border border-amber-500/80 bg-amber-400/90" />
              可涨停
            </span>
            <span className="flex items-center gap-1">
              <i className="inline-block h-3 w-4 rounded-sm border border-gold/40 bg-gold/15" />
              可涨
            </span>
            <span className="flex items-center gap-1">
              <i className="inline-block h-3 w-4 rounded-sm border border-optic/25 bg-optic/10" />
              无空间
            </span>
          </div>

          <button
            type="button"
            disabled={rowCount === 0}
            onClick={onExportPoster}
            className="flex items-center gap-1 rounded border border-hairline bg-subtle px-2.5 py-1 text-[11px] font-medium text-ink1 hover:border-optic disabled:opacity-40"
          >
            <Download className="h-3.5 w-3.5 text-optic" />
            导出高清矩阵图
          </button>
        </div>
      </div>

      {/* Mode / Index Assumption / Sort / Filter / Search Pin */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-hairline pt-2 text-[11px]">
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center rounded bg-subtle p-0.5">
            <button
              type="button"
              onClick={() => onModeChange("EXACT")}
              className={`rounded px-2 py-0.5 font-medium ${
                mode === "EXACT" ? "bg-panel font-semibold text-optic" : "text-ink2 hover:text-ink1"
              }`}
            >
              精确扣指数
            </button>
            <button
              type="button"
              onClick={() => onModeChange("SIMPLE")}
              className={`rounded px-2 py-0.5 font-medium ${
                mode === "SIMPLE" ? "bg-panel font-semibold text-gold" : "text-ink2 hover:text-ink1"
              }`}
            >
              简化纯涨幅
            </button>
          </div>

          {mode === "EXACT" && (
            <div className="flex items-center gap-1 rounded bg-subtle p-0.5">
              <span className="px-1.5 text-[10px] text-ink2">未来大盘:</span>
              {INDEX_ASSUMPTIONS.map((item) => (
                <button
                  key={item.val}
                  type="button"
                  onClick={() => onAssumedIdxChange(item.val)}
                  className={`font-mono-num rounded px-1.5 py-0.5 text-[10.5px] ${
                    assumedIdx === item.val
                      ? "bg-panel font-semibold text-ink1"
                      : "text-ink2 hover:text-ink1"
                  }`}
                >
                  {item.label}
                </button>
              ))}
            </div>
          )}

          <div className="flex items-center gap-1 rounded bg-subtle p-0.5">
            {(
              [
                { k: "all", label: "全部" },
                { k: "t1_limit_up", label: "明日可涨停" },
                { k: "near_redline", label: "逼近红线" },
              ] as const
            ).map((f) => (
              <button
                key={f.k}
                type="button"
                onClick={() => onFilterModeChange(f.k)}
                className={`rounded px-2 py-0.5 ${
                  filterMode === f.k ? "bg-panel font-semibold text-ink1" : "text-ink2 hover:text-ink1"
                }`}
              >
                {f.label}
              </button>
            ))}
          </div>

          <select
            value={sortBy}
            onChange={(e) => onSortByChange(e.target.value as SafetySpaceSortKey)}
            className="rounded border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink1 outline-none focus:border-optic"
          >
            {SORT_OPTIONS.map((opt) => (
              <option key={opt.key} value={opt.key}>
                {opt.label}
              </option>
            ))}
          </select>
        </div>

        {/* Inline Stock Search to Pin */}
        <div className="relative w-full sm:w-64">
          <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink2" />
          <input
            type="text"
            value={searchQ}
            onChange={(e) => onSearchQChange(e.target.value)}
            placeholder="搜代码/简称/拼音加入对比..."
            className="w-full rounded border border-hairline bg-subtle py-1 pl-7 pr-6 text-[11px] text-ink1 placeholder:text-ink3 outline-none focus:border-optic"
          />
          {searchQ && (
            <button
              type="button"
              onClick={onClearSearch}
              className="absolute right-1.5 top-1/2 -translate-y-1/2 text-ink2 hover:text-ink1"
            >
              <X className="h-3 w-3" />
            </button>
          )}
          {searchHits.length > 0 && (
            <div className="absolute right-0 top-full z-40 mt-1 max-h-60 w-full overflow-y-auto rounded-md border border-line-strong bg-panel p-1 shadow-xl">
              {searchHits.map((hit) => (
                <button
                  key={hit.symbol}
                  type="button"
                  onClick={() => onPinStock(hit)}
                  className="flex w-full items-center justify-between rounded px-2 py-1.5 text-left text-[11px] hover:bg-subtle"
                >
                  <span>
                    <b className="text-ink1">{hit.name}</b>
                    <span className="font-mono-num ml-1.5 text-[10px] text-ink2">{hit.code}</span>
                  </span>
                  <span className="text-[10px] text-optic">+ 加入对比</span>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Summary Strip & Hover Cell Inspector */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded bg-subtle/70 px-2.5 py-1.5 text-[11px]">
        <div className="flex flex-wrap items-center gap-3 text-ink2">
          <span>
            基准交易日：<b className="font-mono-num text-ink1">{data?.trade_date || tradeDate}</b>
          </span>
          <span>
            池内标的：<b className="font-mono-num text-ink1">{data?.summary.total_count ?? 0}</b> 只
          </span>
          <span>
            明日可涨停：<b className="font-mono-num text-gold">{data?.summary.t1_limit_up_count ?? 0}</b> 只
          </span>
          <span>
            逼近红线：<b className="font-mono-num text-purpleWarn">{data?.summary.near_redline_count ?? 0}</b> 只
          </span>
          <span>
            平均十日空间：
            <b className="font-mono-num text-up">
              {fmtSigned(data?.summary.avg_cum_10d_pct ?? 0)}
            </b>
          </span>
        </div>

        <div className="text-[10.5px] text-ink2">
          {hoveredCell ? (
            <span className="font-mono-num flex flex-wrap items-center gap-2 text-ink1">
              <b>{hoveredCell.name}</b>
              <span className="text-optic">
                {hoveredCell.cell.label} ({hoveredCell.cell.mmdd})
              </span>
              <span>安全上限 ¥{hoveredCell.cell.safe_cap_price.toFixed(2)}</span>
              <span className="text-purpleWarn">
                触线 ¥{hoveredCell.cell.trigger_price.toFixed(2)} ({fmtSigned(hoveredCell.cell.trigger_pct)})
              </span>
              <span className="text-ink2">· {bottleneckLabel(hoveredCell.cell.bottleneck)}</span>
              {hoveredCell.cell.window_released && hoveredCell.cell.rolled_off_date && (
                <span className="text-gold">
                  · 滚出 {hoveredCell.cell.rolled_off_date.slice(5)} 释放空间
                </span>
              )}
            </span>
          ) : (
            <span>悬停任意格子查看安全上限价与释放原因 · 点击行展开控异动沙盘</span>
          )}
        </div>
      </div>
    </div>
  );
}

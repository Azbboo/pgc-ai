"use client";

import { InfoTip } from "@/components/shared/InfoTip";
import { Download, LayoutGrid, Radar, Search, X } from "lucide-react";
import { UnderlineTabs, type UnderlineTabItem } from "@/components/shared/UnderlineTabs";
import type { MarketSearchHit } from "@/types/market";
import type {
  SafetySpaceDayCell,
  SafetySpaceFilterKey,
  SafetySpaceMatrixResponse,
  SafetySpaceMode,
  SafetySpacePoolKey,
  SafetySpaceSortKey,
} from "@/types/theme";

import { fmtPct, fmtPrice } from "@/lib/formatters";
import css from "./AnomalyAlert.module.css";

export type SafetyView = "alert" | "matrix";

const POOL_TABS: UnderlineTabItem<SafetySpacePoolKey>[] = [
  { key: "all_danger", label: "全市场高危预警", tone: "purple" },
  { key: "ladder_2plus", label: "连板高标池", tone: "up" },
  { key: "limit_10", label: "10%涨停池", tone: "up" },
  { key: "limit_20", label: "20%双创池", tone: "up" },
  { key: "limit_30", label: "30%北交所", tone: "up" },
  { key: "hot_10d", label: "十日或三十日强势", tone: "up" },
  { key: "watchlist", label: "我的观察", tone: "up" },
];

const sortChoices = [
  ["danger_first", "最易异动优先"], ["boards", "连板高度"], ["cum_10d", "10日空间最大"],
] as const;
const extraSorts = [["t1_pct", "次日模拟涨幅"], ["consec_limit", "可连续涨停天数"]] as const;

function Choices<T extends string | number>({ label, choices, value, choose }: {
  label: string;
  choices: readonly (readonly [T, string])[];
  value: T;
  choose: (key: T) => void;
}) {
  return (
    <div role="group" aria-label={label} className={css.options}>
      <span>{label}</span>
      {choices.map(([key, text]) => (
        <button key={key} aria-pressed={key === value} onClick={() => choose(key)}>{text}</button>
      ))}
    </div>
  );
}

export function bottleneckLabel(code: SafetySpaceDayCell["bottleneck"]): string {
  if (code === "10D_100") return "受限于 10日+100% 红线";
  if (code === "30D_200") return "受限于 30日+200% 红线";
  return "红线畅通可封板";
}

interface Props {
  viewMode: SafetyView;
  onViewModeChange: (view: SafetyView) => void;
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
  viewMode,
  onViewModeChange,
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
  const summary = data?.summary;
  const filters = [
    ["all", "全部高危", summary?.total_count],
    ["severe_tomorrow", "明日即触严重异动", summary?.severe_tomorrow_count],
    ["ord_3d_imminent", "临近3日异动", summary?.ord_3d_imminent_count],
    ["near_redline", "压线控异动", summary?.near_redline_count],
  ] as const;
  const matrix = viewMode === "matrix";

  return (
    <div className={"panel-card " + css.toolbar}>
      <UnderlineTabs ariaLabel="异动推演股票池" items={POOL_TABS} activeKey={pool} onChange={onPoolChange} size="sm" />
      <div className={css.bar}>
        <div role="group" aria-label="异动预警筛选" className={css.filters}>
          {filters.map(([value, text, count]) => (
            <button key={value} data-filter={value} aria-pressed={filterMode === value}
              title={value === "severe_tomorrow" ? "包括已接近严重异动红线的标的，触发条件见各股判断" : undefined}
              onClick={() => onFilterModeChange(value)}>
              {text} <b>{Number.isFinite(count) ? count : "—"}</b>
            </button>
          ))}
          {matrix && (
            <button aria-pressed={filterMode === "t1_limit_up"} onClick={() => onFilterModeChange("t1_limit_up")}>
              次日模拟涨停 <b>{summary?.t1_limit_up_count ?? "—"}</b>
            </button>
          )}
        </div>
        <div className={css.views} role="group" aria-label="推演视图">
          <button aria-pressed={!matrix} onClick={() => onViewModeChange("alert")}><Radar size={14} />高危预警榜</button>
          <button aria-pressed={matrix} onClick={() => onViewModeChange("matrix")}><LayoutGrid size={14} />10日全景矩阵</button>
        </div>
      </div>
      <div className={css.bar}>
        <Choices label="口径" value={mode} choose={onModeChange} choices={[["EXACT", "指数偏离"], ["SIMPLE", "纯涨幅"]]} />
        {mode === "EXACT" && (
          <Choices label="指数假设" value={assumedIdx} choose={onAssumedIdxChange} choices={[[-1, "-1%"], [0, "0%"], [1, "+1%"]]} />
        )}
        <Choices label="排序" value={sortBy} choose={onSortByChange}
          choices={matrix ? [...sortChoices, ...extraSorts] : sortChoices} />
        <div className={css.search}>
          <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink2" />
          <input
            type="text"
            value={searchQ}
            onChange={(e) => onSearchQChange(e.target.value)}
            aria-label="搜索股票置顶对比"
            placeholder="搜代码、简称或拼音置顶对比"
            className="w-full rounded-subtle border border-hairline bg-subtle py-1 pl-7 pr-6 text-[11px] text-ink1 placeholder:text-ink2 outline-none focus:border-optic"
          />
          {searchQ && (
            <button
              type="button"
              aria-label="清除搜索"
              onClick={onClearSearch}
              className="absolute right-1.5 top-1/2 -translate-y-1/2 text-ink2 hover:text-ink1"
            >
              <X className="h-3 w-3" />
            </button>
          )}
          {searchHits.length > 0 && (
            <div className="absolute right-0 top-full z-40 mt-1 max-h-60 w-full overflow-y-auto rounded-subtle border border-line-strong bg-panel p-1 shadow-lg">
              {searchHits.map((hit) => (
                <button
                  key={hit.symbol}
                  type="button"
                  onClick={() => onPinStock(hit)}
                  className="flex w-full items-center justify-between rounded-subtle px-2 py-1.5 text-left text-[11px] hover:bg-subtle"
                >
                  <span>
                    <b className="text-ink1">{hit.name}</b>
                    <span className="font-mono-num tabular-nums ml-1.5 text-[10px] text-ink2">{hit.code}</span>
                  </span>
                  <span className="text-[10px] text-optic">+ 加入对比</span>
                </button>
              ))}
            </div>
          )}
        </div>
        <button disabled={!data?.rows?.length} onClick={onExportPoster} className={css.export}>
          <Download size={14} />导出高清矩阵图
        </button>
      </div>
      <div className={css.summary}>
        <span>基准日 <time>{data?.trade_date || tradeDate || "—"}</time></span>
        <span>共 <b>{summary?.total_count ?? "—"}</b> 只，含置顶对比</span>
        {matrix && (
          <>
            <span>十日平均模拟涨幅 <b>{fmtPct(summary?.avg_cum_10d_pct)}</b></span>
            <span>金色为模拟涨停 · 圆点为旧低价滚出</span>
          </>
        )}
        {hoveredCell ? (
          <span>
            {hoveredCell.name} {hoveredCell.cell.label} · 模拟上限 ¥{fmtPrice(hoveredCell.cell.safe_cap_price)}
            {" · 触线 ¥"}{fmtPrice(hoveredCell.cell.trigger_price)} ({fmtPct(hoveredCell.cell.trigger_pct)})
            {" · "}{bottleneckLabel(hoveredCell.cell.bottleneck)}
            {hoveredCell.cell.window_released && " · 旧低价滚出释放空间"}
          </span>
        ) : <InfoTip label="异动推演操作" content="选择个股行展开沙盘，悬停色块查看模拟上限。" />}
      </div>
    </div>
  );
}

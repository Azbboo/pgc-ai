"use client";

import { Clock, PanelLeftOpen, EyeOff } from "lucide-react";
import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { cnSession } from "@/lib/domesticSession";
import { fmtPct, safeNum } from "@/lib/formatters";
import type {
  StrategyArenaPayload, StrategyArenaSelectionId, StrategyTimelineResponse, TimelineFilter, TimelineSort, TimelineSummary,
} from "@/types/terminal";
import { direction, IntradayTimelineRow, type SignalActions } from "./IntradayTimelineRow";
import { defaultFilters, type TimelineFilters, type useIntradayTimeline } from "./useIntradayTimeline";
import styles from "./IntradayTimeline.module.css";

type Props = {
  timeline: ReturnType<typeof useIntradayTimeline>;
  actions: SignalActions;
  historical: boolean;
  selectionId: StrategyArenaSelectionId;
  strategies: StrategyArenaPayload["strategies"];
  onScene: (id: StrategyArenaSelectionId) => void;
  onTable: () => void;
  navCollapsed: boolean;
  onExpandNav: () => void;
  onOpenMobileNav: () => void;
};

function SummaryStrip({ summary: s, historical }: { summary: TimelineSummary; historical: boolean }) {
  const metrics = [
    {
      label: historical ? "当日触发" : "今日触发", value: safeNum(s.total_count) + " 只",
      note: `在榜 ${safeNum(s.active_count)} · 封板 ${safeNum(s.limit_up_count)} · 退出 ${safeNum(s.faded_count)}`,
    },
    {
      label: "触发后上涨率", value: fmtPct(s.win_rate_after_pct, 2, false),
      note: `${safeNum(s.positive_after_count)}/${safeNum(s.total_count)} 只上涨`,
    },
    { label: "触发后均益", value: s.avg_after_pct === 0 ? "+0.00%" : fmtPct(s.avg_after_pct), tone: direction(s.avg_after_pct) },
    { label: "触发后平均最高", value: s.avg_peak_pct === 0 ? "+0.00%" : fmtPct(s.avg_peak_pct), tone: direction(s.avg_peak_pct) },
    { label: "封板转化", value: safeNum(s.limit_up_count) + " 只", note: fmtPct(s.limit_up_rate_pct, 2, false) },
  ];
  return (
    <dl aria-label="全天兑现摘要" className={styles.summary}>
      {metrics.map(({ label, value, note, tone }) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd className="font-mono-num tabular-nums">
            <strong className={tone || "text-ink1"}>{value}</strong>
            {note && <span>{note}</span>}
          </dd>
        </div>
      ))}
    </dl>
  );
}

type Controls = {
  summary?: TimelineSummary;
  filters: TimelineFilters;
  onFilter: (next: TimelineFilters) => void;
} & Pick<Props, "historical" | "selectionId" | "strategies" | "onScene" | "navCollapsed" | "onExpandNav" | "onOpenMobileNav">;

export function TimelineToolbar({
  summary, filters, onFilter, historical, selectionId, strategies, onScene, navCollapsed, onExpandNav, onOpenMobileNav,
}: Controls) {
  const scene = selectionId === "opportunities" ? "全部机会" : selectionId === "resonance" ? "多策略共振"
    : strategies.find((s) => s.strategy_id === selectionId)?.short_name || "策略目录";
  const buttons: [TimelineFilter, string, number | undefined][] = [
    ["ALL", "全部", summary?.total_count], ["ACTIVE", "仍在榜", summary?.active_count],
    ["LIMIT_UP", "触发后封板", summary?.limit_up_count], ["FADED", "已退出", summary?.faded_count],
  ];
  return (
    <div className={styles.toolbar}>
      {historical ? (
        <PrecisionSelect<StrategyArenaSelectionId>
          aria-label="时间轴策略" variant="compact" value={selectionId} onChange={onScene}
          className="max-w-40"
          options={[
            ["opportunities", "全部机会"], ["resonance", "多策略共振"],
            ...strategies.map((s) => [s.strategy_id, s.name || s.short_name] as const),
          ]}
        />
      ) : (
        <>
          <button type="button" id="screener-nav-button" aria-label={`策略目录，${scene}`} aria-haspopup="dialog" onClick={onOpenMobileNav}
            className="flex max-w-40 items-center gap-1 rounded bg-subtle px-2 py-1.5 text-ink1 lg:hidden">
            <PanelLeftOpen size={14} /><span className="truncate">{scene}</span>
          </button>
          {navCollapsed && (
            <button type="button" onClick={onExpandNav} aria-label={`展开策略目录，${scene}`} className="hidden items-center gap-1 text-optic lg:flex">
              <PanelLeftOpen size={14} />{scene}
            </button>
          )}
        </>
      )}
      {summary && (
        <>
          <div role="group" aria-label="信号状态" className={styles.filters}>
            {buttons.map(([id, label, count]) => (
              <button type="button" key={id} aria-pressed={id === filters.status} onClick={() => onFilter({ ...filters, status: id })}>
                {label} <span className="font-mono-num tabular-nums">({safeNum(count)})</span>
              </button>
            ))}
          </div>
          <button
            type="button" aria-pressed={filters.hideFlash}
            title="仅看持续确认（≥3 次）、已封板或竞价信号"
            onClick={() => onFilter({ ...filters, hideFlash: !filters.hideFlash })}
            className="ml-auto flex items-center gap-1 rounded px-1.5 py-1.5 hover:text-ink1 aria-pressed:bg-optic/10 aria-pressed:text-optic"
          >
            <EyeOff size={13} />隐藏闪现
            {safeNum(summary.flash_count) > 0 && <span className="font-mono-num tabular-nums">{summary.flash_count}</span>}
          </button>
          <PrecisionSelect<TimelineSort>
            aria-label="时间轴排序" variant="compact" value={filters.sortBy} onChange={(sortBy) => onFilter({ ...filters, sortBy })}
            options={[
              ["latest_first", "最新触发"], ["earliest_first", "最早触发"],
              ["after_pct", "触发后涨跌"], ["peak_pct", "触发后最高"],
            ]}
          />
        </>
      )}
    </div>
  );
}

function Signals({ payload, sortBy, ...rowProps }: {
  payload: StrategyTimelineResponse;
  sortBy: TimelineSort;
  actions: SignalActions;
  closed: boolean;
  historical: boolean;
}) {
  const aggregate = payload.strategy_id === "opportunities" || payload.strategy_id === "resonance";
  const ranked = sortBy === "after_pct" || sortBy === "peak_pct";
  const segments = sortBy === "latest_first" ? [...payload.segments].reverse() : payload.segments;
  const labels = new Map(segments.map((s) => [s.key, s.label]));
  const groups = ranked
    ? [{ key: "ranked", label: "", items: payload.items }]
    : segments.map((s) => ({ ...s, items: payload.items.filter((item) => item.segment_key === s.key) }));
  return (
    <div data-preview-list="盘中时间轴" className={styles.stream}>
      {groups.filter((group) => group.items.length > 0).map(({ key, label, items }) => (
        <section key={key}>
          {label && (
            <h3 className="font-mono-num tabular-nums flex items-center gap-2 bg-subtle px-2 py-1.5 text-xs font-semibold text-ink1">
              <span className="h-3 w-0.5 rounded bg-optic" />{label}
              <span className="text-[11px] font-normal text-ink2">{items.length} 只</span>
            </h3>
          )}
          {items.map((item) => (
            <IntradayTimelineRow key={item.symbol} item={item} {...rowProps}
              aggregate={aggregate} segment={ranked ? labels.get(item.segment_key) : undefined} />
          ))}
        </section>
      ))}
    </div>
  );
}

export function IntradayTimelineView({ timeline, actions, onTable, ...controls }: Props) {
  const { payload, filters, setFilters, error, changing, refetchTimeline } = timeline;
  const { historical, onScene } = controls;
  const now = cnSession(new Date());
  const beforeOpen = !historical && payload?.trade_date === now.day && now.state === "trading" && now.minute < 565;
  const past = historical || Boolean(payload && payload.trade_date < now.day);
  const reset = () => {
    setFilters(defaultFilters);
    if (!payload?.summary.total_count) onScene("opportunities");
  };

  return (
    <section aria-label="盘中全天时间轴" aria-busy={timeline.fetching} className={styles.timeline}>
      {payload?.has_timeline_data && (
        <SummaryStrip summary={payload.summary} historical={past} />
      )}
      <TimelineToolbar {...controls} summary={payload?.has_timeline_data ? payload.summary : undefined}
        filters={filters} onFilter={setFilters} />
      {error && (
        <div role="status" className="flex flex-wrap items-center justify-center gap-2 bg-subtle p-3 text-xs">
          {payload ? "更新失败，暂时保留上次记录。" : "时间轴加载失败，请核对日期与板块限定。"}
          <button type="button" className="desk-button text-optic" onClick={() => void refetchTimeline()}>重试</button>
          <button type="button" className="desk-button" onClick={onTable}>切回明细表</button>
        </div>
      )}
      {changing || (!payload && !error) ? (
        <div role="status" className={styles.empty}>正在读取盘中信号…</div>
      ) : payload && (
        <>
          {!historical && past && <p className="font-mono-num tabular-nums px-2 py-1">最近交易日 · {payload.trade_date}</p>}
          {!payload.has_timeline_data || !payload.items.length ? (
            <div role="status" className={styles.empty}>
              <Clock size={23} className="text-optic" />
              <p className="font-mono-num tabular-nums max-w-md leading-relaxed">
                {payload.has_timeline_data ? "当前筛选条件下暂无符合的盘中信号" : beforeOpen
                  ? "当前尚未进入盘中 09:25 捕获窗口，开盘后将每分钟自动记录全天信号脉络。"
                  : payload.empty_reason || "当日暂无盘中捕获记录。"}
              </p>
              <button type="button" className="desk-button text-optic" onClick={payload.has_timeline_data ? reset : onTable}>
                {payload.has_timeline_data ? "重置筛选" : "切回明细表"}
              </button>
            </div>
          ) : (
            <Signals payload={payload} actions={actions} historical={historical}
              closed={past || now.minute >= 900} sortBy={filters.sortBy} />
          )}
        </>
      )}
    </section>
  );
}

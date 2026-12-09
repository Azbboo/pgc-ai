"use client";

import { useEffect, useMemo, useState } from "react";
import {
  ChevronDown,
  ChevronRight,
  Flame,
  PanelLeftClose,
  Search,
  Sparkles,
  Star,
  X,
} from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type {
  StrategyArenaSelectionId,
  StrategyArenaSummaryItem,
  StrategyCategoryMeta,
  StrategyId,
  StrategyResonanceSummary,
} from "@/types/terminal";
import { buildStrategySidebarModel, suitabilityPillClass } from "./strategyNavUtils";

const PIN_STORAGE_KEY = "pgc_screener_pinned_strategies";

interface StrategyNavSidebarProps {
  strategies: StrategyArenaSummaryItem[];
  categories?: StrategyCategoryMeta[];
  resonanceSummary?: StrategyResonanceSummary;
  selectedId: StrategyArenaSelectionId;
  mobileOpen: boolean;
  onCloseMobile: () => void;
  onCollapseDesktop: () => void;
  onSelect: (id: StrategyArenaSelectionId) => void;
}

export function StrategyNavSidebar({
  strategies,
  categories,
  resonanceSummary,
  selectedId,
  mobileOpen,
  onCloseMobile,
  onCollapseDesktop,
  onSelect,
}: StrategyNavSidebarProps) {
  const [query, setQuery] = useState("");
  const [onlyRecommended, setOnlyRecommended] = useState(false);
  const [pinnedIds, setPinnedIds] = useState<StrategyId[]>(() => {
    if (typeof window === "undefined") return [];
    try {
      const raw = window.localStorage.getItem(PIN_STORAGE_KEY);
      const parsed = raw ? (JSON.parse(raw) as unknown) : [];
      return Array.isArray(parsed) ? (parsed.filter((x) => typeof x === "string") as StrategyId[]) : [];
    } catch {
      return [];
    }
  });
  const [collapsedGroups, setCollapsedGroups] = useState<Record<string, boolean>>({
    observation: true,
  });

  useEffect(() => {
    if (typeof window === "undefined") return;
    try {
      window.localStorage.setItem(PIN_STORAGE_KEY, JSON.stringify(pinnedIds));
    } catch {
      // ignore storage errors
    }
  }, [pinnedIds]);

  const togglePin = (id: StrategyId) => {
    setPinnedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const toggleGroup = (key: string, defaultCollapsed: boolean) => {
    setCollapsedGroups((prev) => {
      const cur = prev[key] ?? defaultCollapsed;
      return { ...prev, [key]: !cur };
    });
  };

  const { pinnedItems, groups, totalMatched } = useMemo(
    () =>
      buildStrategySidebarModel({
        strategies,
        categories,
        pinnedIds,
        query,
        onlyRecommended,
      }),
    [strategies, categories, pinnedIds, query, onlyRecommended]
  );

  const recommendedCount = useMemo(
    () => strategies.filter((s) => s.suitability === "今日主推").length,
    [strategies]
  );

  const handleChoose = (id: StrategyArenaSelectionId) => {
    onSelect(id);
    onCloseMobile();
  };

  const renderStrategyRow = (st: StrategyArenaSummaryItem) => {
    const active = selectedId === st.strategy_id;
    const pinned = pinnedIds.includes(st.strategy_id);
    const hitCnt = st.today_hit_count ?? 0;
    return (
      <div
        key={st.strategy_id}
        className={`group relative flex items-start gap-1 rounded-md border px-2 py-1.5 transition-colors ${
          active
            ? "border-optic/60 bg-optic/10"
            : "border-transparent hover:border-hairline hover:bg-subtle/70"
        }`}
      >
        <button
          type="button"
          onClick={() => handleChoose(st.strategy_id)}
          className="min-w-0 flex-1 text-left"
        >
          <div className="flex items-center justify-between gap-1">
            <span className="truncate text-[11.5px] font-bold text-ink1">{st.short_name}</span>
            <div className="flex shrink-0 items-center gap-1">
              <span
                className={`font-mono-num rounded px-1 py-0.5 text-[9.5px] font-semibold ${
                  hitCnt > 0 ? "bg-panel text-ink1" : "bg-panel/50 text-ink2"
                }`}
                title="今日命中标的数量"
              >
                {hitCnt}只
              </span>
              <span
                className={`rounded border px-1 py-0.5 text-[9px] font-bold ${suitabilityPillClass(
                  st.suit_tone
                )}`}
              >
                {st.suitability}
              </span>
            </div>
          </div>
          <div className="font-mono-num mt-1 flex items-center justify-between text-[10px] text-ink2">
            <span>
              胜 <b className="text-ink1">{st.win_rate.toFixed(0)}%</b> · {st.version_tag}
            </span>
            <span className={st.avg_close_pct >= 0 ? "font-semibold text-up" : "font-semibold text-down"}>
              {fmtPct(st.avg_close_pct)}
            </span>
          </div>
        </button>
        <button
          type="button"
          onClick={() => togglePin(st.strategy_id)}
          title={pinned ? "取消常用置顶" : "星标置顶到常用"}
          aria-label={pinned ? `取消置顶${st.short_name}` : `置顶${st.short_name}`}
          className={`mt-0.5 shrink-0 rounded p-0.5 transition-opacity ${
            pinned
              ? "text-gold opacity-100"
              : "text-ink2 opacity-0 hover:text-gold group-hover:opacity-100"
          }`}
        >
          <Star className={`h-3 w-3 ${pinned ? "fill-gold" : ""}`} />
        </button>
      </div>
    );
  };

  const sidebarContent = (
    <div className="flex h-full flex-col bg-rail">
      <div className="flex items-center justify-between border-b border-hairline bg-panel px-3 py-2">
        <span className="text-[11.5px] font-bold text-ink1">
          选股战法目录 <span className="font-mono-num text-ink2">({strategies.length})</span>
        </span>
        <button
          type="button"
          onClick={mobileOpen ? onCloseMobile : onCollapseDesktop}
          title="收起策略导航栏"
          className="rounded p-1 text-ink2 hover:bg-subtle hover:text-ink1"
        >
          {mobileOpen ? <X className="h-3.5 w-3.5" /> : <PanelLeftClose className="h-3.5 w-3.5" />}
        </button>
      </div>

      <div className="space-y-2 border-b border-hairline p-2.5">
        <button
          type="button"
          onClick={() => handleChoose("resonance")}
          className={`w-full rounded-lg border px-2.5 py-2 text-left transition-colors ${
            selectedId === "resonance"
              ? "border-gold/70 bg-gold/12"
              : "border-hairline bg-panel hover:border-gold/45 hover:bg-subtle"
          }`}
        >
          <div className="flex items-center justify-between gap-1.5">
            <span className="flex items-center gap-1.5 text-[11.5px] font-bold text-ink1">
              <Sparkles className="h-3.5 w-3.5 text-gold" />
              多策略共振精选
            </span>
            <span className="font-mono-num rounded border border-gold/45 bg-gold/15 px-1.5 py-0.5 text-[10px] font-bold text-gold">
              {resonanceSummary?.count ?? 0}只
            </span>
          </div>
          <div className="mt-0.5 text-[10px] text-ink2">
            ≥2 套主战策略同时命中（已过滤观察与空仓策略）
          </div>
        </button>

        <div className="relative">
          <Search className="pointer-events-none absolute left-2 top-1/2 h-3 w-3 -translate-y-1/2 text-ink2" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="搜战法名称 / 关键词..."
            className="w-full rounded border border-hairline bg-panel py-1 pl-6 pr-6 text-[11px] text-ink1 placeholder:text-ink2/70 focus:border-optic focus:outline-none"
          />
          {query && (
            <button
              type="button"
              onClick={() => setQuery("")}
              aria-label="清空搜索"
              className="absolute right-1.5 top-1/2 -translate-y-1/2 text-ink2 hover:text-ink1"
            >
              <X className="h-3 w-3" />
            </button>
          )}
        </div>

        <button
          type="button"
          onClick={() => setOnlyRecommended((v) => !v)}
          className={`flex w-full items-center justify-between rounded border px-2 py-1 text-[10.5px] font-medium transition-colors ${
            onlyRecommended
              ? "border-up/50 bg-up/12 text-up"
              : "border-hairline bg-panel text-ink2 hover:text-ink1"
          }`}
        >
          <span className="flex items-center gap-1">
            <Flame className="h-3 w-3" />
            仅看今日主推
          </span>
          <span className="font-mono-num">{recommendedCount}</span>
        </button>
      </div>

      <div className="flex-1 space-y-2.5 overflow-y-auto p-2">
        {pinnedItems.length > 0 && (
          <div>
            <div className="mb-1 flex items-center justify-between px-1.5 text-[10px] font-semibold text-gold">
              <span className="flex items-center gap-1">
                <Star className="h-3 w-3 fill-gold" />
                我的常用
              </span>
              <span className="font-mono-num">{pinnedItems.length}</span>
            </div>
            <div className="space-y-1">{pinnedItems.map(renderStrategyRow)}</div>
          </div>
        )}

        {totalMatched === 0 ? (
          <div className="rounded border border-dashed border-hairline bg-panel/60 px-3 py-6 text-center text-[11px] text-ink2">
            没有找到匹配的策略，请清空搜索或取消「仅看今日主推」。
          </div>
        ) : (
          groups.map((grp) => {
            const isSearching = query.trim().length > 0 || onlyRecommended;
            const collapsed = isSearching ? false : (collapsedGroups[grp.key] ?? grp.defaultCollapsed);
            return (
              <div key={grp.key}>
                <button
                  type="button"
                  onClick={() => toggleGroup(grp.key, grp.defaultCollapsed)}
                  className="mb-1 flex w-full items-center justify-between rounded px-1.5 py-0.5 text-[10.5px] font-semibold text-ink2 hover:bg-subtle hover:text-ink1"
                >
                  <span className="flex items-center gap-1">
                    {collapsed ? (
                      <ChevronRight className="h-3 w-3" />
                    ) : (
                      <ChevronDown className="h-3 w-3" />
                    )}
                    {grp.label}
                  </span>
                  <span className="font-mono-num text-[10px]">{grp.items.length}</span>
                </button>
                {!collapsed && <div className="space-y-1">{grp.items.map(renderStrategyRow)}</div>}
              </div>
            );
          })
        )}
      </div>
    </div>
  );

  return (
    <>
      <aside className="hidden w-[252px] shrink-0 border-r border-hairline lg:block">
        {sidebarContent}
      </aside>
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div className="w-[272px] max-w-[82vw] border-r border-hairline bg-rail shadow-2xl">
            {sidebarContent}
          </div>
          <button
            type="button"
            aria-label="关闭策略目录"
            onClick={onCloseMobile}
            className="flex-1 bg-black/60"
          />
        </div>
      )}
    </>
  );
}

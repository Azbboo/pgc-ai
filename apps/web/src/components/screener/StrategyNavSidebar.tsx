"use client";

import * as Dialog from "@radix-ui/react-dialog";
import { useEffect, useMemo, useRef } from "react";
import { Aperture, ChevronRight, Flame, PanelLeftClose, Search, Sparkles, Star, X } from "lucide-react";
import { useScrollPlace } from "@/hooks/useScrollPlace";
import { useSheetField } from "@/hooks/useSheetField";
import { fmtPct } from "@/lib/formatters";
import type {
  StrategyArenaSelectionId,
  StrategyArenaSummaryItem,
  StrategyCategoryMeta,
  StrategyResonanceSummary,
} from "@/types/terminal";
import { buildStrategySidebarModel, suitabilityPillClass } from "./strategyNavUtils";
import { usePinnedStrategies } from "./usePinnedStrategies";

interface StrategyNavSidebarProps {
  strategies: StrategyArenaSummaryItem[];
  loading: boolean;
  categories?: StrategyCategoryMeta[];
  resonanceSummary?: StrategyResonanceSummary;
  selectedId: StrategyArenaSelectionId;
  mobileOpen: boolean;
  onCloseMobile: () => void;
  onCollapseDesktop: () => void;
  onSelect: (id: StrategyArenaSelectionId) => void;
}

export function StrategyNavSidebar(props: StrategyNavSidebarProps) {
  const { mobileOpen, onCloseMobile } = props;
  const origin = useRef<HTMLElement | null>(null);
  useEffect(() => {
    if (!mobileOpen) return;
    const screen = window.matchMedia("(min-width: 1024px)");
    const closeIfWide = () => {
      if (screen.matches) onCloseMobile();
    };
    closeIfWide();
    screen.addEventListener("change", closeIfWide);
    return () => screen.removeEventListener("change", closeIfWide);
  }, [mobileOpen, onCloseMobile]);

  return (
    <>
      <aside aria-label="策略目录" className="pgc-surface hidden w-[252px] shrink-0 lg:block">
        {!mobileOpen && <StrategyList {...props} />}
      </aside>
      <Dialog.Root
        open={mobileOpen}
        onOpenChange={(open) => {
          if (!open) onCloseMobile();
        }}
      >
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-[110] bg-black/50 backdrop-blur-[2px]" />
          <Dialog.Content
            data-workspace="screener"
            aria-describedby={undefined}
            onOpenAutoFocus={(e) => {
              e.preventDefault();
              origin.current = document.activeElement as HTMLElement;
              (e.target as HTMLElement).querySelector<HTMLElement>('[aria-label="关闭策略目录"]')?.focus();
            }}
            onCloseAutoFocus={(e) => {
              e.preventDefault();
              const fallback = document.getElementById("screener-nav-button");
              (origin.current?.isConnected && origin.current !== document.body
                ? origin.current
                : fallback
              )?.focus();
            }}
            className="fixed inset-y-0 left-0 z-[111] w-80 max-w-[90vw] overflow-hidden rounded-r-md border-r border-line-strong bg-rail py-[env(safe-area-inset-top)] pb-[env(safe-area-inset-bottom)] shadow-lg outline-none"
          >
            <Dialog.Title className="sr-only">策略目录</Dialog.Title>
            <StrategyList {...props} />
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </>
  );
}

function StrategyList({
  strategies,
  loading,
  categories,
  resonanceSummary,
  selectedId,
  mobileOpen,
  onCloseMobile,
  onCollapseDesktop,
  onSelect,
}: StrategyNavSidebarProps) {
  const [query, setQuery] = useSheetField("screener/search", "");
  const [onlyRecommended, setOnlyRecommended] = useSheetField("screener/recommended", false);
  const [collapsed, setCollapsed] = useSheetField<Record<string, boolean>>("screener/groups", {
    observation: true,
  });
  const { pinnedIds, togglePin } = usePinnedStrategies();
  const { element } = useScrollPlace("screener/nav/" + onlyRecommended + "/" + query.trim());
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
  const recommended = strategies.filter((s) => s.suitability === "今日主推").length;
  const filterActive = query.trim() !== "" || onlyRecommended;
  const choose = (id: StrategyArenaSelectionId) => {
    onSelect(id);
    if (mobileOpen) onCloseMobile();
  };
  const row = (st: StrategyArenaSummaryItem) => {
    const active = selectedId === st.strategy_id;
    const pinned = pinnedIds.includes(st.strategy_id);
    const track = st.tracking;
    return (
      <div
        key={st.strategy_id}
        data-active={active}
        className="group flex items-center gap-0.5 border-l-2 border-l-transparent pl-2 data-[active=true]:border-l-optic pr-0.5 transition-colors hover:bg-subtle data-[active=true]:bg-optic/10"
      >
        <button
          type="button"
          aria-pressed={active}
          onClick={() => choose(st.strategy_id)}
          title={
            st.name + " · " + st.version_tag + (track?.samples || st.verified_picks ? "" : " · 暂无跟踪样本")
          }
          className="min-h-10 min-w-0 flex-1 rounded py-1 text-left text-xs text-ink1 aria-pressed:text-optic"
        >
          <span className="flex items-center gap-1">
            <span className="truncate font-semibold">{st.short_name}</span>
            <span className="font-mono-num tabular-nums ml-auto shrink-0 text-[11px] text-ink2" title="当日命中数量">
              {st.today_hit_count == null ? "—" : st.today_hit_count + "只"}
            </span>
            {st.suitability !== "历史待验" && (
              <span
                className={
                  "shrink-0 rounded-md px-1.5 py-0.5 text-[10.5px] " + suitabilityPillClass(st.suit_tone)
                }
              >
                {st.suitability}
              </span>
            )}
          </span>
          {(!!track?.samples || st.verified_picks > 0) && (
            <span className="font-mono-num tabular-nums mt-1 flex flex-wrap justify-between gap-x-1 text-[11px] text-ink2">
              {track?.samples ? (
                <span>
                  跟踪 {track.samples} 笔{" "}
                  <span className={(track.mean_pct ?? 0) > 0 ? "text-up" : (track.mean_pct ?? 0) < 0 ? "text-down" : ""}>
                    {track.mean_pct == null ? "—" : fmtPct(track.mean_pct)}
                  </span>
                </span>
              ) : (
                <span>回测 {st.verified_picks} 笔</span>
              )}
              {st.verified_picks > 0 && Number.isFinite(st.win_rate) && (
                <span title={`回测样本 ${st.verified_picks} 笔`}>回测胜率 {fmtPct(st.win_rate, 1, false)}</span>
              )}
            </span>
          )}
        </button>
        <button
          type="button"
          onClick={() => togglePin(st.strategy_id)}
          aria-pressed={pinned}
          title={pinned ? "取消常用置顶" : "星标置顶到常用"}
          aria-label={(pinned ? "取消置顶" : "置顶") + st.short_name}
          className="grid size-8 shrink-0 place-items-center rounded-[5px] text-ink2 hover:bg-panel hover:text-gold focus-visible:text-gold aria-pressed:text-gold lg:size-7"
        >
          <Star size={15} className={pinned ? "fill-current" : ""} />
        </button>
      </div>
    );
  };

  return (
    <div className="flex h-full flex-col bg-rail text-xs text-ink2">
      <div className="space-y-2 p-2.5 pb-1">
        <div className="flex items-center gap-1">
          <label className="relative min-w-0 flex-1">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2" size={14} />
            <input
              type="text"
              aria-label="搜索策略"
              value={query}
              maxLength={50}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="搜策略或关键词"
              className="h-8 w-full rounded-[5px] border border-hairline bg-rail pl-8 pr-7 text-xs text-ink1 placeholder:text-ink2 focus-visible:outline-optic max-sm:text-base"
            />
            {query && (
              <button
                type="button"
                onClick={() => setQuery("")}
                aria-label="清空搜索"
                className="absolute right-0 top-1/2 grid size-8 -translate-y-1/2 place-items-center rounded-[5px] hover:text-ink1"
              >
                <X size={14} />
              </button>
            )}
          </label>
          <button
            type="button"
            onClick={mobileOpen ? onCloseMobile : onCollapseDesktop}
            aria-label={mobileOpen ? "关闭策略目录" : "收起策略导航栏"}
            title="收起策略导航栏"
            className="grid size-8 place-items-center rounded-[5px] hover:bg-subtle hover:text-ink1"
          >
            {mobileOpen ? <X size={17} /> : <PanelLeftClose size={16} />}
          </button>
        </div>
        <div>
          <button
            type="button"
            onClick={() => choose("opportunities")}
            aria-pressed={selectedId === "opportunities"}
            className="flex min-h-9 w-full items-center gap-2 rounded-[4px] px-2.5 font-semibold text-ink1 hover:bg-subtle aria-pressed:bg-optic/15 aria-pressed:text-optic"
          >
            <Aperture size={16} />
            全部机会
            <span className="ml-auto text-[11px] font-normal text-ink2">跨策略合并</span>
          </button>
          <button
            type="button"
            onClick={() => choose("resonance")}
            aria-pressed={selectedId === "resonance"}
            title="至少两套主战策略同时命中，已过滤观察与空仓策略"
            className="flex min-h-9 w-full items-center gap-2 rounded-[4px] px-2.5 font-semibold text-ink1 hover:bg-subtle aria-pressed:bg-gold/10 aria-pressed:text-gold"
          >
            <Sparkles size={16} className="text-gold" />
            多策略共振
            <span className="font-mono-num tabular-nums ml-auto font-medium text-gold">
              {resonanceSummary ? resonanceSummary.count + "只" : "—"}
            </span>
          </button>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-x-1 pl-2 text-[11px]">
          <span>
            策略目录 <span className="font-mono-num tabular-nums">{loading ? "…" : totalMatched}</span>
          </span>
          <button
            type="button"
            aria-pressed={onlyRecommended}
            onClick={() => setOnlyRecommended((v) => !v)}
            className="flex min-h-8 items-center gap-1 rounded px-2 hover:bg-subtle hover:text-ink1 aria-pressed:bg-up/10 aria-pressed:text-up"
          >
            <Flame size={13} />
            仅看今日主推 <span className="font-mono-num tabular-nums">{loading ? "…" : recommended}</span>
          </button>
        </div>
      </div>
      <div ref={element} className="min-h-0 flex-1 space-y-2.5 overflow-y-auto overscroll-contain p-2 pt-0">
        {pinnedItems.length > 0 && (
          <div>
            <div className="flex h-8 items-center gap-1 px-2 text-[11px] font-semibold text-gold">
              <Star size={12} className="fill-current" />
              我的常用
            </div>
            {pinnedItems.map(row)}
          </div>
        )}
        {loading ? (
          <div role="status" className="space-y-2 p-2 motion-safe:animate-pulse">
            <span className="sr-only">正在读取策略目录</span>
            {[0, 1, 2, 3, 4].map((n) => (
              <div key={n} className="h-9 rounded-[5px] bg-subtle" />
            ))}
          </div>
        ) : totalMatched === 0 ? (
          <div className="space-y-3 rounded-[var(--desk-round)] bg-panel/60 px-3 py-6 text-center">
            <p>
              {!strategies.length
                ? "暂时读不到策略目录"
                : onlyRecommended && !recommended
                  ? "当日暂无主推策略"
                  : "没有匹配的策略"}
            </p>
            {filterActive && (
              <button
                className="desk-button"
                onClick={() => {
                  setQuery("");
                  setOnlyRecommended(false);
                }}
              >
                清空筛选
              </button>
            )}
          </div>
        ) : (
          groups.map((g) => {
            const folded = !filterActive && (collapsed[g.key] ?? g.defaultCollapsed);
            return (
              <div key={g.key}>
                <button
                  type="button"
                  onClick={() => setCollapsed((prev) => ({ ...prev, [g.key]: !folded }))}
                  disabled={filterActive}
                  aria-expanded={!folded}
                  className="flex min-h-8 w-full items-center gap-1 rounded px-1.5 text-[11px] font-medium enabled:hover:bg-subtle enabled:hover:text-ink1"
                >
                  {!filterActive && <ChevronRight className={folded ? "" : "rotate-90"} size={13} />}
                  {g.label}
                  <span className="font-mono-num tabular-nums ml-auto">{g.items.length}</span>
                </button>
                {!folded && g.items.map(row)}
              </div>
            );
          })
        )}
      </div>
      {!!strategies.length && !strategies.some((s) => s.tracking?.samples || s.verified_picks) && (
        <p className="px-4 pb-3 pt-1 text-[11px]">暂无跟踪样本，仅展示当日筛选。</p>
      )}
    </div>
  );
}

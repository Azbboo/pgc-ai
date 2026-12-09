"use client";

import { useMemo, useState } from "react";
import {
  ChevronRight,
  Clock,
  Flame,
  MessageSquare,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Trophy,
} from "lucide-react";
import { fmtPct, fmtPrice, safeNum } from "@/lib/formatters";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import type {
  AgentCatalystItem,
  AgentDailyBriefItem,
  AgentPickItem,
  MarketGateSnapshot,
  StockAgentVerdictPayload,
} from "@/types/tradingAgent";
import { WarRoomConclusionPane } from "./WarRoomConclusionPane";
import { formatBriefSlotLabel, gradeCls, gradeTitle, shortCode } from "./warRoomFormat";

interface WarRoomOverviewTabProps {
  gate: MarketGateSnapshot | null | undefined;
  briefs: AgentDailyBriefItem[];
  catalysts: AgentCatalystItem[];
  picks: AgentPickItem[];
  loading: boolean;
  selectedPick: AgentPickItem | null;
  selectedCatalyst: AgentCatalystItem | null;
  stockVerdict: StockAgentVerdictPayload | null;
  focusedSymbol: string;
  focusedName: string;
  actingKey: string;
  onSelectPick: (pick: AgentPickItem) => void;
  onPickAction: (
    pick: AgentPickItem,
    action: "ADD_RESEARCH_POOL" | "ADD_WATCHLIST" | "DISMISS"
  ) => void;
  onDirectAddPool: (symbol: string) => void;
  onDirectAddWatchlist: (symbol: string) => void;
  onInspectStock: (symbol: string, queueCtx?: QuickViewQueueContext) => void;
  onJumpWatchChart: (symbol: string) => void;
  onAskFocusedStock: (symbol: string, name: string) => void;
  onAskPrompt: (prompt: string) => void;
  onOpenBriefsDrawer: () => void;
  onSwitchTab: (tab: "kol" | "feed") => void;
}

export function WarRoomOverviewTab({
  gate,
  briefs,
  catalysts,
  picks,
  loading,
  selectedPick,
  selectedCatalyst,
  stockVerdict,
  focusedSymbol,
  focusedName,
  actingKey,
  onSelectPick,
  onPickAction,
  onDirectAddPool,
  onDirectAddWatchlist,
  onInspectStock,
  onJumpWatchChart,
  onAskFocusedStock,
  onAskPrompt,
  onOpenBriefsDrawer,
  onSwitchTab,
}: WarRoomOverviewTabProps) {
  const [selectedCatalystId, setSelectedCatalystId] = useState<string>("ALL");

  const activeCatalyst = useMemo(
    () => catalysts.find((c) => c.catalyst_id === selectedCatalystId) ?? null,
    [catalysts, selectedCatalystId]
  );

  const visiblePicks = useMemo(() => {
    if (selectedCatalystId === "ALL" || !activeCatalyst) return picks;
    return picks.filter((p) => p.catalyst_id === selectedCatalystId);
  }, [picks, selectedCatalystId, activeCatalyst]);

  const countByCatalyst = useMemo(() => {
    const map = new Map<string, number>();
    for (const p of picks) {
      map.set(p.catalyst_id, (map.get(p.catalyst_id) ?? 0) + 1);
    }
    return map;
  }, [picks]);

  const picksQueue = useMemo<QuickViewQueueContext>(
    () => ({
      title: "今日精选标的",
      items: visiblePicks.map((p) => ({
        symbol: p.symbol,
        name: p.name,
        tag: gradeTitle(p.grade),
      })),
    }),
    [visiblePicks]
  );

  const latestBrief = briefs[0] ?? null;
  const isRiskTight = gate ? !gate.allow_new_buy || gate.position_cap_pct <= 30 : false;

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
      {/* Top Compact Regime & Brief Banner */}
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-hairline bg-panel/75 px-4 py-2 text-xs">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          {gate ? (
            <>
              <span
                className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-[11px] font-semibold ${
                  isRiskTight
                    ? "border-purpleWarn/50 bg-purpleWarn/15 text-purpleWarn"
                    : "border-up/40 bg-up/15 text-up"
                }`}
              >
                {isRiskTight ? (
                  <ShieldAlert className="h-3.5 w-3.5" />
                ) : (
                  <ShieldCheck className="h-3.5 w-3.5" />
                )}
                {gate.emotion_stage} · {gate.index_regime}
              </span>
              <span className="font-mono-num rounded-md border border-hairline bg-subtle px-2 py-0.5 text-[11px] text-ink1">
                建议总仓 <strong>≤{gate.position_cap_pct}%</strong> · 单票 ≤{gate.single_pos_cap_pct}%
              </span>
              <span
                className="hidden max-w-[460px] truncate text-[11.5px] text-ink2 xl:inline"
                title={gate.arbitration_decision}
              >
                {gate.arbitration_decision}
              </span>
            </>
          ) : (
            <span className="text-[11.5px] text-ink2">正在读取今日情绪周期与仓位水位...</span>
          )}
        </div>

        <button
          type="button"
          onClick={onOpenBriefsDrawer}
          className="inline-flex max-w-full items-center gap-2 rounded-lg border border-hairline bg-subtle/80 px-2.5 py-1 text-[11px] text-ink1 transition-colors hover:border-optic"
        >
          <Clock className="h-3.5 w-3.5 shrink-0 text-optic" />
          {latestBrief ? (
            <>
              <span className="shrink-0 font-semibold text-optic">
                {formatBriefSlotLabel(latestBrief.slot_kind)}
              </span>
              <span
                className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-medium ${
                  latestBrief.engine_mode?.includes("大模型")
                    ? "bg-optic/15 text-optic"
                    : "bg-panel text-ink2"
                }`}
              >
                {latestBrief.engine_mode?.includes("大模型") ? "大模型研判" : "量化规则视图"}
              </span>
              <span className="max-w-[240px] truncate text-ink2">{latestBrief.title}</span>
              <span className="font-mono-num shrink-0 rounded bg-panel px-1.5 py-0.5 text-[10px] text-ink2">
                {briefs.length} 份
              </span>
            </>
          ) : (
            <span>查看每日简报</span>
          )}
          <ChevronRight className="h-3 w-3 shrink-0 text-ink2" />
        </button>
      </div>

      {/* Main Master-Detail Split: Left (5 cols) Catalysts + Picks | Right (7 cols) Decision Card */}
      <div className="grid min-h-0 flex-1 grid-cols-1 overflow-hidden lg:grid-cols-12">
        <section className="flex min-h-0 flex-col border-r border-hairline bg-rail lg:col-span-5">
          {/* Mainline Catalyst Filter Strip */}
          {catalysts.length > 0 && (
            <div className="shrink-0 space-y-2 border-b border-hairline bg-panel/60 px-3.5 py-2.5">
              <div className="flex items-center justify-between text-[11px] text-ink2">
                <span className="font-semibold text-ink1">今日主线筛选</span>
                <span>按催化主线聚焦候选股</span>
              </div>
              <div className="flex flex-wrap gap-1.5">
                <button
                  type="button"
                  onClick={() => setSelectedCatalystId("ALL")}
                  className={`rounded-md border px-2 py-1 text-[11px] font-semibold transition-colors ${
                    selectedCatalystId === "ALL"
                      ? "border-optic/60 bg-optic/15 text-optic"
                      : "border-hairline bg-subtle text-ink2 hover:text-ink1"
                  }`}
                >
                  全部精选 ({picks.length})
                </button>
                {catalysts.map((cat) => {
                  const cnt = countByCatalyst.get(cat.catalyst_id) ?? 0;
                  const active = selectedCatalystId === cat.catalyst_id;
                  return (
                    <button
                      key={cat.catalyst_id}
                      type="button"
                      onClick={() =>
                        setSelectedCatalystId((cur) =>
                          cur === cat.catalyst_id ? "ALL" : cat.catalyst_id
                        )
                      }
                      className={`max-w-[200px] truncate rounded-md border px-2 py-1 text-[11px] font-medium transition-colors ${
                        active
                          ? "border-gold/60 bg-gold/15 font-semibold text-gold"
                          : "border-hairline bg-subtle text-ink2 hover:text-ink1"
                      }`}
                      title={cat.title}
                    >
                      {cat.themes[0] || cat.title}
                      {cnt > 0 ? ` (${cnt})` : ""}
                    </button>
                  );
                })}
              </div>

              {activeCatalyst && (
                <div className="flex items-center justify-between gap-2 rounded-lg bg-subtle/80 px-2.5 py-1.5 text-[11px]">
                  <span className="min-w-0 truncate text-ink2" title={activeCatalyst.summary}>
                    <strong className="text-ink1">{activeCatalyst.title}</strong>
                    {activeCatalyst.summary ? ` · ${activeCatalyst.summary}` : ""}
                  </span>
                  <button
                    type="button"
                    onClick={() =>
                      onAskPrompt(
                        `围绕主线「${activeCatalyst.title}」，帮我筛出 3 只核心受益标的并给低吸与止损位`
                      )
                    }
                    className="inline-flex shrink-0 items-center gap-1 rounded border border-optic/45 bg-optic/10 px-2 py-0.5 text-[10.5px] font-semibold text-optic hover:bg-optic hover:text-slate-950"
                  >
                    <MessageSquare className="h-3 w-3" />
                    问参谋
                  </button>
                </div>
              )}
            </div>
          )}

          {/* Clean Picks List */}
          <div className="min-h-0 flex-1 space-y-2 overflow-y-auto p-3">
            {visiblePicks.length === 0 ? (
              <div className="space-y-3 rounded-2xl border border-hairline bg-panel p-5 text-center">
                <div className="text-xs font-bold text-ink1">
                  {loading
                    ? "正在聚合今日精选标的..."
                    : selectedCatalystId !== "ALL"
                    ? "该主线暂未匹配精选标的"
                    : "今日暂未生成自动精选标的"}
                </div>
                <p className="text-[11.5px] leading-relaxed text-ink2">
                  {selectedCatalystId !== "ALL"
                    ? "你可以切回全部精选，或直接让参谋围绕该主线现场筛选受益标的。"
                    : "可以先浏览「催化快讯」与「选手热议」，或直接让参谋结合当前盘面现筛核心标的。"}
                </p>
                <div className="flex flex-wrap items-center justify-center gap-2">
                  {selectedCatalystId !== "ALL" ? (
                    <button
                      type="button"
                      onClick={() => setSelectedCatalystId("ALL")}
                      className="rounded-lg border border-hairline bg-subtle px-3 py-1.5 text-xs font-semibold text-ink1 hover:border-optic"
                    >
                      查看全部精选
                    </button>
                  ) : (
                    <>
                      <button
                        type="button"
                        onClick={() => onSwitchTab("feed")}
                        className="inline-flex items-center gap-1 rounded-lg border border-hairline bg-subtle px-3 py-1.5 text-xs font-semibold text-ink1 hover:border-optic"
                      >
                        <Flame className="h-3.5 w-3.5 text-up" />
                        看催化快讯
                      </button>
                      <button
                        type="button"
                        onClick={() => onSwitchTab("kol")}
                        className="inline-flex items-center gap-1 rounded-lg border border-hairline bg-subtle px-3 py-1.5 text-xs font-semibold text-ink1 hover:border-gold"
                      >
                        <Trophy className="h-3.5 w-3.5 text-gold" />
                        看选手热议
                      </button>
                    </>
                  )}
                  <button
                    type="button"
                    onClick={() =>
                      onAskPrompt("结合今天盘面情绪与最新催化，帮我筛出 3 只低吸性价比最高的核心股")
                    }
                    className="inline-flex items-center gap-1 rounded-lg bg-optic px-3 py-1.5 text-xs font-bold text-slate-950 hover:opacity-90"
                  >
                    <Sparkles className="h-3.5 w-3.5" />
                    让参谋现场筛股
                  </button>
                </div>
              </div>
            ) : (
              visiblePicks.map((p) => {
                const isSelected =
                  (selectedPick?.symbol || focusedSymbol).toUpperCase() === p.symbol.toUpperCase();
                const px = safeNum(p.quant_facts.price, 0);
                const pct = safeNum(p.quant_facts.pct_chg, 0);
                const rr = safeNum(p.rr_ratio, 0);
                return (
                  <div
                    key={p.pick_id}
                    role="button"
                    tabIndex={0}
                    onClick={() => onSelectPick(p)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        onSelectPick(p);
                      }
                    }}
                    className={`w-full cursor-pointer rounded-xl border p-3 text-left transition-colors ${
                      isSelected
                        ? "border-optic bg-panel shadow-sm ring-1 ring-optic/25"
                        : "border-hairline bg-panel/75 hover:border-optic/50 hover:bg-panel"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-2">
                        <span
                          className={`shrink-0 rounded border px-1.5 py-0.5 text-[10px] font-bold ${gradeCls(
                            p.grade
                          )}`}
                        >
                          {gradeTitle(p.grade)}
                        </span>
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            onSelectPick(p);
                            onInspectStock(p.symbol, picksQueue);
                          }}
                          title="点击原地查看个股K线与情报详情"
                          className="truncate text-[13px] font-bold text-ink1 hover:text-optic hover:underline"
                        >
                          {p.name}
                        </button>
                        <span className="font-mono-num shrink-0 text-[11px] text-ink2">
                          {shortCode(p.symbol)}
                        </span>
                      </div>
                      <div className="font-mono-num shrink-0 text-right text-xs">
                        {px > 0 && <span className="mr-1.5 font-semibold text-ink1">{fmtPrice(px)}</span>}
                        <span className={pct >= 0 ? "font-bold text-up" : "font-bold text-down"}>
                          {fmtPct(pct)}
                        </span>
                      </div>
                    </div>

                    <p className="mt-1.5 line-clamp-2 text-[11.5px] leading-relaxed text-ink2">
                      {p.conviction_summary}
                    </p>

                    <div className="font-mono-num mt-2 flex items-center justify-between gap-2 border-t border-hairline/60 pt-2 text-[10.5px] text-ink2">
                      <div className="flex items-center gap-3">
                        <span>
                          低吸 <strong className="text-gold">{fmtPrice(p.strike_low)}</strong>
                        </span>
                        <span>
                          止损 <strong className="text-down">{fmtPrice(p.stop_price)}</strong>
                        </span>
                      </div>
                      {rr > 0 && (
                        <span className="rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink1">
                          盈亏比 1:{rr.toFixed(1)}
                        </span>
                      )}
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </section>

        <WarRoomConclusionPane
          selectedPick={selectedPick}
          selectedCatalyst={selectedCatalyst}
          stockVerdict={stockVerdict}
          focusedSymbol={focusedSymbol}
          focusedName={focusedName}
          actingKey={actingKey}
          picksQueue={picksQueue}
          onPickAction={onPickAction}
          onDirectAddPool={onDirectAddPool}
          onDirectAddWatchlist={onDirectAddWatchlist}
          onInspectStock={onInspectStock}
          onJumpWatchChart={onJumpWatchChart}
          onAskFocusedStock={onAskFocusedStock}
        />
      </div>
    </div>
  );
}

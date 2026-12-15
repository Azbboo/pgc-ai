"use client";

import { useEffect, useMemo, useState } from "react";
import { ChevronRight, ArrowLeft, Clock, MessageSquare } from "lucide-react";
import { MarketCycleReading } from "@/components/shared/MarketCycleReading";
import { BriefingEvidence } from "./BriefingEvidence";
import { ResearchStart } from "./ResearchStart";
import { SetupPills } from "./SetupControls";
import { filterSetups, type SetupFilter } from "./pickSetup";
import { WarRoomPickList } from "./WarRoomPickList";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import type {
  AgentCatalystItem,
  AgentDailyBriefItem,
  AgentPickItem,
  MarketGateSnapshot,
  StockAgentVerdictPayload,
} from "@/types/tradingAgent";
import { WarRoomConclusionPane } from "./WarRoomConclusionPane";
import { formatBriefSlotLabel, formatIntelText, gradeTitle, indexLabel } from "./warRoomFormat";

function capLabel(value: number) {
  return Number.isFinite(value) ? value + "%" : "—";
}

type CatalystGroup = {
  tag: string;
  ids: Set<string>;
  count: number;
  lead: AgentCatalystItem;
};

export function groupCatalysts(catalysts: AgentCatalystItem[], picks: AgentPickItem[], selectedId: string) {
  const countByCatalyst = new Map<string, number>();
  for (const { catalyst_id: id } of picks) countByCatalyst.set(id, (countByCatalyst.get(id) ?? 0) + 1);

  const groups = new Map<string, CatalystGroup>();
  for (const cat of catalysts) {
    const tag = cat.themes[0]?.trim() || cat.title.trim();
    const id = cat.catalyst_id;
    const group = groups.get(tag) ?? { tag, ids: new Set<string>(), count: 0, lead: cat };
    if (!tag || group.ids.has(id)) continue;
    const count = countByCatalyst.get(id) ?? 0;
    if ((!group.count && count) || id === selectedId) group.lead = cat;
    group.ids.add(id);
    group.count += count;
    groups.set(tag, group);
  }
  return [...groups.values()].filter((group) => group.count > 0 || group.ids.has(selectedId));
}

function inGroup(picks: AgentPickItem[], group?: CatalystGroup) {
  return group ? picks.filter((p) => group.ids.has(p.catalyst_id)) : picks;
}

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
  onPickAction: (pick: AgentPickItem, action: "ADD_RESEARCH_POOL" | "ADD_WATCHLIST" | "DISMISS") => void;
  onDirectAddPool: (symbol: string) => void;
  onDirectAddWatchlist: (symbol: string) => void;
  onInspectStock: (symbol: string, queueCtx?: QuickViewQueueContext) => void;
  onJumpWatchChart: (symbol: string) => void;
  onAskFocusedStock: (symbol: string, name: string) => void;
  onAskPrompt: (prompt: string, symbol?: string) => void;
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
  const [showDetail, setShowDetail] = useState(Boolean(focusedSymbol));
  useEffect(() => {
    setShowDetail(Boolean(focusedSymbol));
  }, [focusedSymbol]);
  const [selectedCatalystId, setSelectedCatalystId] = useState<string>("ALL");

  const groups = useMemo(
    () => groupCatalysts(catalysts, picks, selectedCatalystId),
    [catalysts, picks, selectedCatalystId]
  );
  const activeGroup = groups.find((group) => group.ids.has(selectedCatalystId));
  const activeCatalyst = activeGroup?.lead;
  const [setup, setSetup] = useState<SetupFilter>("ALL");
  const catalystPicks = useMemo(() => inGroup(picks, activeGroup), [picks, activeGroup]);
  const visiblePicks = useMemo(() => filterSetups(catalystPicks, setup), [catalystPicks, setup]);

  function changeFilters(group: CatalystGroup | undefined, next: SetupFilter) {
    setSelectedCatalystId(group?.lead.catalyst_id ?? "ALL");
    setSetup(next);
    const matches = filterSetups(inGroup(picks, group), next);
    if (!matches.length || matches.some((p) => p.pick_id === selectedPick?.pick_id)) return;
    if (window.matchMedia("(min-width: 1024px)").matches) onSelectPick(matches[0]);
  }

  const picksQueue = useMemo<QuickViewQueueContext>(
    () => ({
      title: "精选标的",
      items: visiblePicks.map((p) => ({
        symbol: p.symbol,
        name: p.name,
        tag: gradeTitle(p.grade),
      })),
    }),
    [visiblePicks]
  );

  const filtering = !!activeCatalyst || setup !== "ALL";
  const showing = filtering
    ? visiblePicks.find((p) => p.pick_id === selectedPick?.pick_id) ?? visiblePicks[0] ?? null
    : selectedPick;
  const exact = !filtering || (showing && showing.pick_id === stockVerdict?.pick?.pick_id) ? stockVerdict : null;
  const empty = !picks.length && !selectedPick && !stockVerdict?.pick;
  const latestBrief = briefs[0] ?? null;
  const issue = visiblePicks[0]?.trade_date || activeCatalyst?.trade_date;
  const regime = gate?.market_known === false ? null : gate?.index_regime?.trim().toUpperCase();
  const direction = regime === "BULL" ? "border-l-up" : regime === "BEAR" ? "border-l-down" : "border-l-gold";
  return (
    <div data-pick-overview="" className="flex min-h-0 flex-1 flex-col lg:overflow-hidden">
      <div
        className={`flex shrink-0 items-center justify-between gap-1 rounded-b-[var(--desk-round)] border border-l-[3px] border-t-0 border-hairline bg-rail/70 px-3 py-1.5 text-xs ${direction}`}
      >
        <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
          {gate ? (
            <>
              {gate.trade_date && (
                <time className="font-mono-num shrink-0 text-ink2">{gate.trade_date.slice(5)}</time>
              )}
              <MarketCycleReading
                day={gate.trade_date || ""}
                stage={gate.market_stage || gate.emotion_stage}
                score={gate.market_temp}
                cap={gate.market_cap_pct}
                applied={
                  gate.market_known === false
                    ? undefined
                    : {
                        label: gate.emotion_stage,
                        regime: indexLabel(gate.index_regime),
                        total: gate.position_cap_pct,
                        single: gate.single_pos_cap_pct,
                        allow: gate.allow_new_buy,
                      }
                }
              />
              {gate.market_known === false ? (
                <span className="text-gold">暂不判断仓位</span>
              ) : (
                <span className="font-mono-num shrink-0 rounded-[5px] border border-hairline bg-panel px-2 py-1 text-[11px] text-ink2">
                  <span className="max-sm:hidden">研究</span>上限{" "}
                  <strong className="text-ink1">{capLabel(gate.position_cap_pct)}</strong> · 单只{" "}
                  {capLabel(gate.single_pos_cap_pct)}
                </span>
              )}
              {!gate.allow_new_buy && gate.market_known !== false && (
                <span className="shrink-0 text-gold">暂停新增</span>
              )}
              <span
                className="hidden max-w-[360px] truncate text-[11.5px] text-ink2 xl:inline"
                title={formatIntelText(gate.arbitration_decision)}
              >
                {indexLabel(gate.index_regime)}
              </span>
            </>
          ) : (
            <span className="text-[11.5px] text-ink2">
              {loading ? "正在读取市场情绪…" : "暂无当日情绪数据"}
            </span>
          )}
        </div>

        <button
          type="button"
          onClick={onOpenBriefsDrawer}
          aria-label="查看每日简报"
          title="查看每日简报"
          className="inline-flex min-h-7 max-w-[48%] shrink-0 items-center gap-2 rounded-[5px] border border-hairline bg-panel px-2.5 py-1 text-[11px] text-ink1 transition-colors hover:border-optic"
        >
          <Clock className="h-3.5 w-3.5 shrink-0 text-optic" />
          <span className="contents max-md:!hidden">
            {latestBrief ? (
              <>
                <time className="font-mono-num shrink-0">{latestBrief.trade_date.slice(5)}</time>
                <span className="font-mono-num shrink-0 font-semibold text-optic">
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
                <span className="min-w-0 max-w-[192px] truncate text-ink2 max-sm:hidden">
                  {formatIntelText(latestBrief.title)}
                </span>
                <span className="font-mono-num shrink-0 rounded bg-panel px-1.5 py-0.5 text-[10px] text-ink2">
                  {briefs.length} 份
                </span>
              </>
            ) : (
              <span>查看每日简报</span>
            )}
            <ChevronRight className="h-3 w-3 shrink-0 text-ink2" />
          </span>
        </button>
      </div>

      {/* Main Master-Detail Split: Left (5 cols) Catalysts + Picks | Right (7 cols) Decision Card */}
      <div className="pgc-section-row grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-12 lg:grid-rows-1 lg:overflow-hidden">
        <section
          className={`pgc-surface min-h-0 flex-col lg:col-span-5 lg:flex ${showDetail && !empty ? "hidden" : "flex"}`}
        >
          {/* Mainline Catalyst Filter Strip */}
          {groups.length > 0 && (
            <div className="shrink-0 space-y-2 border-b border-hairline bg-panel/60 px-3 py-2">
              <div className="flex items-center justify-between text-xs text-ink2">
                <span className="font-semibold text-ink1">主线筛选</span>
                <span className="font-mono-num">
                  {activeCatalyst?.trade_date || issue || gate?.trade_date}
                </span>
              </div>
              <div aria-label="主线筛选" role="group" className="flex gap-1.5 overflow-x-auto whitespace-nowrap [scrollbar-width:thin] [&>button]:shrink-0">
                <button
                  type="button"
                  aria-pressed={!activeCatalyst}
                  onClick={() => changeFilters(undefined, setup)}
                  className={`rounded-[5px] border px-2.5 py-1 text-xs font-semibold transition-colors ${
                    !activeCatalyst
                      ? "border-optic/60 bg-optic/15 text-optic"
                      : "border-hairline bg-subtle text-ink2 hover:text-ink1"
                  }`}
                >
                  全部精选 <span className="font-mono-num">({picks.length})</span>
                </button>
                {groups.map((group) => {
                  const { tag, count, lead } = group;
                  const active = activeGroup === group;
                  return (
                    <button
                      key={tag}
                      type="button"
                      aria-pressed={active}
                      onClick={() => changeFilters(active ? undefined : group, setup)}
                      className={`max-w-[200px] truncate rounded-[5px] border px-2.5 py-1 text-xs font-medium transition-colors ${
                        active
                          ? "border-gold/60 bg-gold/15 font-semibold text-gold"
                          : "border-hairline bg-subtle text-ink2 hover:text-ink1"
                      }`}
                      title={lead.title}
                    >
                      {tag} <span className="font-mono-num">({count})</span>
                    </button>
                  );
                })}
              </div>

              {activeCatalyst && (
                <div className="flex items-center justify-between gap-2 rounded-[5px] bg-subtle/80 px-2.5 py-1.5 text-[11px]">
                  <span className="min-w-0 truncate text-ink2" title={activeCatalyst.summary}>
                    <strong className="text-ink1">{activeCatalyst.title}</strong>
                    {activeCatalyst.summary ? ` · ${activeCatalyst.summary}` : ""}
                  </span>
                  <button
                    type="button"
                    onClick={() =>
                      onAskPrompt(
                        `核对 ${activeCatalyst.trade_date} 主线「${activeCatalyst.title}」的关联股票和反证，资料不足请标明。`
                      )
                    }
                    className="inline-flex shrink-0 items-center gap-1 rounded-[5px] border border-optic/45 bg-optic/10 px-2 py-0.5 text-[10.5px] font-semibold text-optic hover:bg-optic hover:text-[var(--control-ink)]"
                  >
                    <MessageSquare className="h-3 w-3" />
                    问参谋
                  </button>
                </div>
              )}
            </div>
          )}

          {picks.length > 0 && (
            <div className="shrink-0 border-b border-hairline px-3 py-2">
              <SetupPills picks={catalystPicks} value={setup}
                onChange={(key) => changeFilters(activeGroup, key)} />
            </div>
          )}
          {issue && issue !== gate?.trade_date && (
            <p className="px-4 pt-2 text-xs text-gold">
              以下为 <time className="font-mono-num">{issue}</time> 的研究记录，与市场参考日期不同。
            </p>
          )}
          <div className="min-h-0 flex-1 lg:overflow-y-auto">
            {visiblePicks.length === 0 ? (
              loading ? (
                <div role="status" className="p-4 text-xs text-ink2">
                  正在核对精选依据…
                </div>
              ) : filtering ? (
                <div className="space-y-2 px-4 py-6 text-center text-xs text-ink2">
                  <p>当前筛选下暂无精选标的。</p>
                  <button className="desk-button" onClick={() => changeFilters(undefined, "ALL")}>
                    查看全部精选
                  </button>
                </div>
              ) : (
                <BriefingEvidence
                  day={gate?.trade_date}
                  onAsk={onAskPrompt}
                  onInspect={onInspectStock}
                  onSwitch={onSwitchTab}
                />
              )
            ) : (
              <>
                <WarRoomPickList
                  picks={visiblePicks}
                  selected={showing?.symbol || focusedSymbol}
                  onSelect={(pick) => {
                    onSelectPick(pick);
                    setShowDetail(true);
                  }}
                  onInspect={(pick) => {
                    onSelectPick(pick);
                    onInspectStock(pick.symbol, picksQueue);
                  }}
                />
                {visiblePicks.length <= 5 && !filtering && (
                  <BriefingEvidence
                    context
                    day={issue}
                    onAsk={onAskPrompt}
                    onInspect={onInspectStock}
                    onSwitch={onSwitchTab}
                  />
                )}
              </>
            )}
          </div>
        </section>

        {empty ? (
          <ResearchStart
            selected={focusedSymbol}
            onAsk={onAskPrompt}
            onWatch={onJumpWatchChart}
            onAdd={onDirectAddWatchlist}
            onPlan={onDirectAddPool}
          />
        ) : (
          <div className={`lg:contents ${showDetail ? "block" : "hidden"}`}>
            <button
              type="button"
              onClick={() => setShowDetail(false)}
              className="flex items-center gap-1 px-4 py-3 text-xs font-medium text-optic lg:hidden"
            >
              <ArrowLeft size={14} />
              返回精选列表
            </button>
            <WarRoomConclusionPane
              key={showing?.pick_id || focusedSymbol}
              onAskPrompt={onAskPrompt}
              selectedPick={showing}
              selectedCatalyst={catalysts.find((c) => c.catalyst_id === showing?.catalyst_id) ?? selectedCatalyst}
              stockVerdict={exact}
              focusedSymbol={filtering ? showing?.symbol || "" : focusedSymbol}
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
        )}
      </div>
    </div>
  );
}

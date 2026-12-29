import { Award, CandlestickChart, Crosshair, LoaderCircle } from "lucide-react";
import { FollowToggleButton } from "@/components/shared/FollowToggleButton";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { validTicker } from "@/lib/routes";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type {
  SeatLeaderboardItem,
  StockHoldingRankItem,
  TraderHoldingRankItem,
} from "@/types/terminal";
import { fmtYiWan, statusMeta } from "./holdingMetrics";

interface HoldingDetailsProps {
  viewMode: "stocks" | "traders";
  activeStock: StockHoldingRankItem | null;
  activeTrader: TraderHoldingRankItem | null;
  stocksQueue: QuickViewQueueContext;
  traderPositionsQueue: QuickViewQueueContext;
  traderWinrates?: Map<string, SeatLeaderboardItem>;
  riskReady?: boolean;
  riskReason?: string;
  blockedSymbols?: ReadonlySet<string>;
  onSelectStock: (symbol: string, queueCtx?: QuickViewQueueContext) => void;
  onAddToPlan: (symbol: string, name: string) => void;
  onTactical?: (symbol: string) => void;
  pendingSymbol?: string;
  sopPicks: string[];
}

function TraderWinrateBadge({
  name,
  holderKey,
  winrates,
}: {
  name: string;
  holderKey: string;
  winrates?: Map<string, SeatLeaderboardItem>;
}) {
  if (!winrates) return null;
  const item = winrates.get(name.trim()) ?? winrates.get(holderKey.trim());
  if (!item || item.t1_win_rate === null) return null;
  return (
    <span
      className="font-mono-num inline-flex items-center gap-1 rounded border border-optic/35 bg-optic/10 px-1.5 py-0.5 text-[10px] text-ink2"
      title={`近30日验真 ${item.tracked_calls} 次`}
    >
      <span>
        30日胜率 <b className="text-ink1">{fmtPct(item.t1_win_rate, 0, false)}</b>
      </span>
      {item.t1_close_avg_pct !== null && (
        <>
          <span>·</span>
          <span>
            次日{" "}
            <b className={item.t1_close_avg_pct >= 0 ? "text-up" : "text-down"}>
              {fmtPct(item.t1_close_avg_pct)}
            </b>
          </span>
        </>
      )}
    </span>
  );
}

export function HotmoneyHoldingDetails({
  viewMode,
  activeStock,
  activeTrader,
  stocksQueue,
  traderPositionsQueue,
  traderWinrates,
  riskReady = true,
  riskReason = "",
  blockedSymbols,
  onSelectStock,
  onAddToPlan,
  onTactical,
  pendingSymbol,
  sopPicks,
}: HoldingDetailsProps) {
  const openSeatDossier = useTerminalStore((s) => s.openSeatDossier);

  return (
    <section className="flex min-h-0 min-w-0 flex-col bg-panel lg:col-span-7 lg:overflow-y-auto">
      {!riskReady && (
        <div role="status" className="border-b border-gold/40 bg-gold/10 px-3 py-1.5 text-[11px] font-medium text-ink1">
          {riskReason || "当日风险清单暂未就绪，已暂停加入计划与战术推演。"}
        </div>
      )}
      {viewMode === "stocks" ? (
        !activeStock ? (
          <div className="flex flex-1 items-center justify-center text-ink2">
            请在左侧选择一只个股查看在场游资持仓明细
          </div>
        ) : (
          <>
            <div className="shrink-0 space-y-2 border-b border-hairline px-3 py-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    data-preview-symbol={activeStock.symbol}
                    data-stock-name={activeStock.stock_name}
                    onClick={() => onSelectStock(activeStock.symbol, stocksQueue)}
                    className="text-base font-extrabold text-ink1 hover:text-optic hover:underline"
                  >
                    {activeStock.stock_name}
                  </button>
                  <span className="font-mono-num text-xs text-ink2">{activeStock.symbol}</span>
                  <span className="rounded bg-subtle px-2 py-0.5 text-[11px] text-ink2">
                    {activeStock.industry}
                  </span>
                  {activeStock.latest_close > 0 && (
                    <span className="font-mono-num text-xs">
                      {fmtPrice(activeStock.latest_close)}{" "}
                      <b className={activeStock.latest_pct_chg >= 0 ? "text-up" : "text-down"}>
                        {fmtPct(activeStock.latest_pct_chg)}
                      </b>
                    </span>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-1.5">
                  <button
                    type="button"
                    data-preview-symbol={activeStock.symbol}
                    data-stock-name={activeStock.stock_name}
                    onClick={() => onSelectStock(activeStock.symbol, stocksQueue)}
                    className="inline-flex items-center gap-1 rounded border border-optic/50 bg-optic/10 px-2.5 py-1 text-[11px] font-semibold text-optic hover:bg-optic hover:text-[var(--control-ink)]"
                  >
                    <CandlestickChart className="h-3.5 w-3.5" />
                    个股详情
                  </button>
                  <FollowToggleButton
                    targetType="STOCK"
                    targetKey={activeStock.symbol}
                    targetName={activeStock.stock_name}
                    size="xs"
                  />
                  {riskReady && !blockedSymbols?.has(activeStock.symbol.toUpperCase()) && onTactical && validTicker(activeStock.symbol, "CN_A") && (
                    <button
                      type="button"
                      disabled={pendingSymbol === activeStock.symbol}
                      onClick={() => onTactical(activeStock.symbol)}
                      title="核对当日不复权价格后进入战术推演"
                      className="inline-flex items-center gap-1 rounded border border-hairline bg-subtle px-2.5 py-1 text-[11px] font-semibold text-ink1 hover:border-optic hover:text-optic"
                    >
                      {pendingSymbol === activeStock.symbol ? (
                        <LoaderCircle className="h-3.5 w-3.5 motion-safe:animate-spin" />
                      ) : (
                        <Crosshair className="h-3.5 w-3.5" />
                      )}
                      战术推演
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={!riskReady || Boolean(blockedSymbols?.has(activeStock.symbol.toUpperCase()))}
                    title={!riskReady ? (riskReason || "风险清单暂不可用") : blockedSymbols?.has(activeStock.symbol.toUpperCase()) ? "触发当日硬风控拦截" : undefined}
                    onClick={() => riskReady && !blockedSymbols?.has(activeStock.symbol.toUpperCase()) && onAddToPlan(activeStock.symbol, activeStock.stock_name)}
                    className={`inline-flex items-center gap-1 rounded border px-2.5 py-1 text-[11px] font-semibold disabled:cursor-not-allowed disabled:opacity-50 ${
                      sopPicks.includes(activeStock.symbol)
                        ? "border-gold/50 bg-gold/15 text-gold"
                        : "border-hairline bg-subtle text-ink1 enabled:hover:border-gold"
                    }`}
                  >
                    {sopPicks.includes(activeStock.symbol) ? "已在计划" : "+计划"}
                  </button>
                </div>
              </div>

              <div className="font-mono-num grid grid-cols-2 gap-2 sm:grid-cols-4">
                <div className="rounded-[4px] bg-subtle px-2.5 py-1.5">
                  <div className="text-[10px] text-ink2">估算总持仓</div>
                  <div className="font-bold text-up">{fmtYiWan(activeStock.est_holding_yi)}</div>
                </div>
                <div className="rounded-[4px] bg-subtle px-2.5 py-1.5">
                  <div className="text-[10px] text-ink2">在场席位</div>
                  <div className="font-bold text-ink1">
                    {activeStock.holder_count} 路（活跃 {activeStock.active_holder_count}）
                  </div>
                </div>
                <div className="rounded-[4px] bg-subtle px-2.5 py-1.5">
                  <div className="text-[10px] text-ink2">估算综合浮盈亏</div>
                  <div
                    className={`font-bold ${
                      activeStock.weighted_unrealized_pct >= 0 ? "text-up" : "text-down"
                    }`}
                  >
                    {fmtPct(activeStock.weighted_unrealized_pct)}
                  </div>
                </div>
                <div className="rounded-[4px] bg-subtle px-2.5 py-1.5">
                  <div className="text-[10px] text-ink2">窗口累计买 / 卖</div>
                  <div className="font-bold text-ink1">
                    <span className="text-up">{fmtYiWan(activeStock.total_buy_yi)}</span> /{" "}
                    <span className="text-down">{fmtYiWan(activeStock.total_sell_yi)}</span>
                  </div>
                </div>
              </div>
            </div>

            <div className="divide-y divide-hairline">
              {activeStock.holders.map((h) => {
                const sm = statusMeta(h.status);
                return (
                  <div
                    key={h.holder_key}
                    className="space-y-1.5 border-l-2 !border-l-optic px-3 py-2"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => openSeatDossier(h.holder_name)}
                          className="text-[13px] font-bold text-optic hover:underline"
                          title="点击查看游资战绩档案"
                        >
                          {h.holder_name}
                        </button>
                        <span className="rounded border border-gold/40 bg-gold/15 px-1.5 py-0.5 text-[11px] font-bold text-gold">
                          {h.tier}级
                        </span>
                        <span className={`rounded border px-1.5 py-0.5 text-[11px] font-bold ${sm.cls}`}>
                          {h.status_label}
                        </span>
                        <TraderWinrateBadge
                          name={h.holder_name}
                          holderKey={h.holder_key}
                          winrates={traderWinrates}
                        />
                        <FollowToggleButton
                          targetType="SEAT"
                          targetKey={h.holder_key}
                          targetName={h.holder_name}
                          size="xs"
                          className="!py-0.5 !px-1.5 !text-[10px]"
                        />
                      </div>

                      <div className="font-mono-num flex items-center gap-3 text-xs">
                        <span className="font-extrabold text-up">
                          估算持仓 {fmtYiWan(h.est_holding_yi)}
                        </span>
                        <span
                          className={`font-bold ${
                            h.unrealized_pct >= 0 ? "text-up" : "text-down"
                          }`}
                        >
                          {fmtPct(h.unrealized_pct)}
                        </span>
                      </div>
                    </div>

                    <div className="font-mono-num flex flex-wrap items-center justify-between gap-2 text-[11px] text-ink2">
                      <span>
                        建仓 {h.first_buy_date.slice(5)} · 最近加仓 {h.last_buy_date.slice(5)} ·
                        买 {fmtYiWan(h.total_buy_yi)} / 卖 {fmtYiWan(h.total_sell_yi)}
                      </span>
                      <span className="font-sans text-ink2">{h.exit_reason}</span>
                    </div>
                  </div>
                );
              })}
            </div>
          </>
        )
      ) : !activeTrader ? (
        <div className="flex flex-1 items-center justify-center text-ink2">
          请在左侧选择一位游资查看当前估算持仓股清单
        </div>
      ) : (
        <>
          <div className="shrink-0 space-y-2 border-b border-hairline px-3 py-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <Award className="h-4 w-4 text-gold" />
                <span className="text-base font-extrabold text-ink1">
                  {activeTrader.holder_name}
                </span>
                <span className="rounded border border-gold/40 bg-gold/15 px-1.5 py-0.5 text-[10px] font-bold text-gold">
                  {activeTrader.tier}级
                </span>
                <TraderWinrateBadge
                  name={activeTrader.holder_name}
                  holderKey={activeTrader.holder_key}
                  winrates={traderWinrates}
                />
              </div>

              <div className="flex items-center gap-1.5">
                <FollowToggleButton
                  targetType="SEAT"
                  targetKey={activeTrader.holder_key}
                  targetName={activeTrader.holder_name}
                  size="xs"
                  followedLabel="已关注"
                  unfollowedLabel="关注席位"
                />
                <button
                  type="button"
                  onClick={() => openSeatDossier(activeTrader.holder_name)}
                  className="rounded border border-gold/45 bg-gold/10 px-2.5 py-1 text-[11px] font-semibold text-gold hover:bg-gold/20"
                >
                  弹出战绩档案
                </button>
              </div>
            </div>

            <div className="font-mono-num grid grid-cols-2 gap-2 sm:grid-cols-4">
              <div className="rounded-[4px] bg-subtle px-2.5 py-1.5">
                <div className="text-[10px] text-ink2">估算总持仓</div>
                <div className="font-bold text-up">{fmtYiWan(activeTrader.est_holding_yi)}</div>
              </div>
              <div className="rounded-[4px] bg-subtle px-2.5 py-1.5">
                <div className="text-[10px] text-ink2">在场持仓股</div>
                <div className="font-bold text-ink1">{activeTrader.stock_count} 只</div>
              </div>
              <div className="rounded-[4px] bg-subtle px-2.5 py-1.5">
                <div className="text-[10px] text-ink2">高置信 / 观察</div>
                <div className="font-bold text-optic">{activeTrader.active_stock_count} 只</div>
              </div>
              <div className="rounded-[4px] bg-subtle px-2.5 py-1.5">
                <div className="text-[10px] text-ink2">组合估算浮盈亏</div>
                <div
                  className={`font-bold ${
                    activeTrader.weighted_unrealized_pct >= 0 ? "text-up" : "text-down"
                  }`}
                >
                  {fmtPct(activeTrader.weighted_unrealized_pct)}
                </div>
              </div>
            </div>
          </div>

          <div className="divide-y divide-hairline">
            {activeTrader.positions.map((pos) => {
              const sm = statusMeta(pos.status);
              const inPlan = sopPicks.includes(pos.symbol);
              return (
                <div
                  key={pos.symbol}
                  className="space-y-1.5 border-l-2 !border-l-gold px-3 py-2"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <button
                        type="button"
                        data-preview-symbol={pos.symbol}
                        data-stock-name={pos.stock_name}
                        onClick={() => onSelectStock(pos.symbol, traderPositionsQueue)}
                        className="text-[13px] font-bold text-optic hover:underline"
                      >
                        {pos.stock_name}
                      </button>
                      <span className="font-mono-num text-[11px] text-ink2">{pos.symbol}</span>
                      <span className="rounded bg-panel px-1.5 py-0.5 text-[10px] text-ink2">
                        {pos.industry}
                      </span>
                      <span className={`rounded border px-1.5 py-0.5 text-[11px] font-bold ${sm.cls}`}>
                        {pos.status_label}
                      </span>
                    </div>

                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-mono-num text-xs font-extrabold text-up">
                        {fmtYiWan(pos.est_holding_yi)}
                      </span>
                      <span
                        className={`font-mono-num text-xs font-bold ${
                          pos.unrealized_pct >= 0 ? "text-up" : "text-down"
                        }`}
                      >
                        {fmtPct(pos.unrealized_pct)}
                      </span>
                      {riskReady && !blockedSymbols?.has(pos.symbol.toUpperCase()) && onTactical && validTicker(pos.symbol, "CN_A") && (
                        <button
                          type="button"
                          disabled={pendingSymbol === pos.symbol}
                          onClick={() => onTactical(pos.symbol)}
                          title="核对当日不复权价格后进入战术推演"
                          className="inline-flex items-center gap-0.5 rounded border border-hairline bg-panel px-2 py-0.5 text-[11px] font-semibold text-ink1 hover:border-optic hover:text-optic"
                        >
                          {pendingSymbol === pos.symbol ? (
                            <LoaderCircle className="h-3 w-3 motion-safe:animate-spin" />
                          ) : (
                            <Crosshair className="h-3 w-3" />
                          )}
                          战术推演
                        </button>
                      )}
                      <button
                        type="button"
                        disabled={!riskReady || Boolean(blockedSymbols?.has(pos.symbol.toUpperCase()))}
                        title={!riskReady ? (riskReason || "风险清单暂不可用") : blockedSymbols?.has(pos.symbol.toUpperCase()) ? "触发当日硬风控拦截" : undefined}
                        onClick={() => riskReady && !blockedSymbols?.has(pos.symbol.toUpperCase()) && onAddToPlan(pos.symbol, pos.stock_name)}
                        className={`rounded border px-2 py-0.5 text-[11px] font-semibold disabled:cursor-not-allowed disabled:opacity-50 ${
                          inPlan
                            ? "border-gold/50 bg-gold/15 text-gold"
                            : "border-hairline bg-panel text-ink1 enabled:hover:border-gold"
                        }`}
                      >
                        {inPlan ? "已入计划" : "+计划"}
                      </button>
                    </div>
                  </div>

                  <div className="font-mono-num flex flex-wrap items-center justify-between gap-2 text-[11px] text-ink2">
                    <span>
                      建仓 {pos.first_buy_date.slice(5)} · 末次买入 {pos.last_buy_date.slice(5)} ·
                      买 {fmtYiWan(pos.total_buy_yi)} / 卖 {fmtYiWan(pos.total_sell_yi)}
                    </span>
                    <span className="font-sans">{pos.exit_reason}</span>
                  </div>
                </div>
              );
            })}
          </div>
        </>
      )}
    </section>
  );
}

import { ArrowDown, ArrowUp, ChevronDown, ChevronUp } from "lucide-react";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type { AuctionCandidateItem, AuctionScorerVersion, AuctionStockHistoryPayload } from "@/types/callAuction";
import { AuctionStockDetailPanel } from "./AuctionStockDetailPanel";
import { AuctionTailBadge } from "./AuctionTailBadge";
import { AuctionTacticalLaunch } from "@/components/workstation/TacticalLaunch";
import { resolveAuctionPlanSource, resolveAuctionQuantScore } from "./auctionPresentation";
import { auctionRiskReasons, auctionStrategyLabels, displayStockName, mainPoolRankValue, verdictBadge, type AuctionSortKey } from "./auctionTableHelpers";

type Props = {
  tradeDate: string;
  items: AuctionCandidateItem[];
  plans: Set<string> | null;
  pool: Set<string> | null;
  scorerVersion?: AuctionScorerVersion;
  liveActionsEnabled?: boolean;
  onVerifyTactical?: (item: AuctionCandidateItem) => boolean;
  historical: boolean;
  preview: boolean;
  sortKey: AuctionSortKey;
  ascending: boolean;
  sort: (key: AuctionSortKey) => void;
  expanded: string | null;
  toggle: (symbol: string) => void;
  loading: boolean;
  history: AuctionStockHistoryPayload | null;
  trace: Record<string, unknown> | null;
  inspect: (symbol: string) => void;
  add: (symbol: string, reason: string, sourceStrategy?: string) => void;
};

const metrics = [
  ["score", "综合"],
  ["auc_pct_chg", "竞价"],
  ["cur_pct_chg", "日内"],
  ["after_auc_pct", "竞价后"],
  ["auc_amt_yi", "竞价额"],
] as const;

function Price({ price, change, empty }: { price?: number | null; change?: number | null; empty: string }) {
  if (!price || price <= 0) return <span className="text-ink2">{empty}</span>;
  return (
    <span className="font-mono-num tabular-nums inline-flex flex-col text-xs">
      <b>{fmtPrice(price)}</b>
      <span className={change == null || change === 0 ? "text-ink2" : change > 0 ? "text-up" : "text-down"}>
        {fmtPct(change)}
      </span>
    </span>
  );
}

export function AuctionPhoneList({
  tradeDate,
  items,
  plans,
  pool,
  scorerVersion = "v6",
  liveActionsEnabled,
  onVerifyTactical,
  historical,
  sortKey,
  ascending,
  sort,
  expanded,
  toggle,
  loading,
  history,
  trace,
  inspect,
  add,
  preview,
}: Props) {
  const Arrow = ascending ? ArrowUp : ArrowDown;
  const reordered = sortKey !== "score" || ascending;
  const canAct = liveActionsEnabled ?? (!historical && scorerVersion === "v6");
  return (
    <div
      data-preview-list="竞价候选"
      data-preview-day={historical ? tradeDate : undefined}
      className="min-w-0 space-y-1.5 p-2 pt-0"
    >
      <div className="flex items-center justify-between gap-1 px-1" role="group" aria-label="候选排序">
        {metrics.map(([key, label]) => (
          <button
            key={key}
            aria-pressed={sortKey === key}
            onClick={() => sort(key)}
            className="inline-flex h-8 items-center text-[11px] text-ink2 aria-pressed:text-optic"
          >
            {label}
            {sortKey === key && <Arrow size={12} />}
          </button>
        ))}
      </div>
      {items.map((item, idx) => {
        const opened = item.symbol === expanded;
        const stockName = displayStockName(item);
        const labels = auctionStrategyLabels(item, scorerVersion);
        const planSource = resolveAuctionPlanSource(item);
        const quantScore = resolveAuctionQuantScore(item);
        const scoreVal = Number.isFinite(item.dual_ai_prob) ? item.dual_ai_prob : quantScore;
        const risks = opened ? auctionRiskReasons(item) : [];
        const badge = verdictBadge(item, scorerVersion);
        const poolRank = mainPoolRankValue(item, scorerVersion);
        const Chevron = opened ? ChevronUp : ChevronDown;
        const after = item.after_auc_pct;
        return (
          <article
            key={item.symbol}
            className={"rounded-[var(--subtle-radius)] text-[11px] " + (opened ? "bg-optic/10" : "bg-subtle/60")}
          >
            <button
              data-preview-symbol={item.symbol}
              data-stock-name={stockName}
              className="grid w-full min-w-0 grid-cols-[1fr_auto_auto] items-center gap-x-3 p-2.5 text-left"
              aria-expanded={opened}
              aria-label={(opened ? "收起" : "展开") + stockName + "竞价轨迹"}
              onClick={() => toggle(item.symbol)}
            >
              <span className="min-w-0">
                <span className="flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-0.5">
                  {poolRank != null && (
                    <span
                      data-main-pool-rank={poolRank}
                      title="09:25 主池定格排名，切换排序或筛选不重算"
                      className="font-mono-num tabular-nums rounded border border-hairline bg-panel px-1 py-0.5 text-[10px] font-semibold text-ink1"
                    >
                      主池#{poolRank}
                    </span>
                  )}
                  {poolRank != null && reordered && (
                    <span data-ui-order={idx + 1} title="当前排序展示次序" className="font-mono-num tabular-nums text-[10px] text-ink2">
                      序{idx + 1}
                    </span>
                  )}
                  <b className={item.name?.trim() ? "text-[13px]" : "font-mono-num tabular-nums text-[13px]"}>{stockName}</b>
                  {stockName !== item.code && <span className="font-mono-num tabular-nums text-[10px] text-ink2">{item.code}</span>}
                </span>
                <span className="mt-1 flex flex-wrap items-center gap-x-1.5 gap-y-1 text-[10px] text-ink2">
                  {plans && (
                    <span className={plans.has(item.symbol) ? "text-optic" : ""}>
                      {plans.has(item.symbol) ? "计划内" : "计划外"}
                    </span>
                  )}
                  {pool?.has(item.symbol) && <span className="text-gold">当前在跟</span>}
                  {item.sector_name}
                  <AuctionTailBadge item={item} />
                </span>
              </span>
              <span className="flex flex-col items-end gap-1">
                <span className="text-[10px] text-ink2">{preview ? "预览" : "竞价"}</span>
                <Price price={item.m_price} change={item.auc_pct_chg} empty="待核" />
              </span>
              <span className="flex min-w-[56px] flex-col items-end gap-1">
                <span className="text-[10px] text-ink2">
                  {item.quote_status === "CLOSED" ? "收盘" : "日内"}
                </span>
                <Price
                  price={item.cur_price}
                  change={item.cur_pct_chg}
                  empty={item.quote_status === "PRE_OPEN" ? "待开盘" : "缺报价"}
                />
              </span>
              <span className="col-span-3 mt-2 flex flex-wrap items-center gap-1.5 text-ink2">
                <span className={"rounded px-1 py-0.5 " + badge.cls}>{badge.label}</span>
                {!item.is_sector_supplement && (
                  <span className="font-mono-num tabular-nums">
                    {scoreVal != null ? fmtPrice(scoreVal, 0) + "分" : "--"}
                  </span>
                )}
                <span className="font-mono-num tabular-nums">
                  {item.auc_amt_yi > 0 ? fmtPrice(item.auc_amt_yi) + "亿" : ""}
                </span>
                <span className="ml-auto">
                  竞价后 <span className="font-mono-num tabular-nums">{fmtPct(after)}</span>
                </span>
                <Chevron size={14} />
              </span>
            </button>
            {opened && (
              <>
                <div className="flex flex-wrap items-center gap-1.5 px-2 pb-2 text-ink2">
                  <p className="w-full">{labels.join(" · ")}</p>
                  {risks.length > 0 && (
                    <p className="w-full text-gold">{risks.join("、")}</p>
                  )}
                  <button className="desk-button h-9 text-optic" onClick={() => inspect(item.symbol)}>
                    {historical ? "当日回放" : "查看个股"}
                  </button>
                  {canAct && planSource && (
                    <span onClickCapture={(e) => { if (!canAct || (onVerifyTactical && !onVerifyTactical(item))) { e.stopPropagation(); e.preventDefault(); } }}>
                      <AuctionTacticalLaunch item={item} />
                    </span>
                  )}
                  {!historical && (
                    <button
                      type="button"
                      disabled={!canAct || !planSource}
                      className="desk-button h-9 disabled:cursor-not-allowed disabled:opacity-45"
                      onClick={() => {
                        if (!canAct || !planSource || (onVerifyTactical && !onVerifyTactical(item))) return;
                        add(item.symbol, planSource.sourceTag, planSource.sourceStrategy);
                      }}
                    >
                      加入待买预案
                    </button>
                  )}
                </div>
                <AuctionStockDetailPanel
                  historical={historical}
                  canLaunchTactical={canAct && Boolean(planSource)}
                  onBeforeTactical={onVerifyTactical}
                  item={item}
                  history={history}
                  trace={trace}
                  loading={loading}
                />
              </>
            )}
          </article>
        );
      })}
    </div>
  );
}

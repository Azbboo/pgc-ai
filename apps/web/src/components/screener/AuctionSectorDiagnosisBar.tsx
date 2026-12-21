"use client";

import { InfoTip } from "@/components/shared/InfoTip";

import { useState } from "react";
import { AlertTriangle, ChevronDown, ChevronUp, LineChart, X } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type {
  AuctionSectorBoardItem,
  AuctionSectorHistoryPayload,
} from "@/types/callAuction";
import { AuctionSectorTrendChart } from "./AuctionCharts";
import { resolveSectorStrengthScore, sectorGradeMeta } from "./auctionTableHelpers";

interface AuctionSectorDiagnosisBarProps {
  sector: AuctionSectorBoardItem | null;
  fallbackName: string;
  sectorHistory: AuctionSectorHistoryPayload | null;
  sectorHistoryLoading: boolean;
  onClearSector: () => void;
}

export function AuctionSectorDiagnosisBar({
  sector,
  fallbackName,
  sectorHistory,
  sectorHistoryLoading,
  onClearSector,
}: AuctionSectorDiagnosisBarProps) {
  const [chartOpen, setChartOpen] = useState(false);

  const displayName = sector?.theme_name || sectorHistory?.theme_name || fallbackName;
  const score = sector ? resolveSectorStrengthScore(sector) : null;
  const meta = score !== null ? sectorGradeMeta(score, sector?.strength_grade) : null;
  const bd = sector?.strength_breakdown;
  const avgAuc = sector && Number.isFinite(sector.avg_chg) ? sector.avg_chg : null;
  const avgLive =
    sector && typeof sector.avg_live_chg === "number" && Number.isFinite(sector.avg_live_chg)
      ? sector.avg_live_chg
      : null;
  const prem =
    sector &&
    typeof sector.after_auc_premium === "number" &&
    Number.isFinite(sector.after_auc_premium)
      ? sector.after_auc_premium
      : null;

  return (
    <div className="shrink-0 border-b border-hairline bg-rail/80 px-3 py-2 text-[11px]">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <span className="text-xs font-bold text-ink1">{displayName}</span>

          {meta && score !== null && (
            <span
              className={`font-mono-num tabular-nums inline-flex items-center gap-1 rounded-subtle border px-1.5 py-0.5 text-[11px] font-bold ${meta.badgeCls}`}
            >
              <span>{meta.grade}级</span>
              <span>·</span>
              <span>{score}分</span>
              <span className="font-sans font-semibold">{sector?.strength_label || meta.label}</span>
            </span>
          )}

          {bd && (
            <div className="font-mono-num tabular-nums flex flex-wrap items-center gap-1 text-[10px] text-ink2">
              {bd.has_net_data && bd.capital_max > 0 && (
                <span className="rounded-subtle bg-panel px-1.5 py-0.5">
                  资金 <b className="text-ink1">{bd.capital_score.toFixed(0)}</b>/{bd.capital_max}
                </span>
              )}
              <span className="rounded-subtle bg-panel px-1.5 py-0.5">
                广度 <b className="text-ink1">{bd.breadth_score.toFixed(0)}</b>/{bd.breadth_max}
              </span>
              <span className="rounded-subtle bg-panel px-1.5 py-0.5">
                量价 <b className="text-ink1">{bd.momentum_score.toFixed(0)}</b>/{bd.momentum_max}
              </span>
              {bd.catalyst_adj !== 0 && (
                <span
                  className={`rounded-subtle px-1.5 py-0.5 font-semibold ${
                    bd.catalyst_adj > 0 ? "bg-up/15 text-up" : "bg-purpleWarn/15 text-purpleWarn"
                  }`}
                >
                  修正 {bd.catalyst_adj > 0 ? "+" : ""}
                  {bd.catalyst_adj.toFixed(0)}
                </span>
              )}
            </div>
          )}

          {bd?.risk_cap_note && (
            <span className="inline-flex items-center gap-0.5 rounded-subtle bg-purpleWarn/15 px-1.5 py-0.5 text-[10px] font-semibold text-purpleWarn">
              <AlertTriangle className="h-3 w-3" />
              {bd.risk_cap_note}
            </span>
          )}

          {avgAuc !== null && (
            <span className="font-mono-num tabular-nums flex items-center gap-1 rounded-subtle bg-panel px-1.5 py-0.5 text-[10px] text-ink2">
              <span>
                竞 <b className={avgAuc >= 0 ? "text-up" : "text-down"}>{fmtPct(avgAuc)}</b>
              </span>
              {avgLive !== null && (
                <span>
                  → 日内 <b className={avgLive >= 0 ? "text-up" : "text-down"}>{fmtPct(avgLive)}</b>
                </span>
              )}
              {prem !== null && (
                <b className={prem >= 0 ? "text-up" : "text-down"}>
                  {sector?.paired_count} 只同样本相差 {prem >= 0 ? "+" : ""}
                  {prem.toFixed(2)} 个百分点
                </b>
              )}
            </span>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-2">
          <button
            type="button"
            onClick={() => setChartOpen((v) => !v)}
            className={`inline-flex items-center gap-1 rounded-subtle border px-2 py-0.5 text-[11px] font-semibold transition-colors ${
              chartOpen
                ? "border-optic bg-optic/15 text-optic"
                : "border-hairline bg-panel text-ink2 hover:border-optic/60 hover:text-ink1"
            }`}
          >
            <LineChart className="h-3 w-3" />
            <span>近10日走势</span>
            {chartOpen ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
          </button>

          <button
            type="button"
            onClick={onClearSector}
            className="inline-flex items-center gap-0.5 rounded-subtle border border-hairline bg-panel px-2 py-0.5 text-[11px] text-ink2 hover:border-optic/60 hover:text-ink1"
          >
            <X className="h-3 w-3" />
            <span>全部精选</span>
          </button>
        </div>
      </div>

      {chartOpen && (
        <div className="mt-2 rounded-subtle border border-optic/35 bg-panel p-2">
          <div className="mb-1 flex flex-wrap items-center gap-2 text-[11px]">
            <span className="font-semibold text-ink1">
              {displayName} · 近 10 次竞价强度与收盘涨幅差
            </span>
            <InfoTip label="竞价走势口径" content="折线为竞价强度，柱形为同一批股票收盘涨幅减去竞价涨幅，单位为百分点。" />
          </div>
          {sectorHistoryLoading ? (
            <div className="py-8 text-center text-[11px] text-ink2">正在加载板块历史竞价走势...</div>
          ) : (
            <AuctionSectorTrendChart series={sectorHistory?.series ?? []} />
          )}
        </div>
      )}
    </div>
  );
}

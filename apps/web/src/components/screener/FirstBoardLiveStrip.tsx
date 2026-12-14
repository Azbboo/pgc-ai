"use client";

import { AlertTriangle, Radio } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type {
  FirstBoardBrokenAlertItem,
  StrategyArenaLiveStatus,
  StrategyArenaSelectionId,
} from "@/types/terminal";

interface FirstBoardLiveStripProps {
  strategyId: StrategyArenaSelectionId;
  tradeDate: string;
  liveStatus?: StrategyArenaLiveStatus;
  brokenAlerts?: FirstBoardBrokenAlertItem[];
  onSelectStock: (symbol: string) => void;
}

export function FirstBoardLiveStrip({
  strategyId,
  tradeDate,
  liveStatus,
  brokenAlerts = [],
  onSelectStock,
}: FirstBoardLiveStripProps) {
  if (!liveStatus) return null;

  const isFirstBoard = strategyId === "first_board";
  const showBreakAlertStrip = isFirstBoard && brokenAlerts.length > 0;

  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap items-center gap-2 text-[10.5px]">
        <span
          className={`inline-flex items-center gap-1.5 rounded border px-2 py-0.5 font-medium ${
            liveStatus.is_live
              ? "border-up/45 bg-up/10 text-up"
              : "border-hairline bg-panel text-ink2"
          }`}
        >
          {liveStatus.is_live ? (
            <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-up" />
          ) : (
            <Radio className="h-3 w-3 opacity-70" />
          )}
          <span className="font-mono-num tabular-nums">
            {liveStatus.is_live
              ? `${liveStatus.data_source} ${liveStatus.updated_at} · 每${liveStatus.refresh_interval_sec}秒自动刷新`
              : `${liveStatus.data_source} ${tradeDate || liveStatus.updated_at}`}
          </span>
        </span>

        {isFirstBoard && (
          <span className="font-mono-num tabular-nums inline-flex items-center gap-2 rounded border border-hairline bg-panel px-2 py-0.5 text-ink2">
            <span>
              首板封死 <b className="text-up">{liveStatus.first_board_sealed_cnt}</b>
            </span>
            <span>·</span>
            <span>
              炸板 <b className="text-down">{liveStatus.first_board_broken_cnt}</b>
              （炸板率{" "}
              <b className={(liveStatus.first_board_break_rate ?? 0) >= 30 ? "text-down" : "text-ink1"}>
                {liveStatus.first_board_break_rate != null ? liveStatus.first_board_break_rate.toFixed(1) + "%" : "—"}
              </b>
              ）
            </span>
            <span>·</span>
            <span>
              全市场炸板率{" "}
              <b className={(liveStatus.market_break_rate ?? 0) >= 35 ? "text-down" : "text-ink1"}>
                {liveStatus.market_break_rate != null ? liveStatus.market_break_rate.toFixed(1) + "%" : "—"}
              </b>
            </span>
          </span>
        )}

        {isFirstBoard && liveStatus.break_tide_warning && (
          <span className="inline-flex items-center gap-1 rounded border border-down/50 bg-down/15 px-2 py-0.5 font-semibold text-down">
            <AlertTriangle className="h-3 w-3 shrink-0" />
            全市场炸板潮警戒 · 严防打板被砸
          </span>
        )}
      </div>

      {showBreakAlertStrip && (
        <div className="flex flex-wrap items-center gap-1.5 rounded border border-down/35 bg-down/8 px-2.5 py-1.5 text-[10.5px]">
          <span className="flex shrink-0 items-center gap-1 font-bold text-down">
            <AlertTriangle className="h-3.5 w-3.5" />
            今日已炸板首板 ({brokenAlerts.length})：
          </span>
          <div className="flex flex-wrap items-center gap-1.5">
            {brokenAlerts.slice(0, 8).map((b) => (
              <button
                key={b.symbol}
                type="button"
                title={b.risk_note}
                data-preview-symbol={b.symbol} data-stock-name={b.name}
                onClick={() => onSelectStock(b.symbol)}
                className="font-mono-num tabular-nums inline-flex items-center gap-1 rounded border border-down/35 bg-panel px-1.5 py-0.5 text-[10px] text-ink1 transition-colors hover:border-down hover:bg-down/15"
              >
                <span className="font-sans font-semibold">{b.name}</span>
                <span className="text-ink2">原{b.first_time}封</span>
                <span className={b.pct_chg >= 0 ? "text-up" : "text-down"}>
                  {fmtPct(b.pct_chg)}
                </span>
                <span className="text-down">炸{b.open_times}次</span>
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

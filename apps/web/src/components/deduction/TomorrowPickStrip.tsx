"use client";

import { useState } from "react";
import Link from "next/link";
import { Sparkles } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { BoardBadge, SetupBadge, SetupPills } from "@/components/agent/SetupControls";
import { filterSetups, pickSetup, type SetupFilter } from "@/components/agent/pickSetup";
import { gradeCls, gradeTitle } from "@/components/agent/warRoomFormat";
import { fmtPct, fmtPrice, safeNum } from "@/lib/formatters";
import { tradingAgentApi } from "@/lib/tradingAgentApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

export function TomorrowPickStrip({ tradeDate, onAdd, blocked, riskReady = true, riskReason = "" }: {
  tradeDate: string;
  blocked?: ReadonlySet<string>;
  riskReady?: boolean;
  riskReason?: string;
  onAdd: (symbol: string, name: string) => void;
}) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const watched = useTerminalStore((s) => s.sopPicks);
  const [filter, setFilter] = useState<SetupFilter>("ALL");
  const candidates = useQuery({
    queryKey: ["advisor", owner, "review", tradeDate],
    enabled: !!tradeDate,
    staleTime: 60_000,
    retry: false,
    queryFn: () => tradingAgentApi.getReviewPicks(tradeDate, token),
  });
  const picks = candidates.data?.trade_date === tradeDate
    ? candidates.data.items.filter((pick) => !blocked?.has(pick.symbol.toUpperCase())) : [];
  const visible = filterSetups(picks, filter);
  if (!picks.length && !candidates.isError) return null;

  return (
    <section aria-label="公开研判 · 明日备选" className="space-y-2 border-t border-hairline pt-2">
      <header className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="flex items-center gap-1 text-xs font-bold text-optic">
          <Sparkles size={13} />公开研判 · 明日备选 <span className="font-mono-num">{picks.length}</span> 只
        </h4>
        <Link href="/agent" className="text-[11px] text-optic hover:underline">查看研判 →</Link>
      </header>
      {candidates.isError && (
        <button type="button" className="desk-button" onClick={() => void candidates.refetch()}>
          备选更新失败，点击重试
        </button>
      )}
      {picks.length > 0 && <SetupPills picks={picks} value={filter} onChange={setFilter} />}
      {picks.length > 0 && !visible.length && <p className="text-ink2">该类暂无备选，可查看全部。</p>}
      <ul>
        {visible.map((pick) => {
          const setup = pickSetup(pick);
          const pct = safeNum(pick.quant_facts?.pct_chg, NaN);
          const added = watched.includes(pick.symbol.toUpperCase());
          const low = safeNum(pick.strike_low);
          const high = safeNum(pick.strike_high);
          const stop = safeNum(pick.stop_price);
          return (
            <li key={pick.pick_id} className="space-y-1 border-t border-hairline py-2">
              <div className="flex flex-wrap items-center gap-1.5">
                <SetupBadge setup={setup} />
                <span className={`rounded border px-1 py-px text-[11px] font-medium ${gradeCls(pick.grade)}`}>
                  {gradeTitle(pick.grade)}
                </span>
                <button
                  type="button"
                  data-preview-symbol={pick.symbol}
                  data-stock-name={pick.name}
                  onClick={() => selectStock(pick.symbol, true)}
                  className="truncate font-bold text-ink1 hover:text-optic hover:underline"
                >
                  {pick.name}
                </button>
                <span className={`font-mono-num font-semibold ${pct > 0 ? "text-up" : pct < 0 ? "text-down" : "text-ink2"}`}>
                  {fmtPct(pct)}
                </span>
                <BoardBadge boards={pick.quant_facts?.boards} />
                {pick.synced && <span className="text-[11px] text-optic">已同步</span>}
                <button
                  type="button"
                  disabled={added || !riskReady}
                  title={!riskReady ? (riskReason || "当日风险清单暂未就绪") : undefined}
                  onClick={() => riskReady && onAdd(pick.symbol, pick.name)}
                  className="ml-auto min-h-6 shrink-0 rounded-[5px] border border-optic/35 bg-optic/10 px-1.5 text-[11px] font-semibold text-optic enabled:hover:bg-optic enabled:hover:text-[var(--control-ink)] disabled:cursor-not-allowed disabled:border-hairline disabled:bg-subtle disabled:text-ink2"
                >
                  {added ? "已关注" : "+明日关注"}
                </button>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-[11px] text-ink2">
                <p className="min-w-0 truncate" title={setup.reason}>{setup.reason}</p>
                {low > 0 && high >= low && (
                  <span className="font-mono-num whitespace-nowrap">
                    低吸 {fmtPrice(low)}~{fmtPrice(high)}{stop > 0 && ` · 止损 ${fmtPrice(stop)}`}
                  </span>
                )}
              </div>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

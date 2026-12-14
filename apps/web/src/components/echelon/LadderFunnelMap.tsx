"use client";

import { AlertTriangle, Crown, FolderPlus, TrendingUp } from "lucide-react";
import { fmtPct, safeDiv } from "@/lib/formatters";
import type { EchelonResponse } from "@/types/terminal";

interface LadderFunnelMapProps {
  data: EchelonResponse;
  onSelectStock: (symbol: string) => void;
  onQuickBattlePlan: (e: React.MouseEvent, symbol: string, name: string) => void;
  onContextMenuStock: (e: React.MouseEvent, symbol: string, name: string) => void;
}

function drvAccent(drvClass: string) {
  if (drvClass === "hard") return "border-up/55 bg-up/10 text-up";
  if (drvClass === "pos") return "border-gold/55 bg-gold/10 text-gold";
  if (drvClass === "meta") return "border-purpleWarn/55 bg-purpleWarn/12 text-purpleWarn";
  return "border-optic/45 bg-optic/10 text-optic";
}

/** One-Chart #4: Single-Screen Board Promotion Funnel & Gap Warning Map (Space Leader -> Tiers -> Gap Alerts -> Eliminated). */
export function LadderFunnelMap({
  data,
  onSelectStock,
  onQuickBattlePlan,
  onContextMenuStock,
}: LadderFunnelMapProps) {
  // Parse board levels from ladder_tiers
  const parsedTiers = data.ladder_tiers.map((t) => {
    const maxB = t.stocks.reduce((acc, s) => Math.max(acc, s.board_count || 0), 0);
    return { ...t, level: maxB };
  });

  const boardLevels = parsedTiers.filter((t) => t.level >= 1).sort((a, b) => b.level - a.level);
  const trendTier = parsedTiers.find((t) => t.level === 0) ?? null;
  const maxBoard = boardLevels[0]?.level ?? 0;

  // Build continuous vertical ladder from maxBoard down to 1 so missing board levels pop out as red gap bands
  const rows: Array<{
    board: number;
    label: string;
    isGap: boolean;
    stocks: EchelonResponse["ladder_tiers"][number]["stocks"];
    promoRatePct: number | null;
  }> = [];

  const byBoard = new Map(boardLevels.map((t) => [t.level, t]));
  for (let b = maxBoard; b >= 1; b--) {
    const tier = byBoard.get(b);
    const lowerTier = byBoard.get(b - 1);
    const cnt = tier?.stocks.length ?? 0;
    const lowerCnt = lowerTier?.stocks.length ?? 0;
    const promo = b >= 2 && lowerCnt > 0 ? Math.min(100, Math.round(safeDiv(cnt, lowerCnt, 0) * 100)) : null;
    rows.push({
      board: b,
      label: b === maxBoard && b >= 3 ? `${b}板 · 空间总龙` : `${b}连板`,
      isGap: cnt === 0,
      stocks: tier?.stocks ?? [],
      promoRatePct: promo,
    });
  }

  // Extract recently eliminated / broken high-boards from evo_matrix for the right risk column
  const brokenOrElim = (data.evo_matrix ?? []).filter((r) => {
    const latest = r.days[r.days.length - 1];
    return latest && (latest.status === "BROKEN" || latest.status === "ELIMINATED");
  });

  const maxRowCount = Math.max(1, ...rows.map((r) => r.stocks.length));

  if (rows.length === 0 && !trendTier) {
    return (
      <div className="panel-card py-12 text-center text-xs text-ink2">
        当日暂无连板梯队晋级数据
      </div>
    );
  }

  return (
    <section className="panel-card overflow-hidden p-3.5 text-xs">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-hairline pb-2">
        <div className="flex items-center gap-2">
          <Crown className="h-4 w-4 text-up" />
          <span className="font-bold text-ink1">
            一图看全市场连板晋级漏斗与断层图谱（最高 {maxBoard} 板）
          </span>
          {rows.some((r) => r.isGap) && (
            <span className="flex items-center gap-1 rounded border border-down/50 bg-down/15 px-2 py-0.5 text-[10px] font-bold text-down">
              <AlertTriangle className="h-3 w-3" />
              梯队断层：{rows.filter((r) => r.isGap).map((r) => `${r.board}板`).join("、")} 缺失
            </span>
          )}
        </div>
        <div className="flex items-center gap-2 text-[10px] text-ink2">
          <span className="rounded border border-up/45 bg-up/10 px-1.5 py-0.5 text-up">硬科技/真主线</span>
          <span className="rounded border border-gold/45 bg-gold/10 px-1.5 py-0.5 text-gold">身位先手</span>
          <span className="rounded border border-purpleWarn/45 bg-purpleWarn/12 text-purpleWarn px-1.5 py-0.5">玄学/情绪警示</span>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-3 xl:grid-cols-12">
        {/* LEFT 9 COLS: Pyramid Promotion Funnel */}
        <div className="space-y-2 xl:col-span-9">
          {rows.map((row) => {
            const densityPct = Math.max(12, Math.round(safeDiv(row.stocks.length, maxRowCount, 0.2) * 100));
            return (
              <div
                key={row.board}
                className={`rounded-lg border p-2.5 ${
                  row.isGap
                    ? "border-dashed border-down/60 bg-down/5"
                    : row.board === maxBoard && maxBoard >= 3
                    ? "border-up/45 bg-up/5"
                    : "border-hairline bg-subtle/40"
                }`}
              >
                <div className="flex flex-col gap-2 md:flex-row md:items-center">
                  {/* Left Board Tier Funnel Gauge */}
                  <div className="flex w-full shrink-0 items-center justify-between gap-2 md:w-44 md:flex-col md:items-start">
                    <div className="flex items-center gap-1.5">
                      <span
                        className={`font-mono-num rounded px-2 py-0.5 text-[11px] font-bold ${
                          row.isGap
                            ? "bg-down/20 text-down"
                            : row.board >= 3
                            ? "bg-up/20 text-up"
                            : "bg-gold/20 text-gold"
                        }`}
                      >
                        {row.label}
                      </span>
                      <span className="font-mono-num text-[10.5px] text-ink2">{row.stocks.length} 只</span>
                    </div>

                    {!row.isGap && (
                      <div className="flex w-28 items-center gap-1.5 md:w-full">
                        <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-panel">
                          <div
                            className={`h-full rounded-full ${row.board >= 3 ? "bg-up/80" : "bg-gold/80"}`}
                            style={{ width: `${densityPct}%` }}
                          />
                        </div>
                        {row.promoRatePct !== null && (
                          <span className="font-mono-num shrink-0 text-[9.5px] text-optic">
                            晋级比 {row.promoRatePct}%
                          </span>
                        )}
                      </div>
                    )}
                  </div>

                  {/* Right Stock Nodes inside this Board Tier */}
                  <div className="flex min-w-0 flex-1 flex-wrap gap-1.5">
                    {row.isGap ? (
                      <div className="flex items-center gap-1.5 text-[11px] text-down">
                        <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                        <span>
                          {row.board} 板梯队完全断层！高位若分歧易引发资金回流低位 1 进 2 或趋势容量核心卡位。
                        </span>
                      </div>
                    ) : (
                      row.stocks.map((st) => (
                        <div
                          key={st.symbol}
                          onClick={() => onSelectStock(st.symbol)}
                          onContextMenu={(e) => onContextMenuStock(e, st.symbol, st.name)}
                          className={`group flex cursor-pointer items-center gap-2 rounded-md border px-2.5 py-1.5 transition-all hover:brightness-110 ${drvAccent(
                            st.drv_class
                          )}`}
                        >
                          <div>
                            <div className="flex items-center gap-1.5">
                              <span className="font-bold text-ink1 group-hover:text-optic">{st.name}</span>
                              <span className="font-mono-num text-[10px] font-bold">
                                {fmtPct(st.pct_chg)}
                              </span>
                            </div>
                            <div className="flex items-center gap-1.5 text-[9.5px] text-ink2">
                              <span>{st.theme_name}</span>
                              {st.seal_time && st.seal_time !== "—" && (
                                <span className="font-mono-num text-gold">封{st.seal_time}</span>
                              )}
                              <span>· {st.drv_label}</span>
                            </div>
                          </div>
                          <button
                            type="button"
                            onClick={(e) => onQuickBattlePlan(e, st.symbol, st.name)}
                            title="一键加入明日作战池"
                            className="rounded bg-panel/80 p-1 text-optic hover:bg-optic hover:text-[var(--control-ink)]"
                          >
                            <FolderPlus className="h-3 w-3" />
                          </button>
                        </div>
                      ))
                    )}
                  </div>
                </div>
              </div>
            );
          })}

          {/* Trend Core Parallel Track */}
          {trendTier && trendTier.stocks.length > 0 && (
            <div className="rounded-lg border border-optic/35 bg-optic/5 p-2.5">
              <div className="mb-1.5 flex items-center gap-1.5 text-[11px] font-bold text-optic">
                <TrendingUp className="h-3.5 w-3.5" />
                平行趋势容量中军（不靠连板、靠机构/主力资金趋势走强）
              </div>
              <div className="flex flex-wrap gap-1.5">
                {trendTier.stocks.map((st) => (
                  <button
                    key={st.symbol}
                    type="button"
                    data-preview-symbol={st.symbol} data-stock-name={st.name}
                    onClick={() => onSelectStock(st.symbol)}
                    onContextMenu={(e) => onContextMenuStock(e, st.symbol, st.name)}
                    className="flex items-center gap-1.5 rounded border border-optic/40 bg-panel px-2 py-1 text-[11px] hover:border-optic"
                  >
                    <span className="font-bold text-ink1">{st.name}</span>
                    <span className="text-[10px] text-ink2">{st.theme_name}</span>
                    <span className={`font-mono-num font-bold ${st.pct_chg >= 0 ? "text-up" : "text-down"}`}>
                      {fmtPct(st.pct_chg)}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* RIGHT 3 COLS: Eliminated / Broken High-Board Feedback Rail */}
        <div className="flex flex-col rounded-lg border border-hairline bg-rail p-2.5 xl:col-span-3">
          <div className="mb-2 flex items-center justify-between border-b border-hairline pb-1.5">
            <span className="font-bold text-down">高标断板 / 淘汰分流</span>
            <span className="font-mono-num text-[10px] text-ink2">{brokenOrElim.length} 只</span>
          </div>
          {brokenOrElim.length === 0 ? (
            <div className="flex flex-1 items-center justify-center py-8 text-center text-[11px] text-ink2">
              近 5 日高标暂未出现集中核按钮断板，接力情绪生态相对平稳。
            </div>
          ) : (
            <div className="space-y-1.5">
              {brokenOrElim.map((r) => {
                const prevB = r.days[r.days.length - 2]?.board_count ?? 0;
                const curStatus = r.days[r.days.length - 1]?.status;
                return (
                  <button
                    key={r.symbol}
                    type="button"
                    data-preview-symbol={r.symbol} data-stock-name={r.name}
                    onClick={() => onSelectStock(r.symbol)}
                    className="flex w-full items-center justify-between gap-2 rounded border border-down/35 bg-down/5 px-2.5 py-1.5 text-left hover:border-down"
                  >
                    <div className="min-w-0">
                      <div className="truncate font-bold text-ink1">{r.name}</div>
                      <div className="text-[10px] text-ink2">
                        {r.theme_name} · {r.drv_label}
                      </div>
                    </div>
                    <div className="font-mono-num shrink-0 text-right">
                      <div className="rounded bg-down/15 px-1.5 py-0.5 text-[10px] font-bold text-down">
                        {curStatus === "BROKEN" ? "炸板/断板" : "高标淘汰"}
                      </div>
                      {prevB > 0 && <div className="mt-0.5 text-[9.5px] text-ink2">昨 {prevB} 板</div>}
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </section>
  );
}

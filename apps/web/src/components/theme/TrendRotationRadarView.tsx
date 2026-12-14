"use client";

import { useCallback, useEffect, useState } from "react";
import { Compass, Filter, FolderPlus, RefreshCw, Search, TrendingUp } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { ThemeTacticalLaunch } from "@/components/workstation/TacticalLaunch";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import {
  sectorResonanceApi,
  type SectorConstituentItem,
  type SectorLevelKey,
  type SectorLifecycleStage,
  type SectorResonanceBoardPayload,
  type SectorResonanceItem,
  type SectorResonanceSortKey,
} from "@/lib/sectorResonanceApi";
import { useTerminalStore } from "@/stores/useTerminalStore";

interface Props {
  onQuickPool: (symbol: string, name: string) => void;
}

function stageBadgeCls(stage: SectorLifecycleStage): string {
  if (stage === "EMERGING") return "border-gold/50 bg-gold/15 text-gold";
  if (stage === "FERMENTING") return "border-up/50 bg-up/15 text-up";
  if (stage === "CROWDED") return "border-purpleWarn/50 bg-purpleWarn/15 text-purpleWarn";
  return "border-hairline bg-subtle text-ink2";
}

export function TrendRotationRadarView({ onQuickPool }: Props) {
  const router = useRouter();
  const day = useSearchParams()?.get("day");
  const selectStock = useTerminalStore((s) => s.selectStock);
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);

  const [level, setLevel] = useState<SectorLevelKey>("SUPER");
  const [sortBy, setSortBy] = useState<SectorResonanceSortKey>("resonance");
  const [stageFilter, setStageFilter] = useState<"ALL" | SectorLifecycleStage>("ALL");
  const [searchQ, setSearchQ] = useState("");
  const [board, setBoard] = useState<SectorResonanceBoardPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [selectedCode, setSelectedCode] = useState<string>("");
  const [members, setMembers] = useState<SectorConstituentItem[]>([]);
  const [loadingMembers, setLoadingMembers] = useState(false);

  const loadBoard = useCallback(() => {
    setLoading(true);
    sectorResonanceApi
      .getBoard({ level, sort_by: sortBy, stage: stageFilter, q: searchQ, limit: 40 })
      .then((res) => {
        setBoard(res);
        setSelectedCode((prev) => {
          if (prev && res.sectors.some((s) => s.sector_code === prev)) return prev;
          return res.focus_top5[0]?.sector_code || res.sectors[0]?.sector_code || "";
        });
      })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [level, sortBy, stageFilter, searchQ]);

  useEffect(() => {
    const t = window.setTimeout(loadBoard, searchQ ? 120 : 0);
    return () => window.clearTimeout(t);
  }, [loadBoard, searchQ]);

  const selectedSector: SectorResonanceItem | null =
    board?.sectors.find((s) => s.sector_code === selectedCode) ?? board?.sectors[0] ?? null;

  useEffect(() => {
    if (!selectedSector) {
      setMembers([]);
      return;
    }
    let alive = true;
    setLoadingMembers(true);
    sectorResonanceApi
      .getMembers(selectedSector.sector_code, {
        level: selectedSector.level,
        trade_date: board?.trade_date || undefined,
        limit: 50,
      })
      .then((res) => alive && setMembers(res.items))
      .catch(() => alive && setMembers([]))
      .finally(() => alive && setLoadingMembers(false));
    return () => {
      alive = false;
    };
  }, [selectedSector, board?.trade_date]);

  return (
    <div className="flex min-h-0 flex-1 flex-col lg:flex-row lg:overflow-hidden">
      {/* Left Pane: 3-Level Dual-Engine Sector Ranking */}
      <aside className="flex w-full shrink-0 flex-col border-b border-hairline bg-rail lg:w-[330px] lg:border-b-0 lg:border-r">
        <div className="space-y-2 border-b border-hairline p-2.5 text-[11px]">
          <div className="flex items-center justify-between gap-1">
            <div className="flex items-center gap-1">
              {(
                [
                  ["SUPER", "12大主线"],
                  ["INDUSTRY", "细分行业"],
                  ["CONCEPT", "热门概念"],
                ] as const
              ).map(([k, lbl]) => (
                <button
                  key={k}
                  type="button"
                  aria-pressed={level === k}
                  onClick={() => setLevel(k)}
                  className={`border-b-2 px-2 py-1 text-[11px] font-medium transition-colors ${
                    level === k
                      ? "border-optic font-semibold text-ink1"
                      : "border-transparent text-ink2 hover:bg-subtle hover:text-ink1"
                  }`}
                >
                  {lbl}
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={loadBoard}
              disabled={loading}
              title="刷新趋势轮动"
              className="rounded p-1 text-ink2 hover:bg-subtle hover:text-ink1"
            >
              <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin text-optic" : ""}`} />
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-1">
            {(
              [
                ["ALL", "全部"],
                ["EMERGING", "潜伏起势"],
                ["FERMENTING", "主线发酵"],
                ["CROWDED", "拥挤过热"],
              ] as const
            ).map(([st, lbl]) => (
              <button
                key={st}
                type="button"
                onClick={() => setStageFilter(st)}
                className={`rounded border px-1.5 py-0.5 text-[10px] transition-colors ${
                  stageFilter === st
                    ? "border-optic/60 bg-optic/15 font-semibold text-optic"
                    : "border-hairline text-ink2 hover:text-ink1"
                }`}
              >
                {lbl}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-1.5">
            <div className="relative flex-1">
              <Search className="pointer-events-none absolute left-2 top-1/2 h-3 w-3 -translate-y-1/2 text-ink2" />
              <input
                type="text"
                value={searchQ}
                onChange={(e) => setSearchQ(e.target.value)}
                placeholder="筛选大消费/百货/红利…"
                className="w-full rounded border border-hairline bg-panel py-1 pl-6 pr-2 text-[11px] text-ink1 placeholder:text-ink2/70 focus:border-optic focus:outline-none"
              />
            </div>
            <select
              aria-label="排序维度"
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value as SectorResonanceSortKey)}
              className="rounded border border-hairline bg-panel px-1.5 py-1 text-[10.5px] text-ink1 focus:border-optic focus:outline-none"
            >
              <option value="resonance">共振总分</option>
              <option value="rs_5d">5日超额</option>
              <option value="red_ratio">红盘率</option>
              <option value="vol_ratio">放量倍数</option>
              <option value="amount">成交规模</option>
            </select>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto">
          {(board?.sectors ?? []).map((sec) => {
            const active = selectedSector?.sector_code === sec.sector_code;
            return (
              <button
                key={sec.sector_code}
                type="button"
                onClick={() => setSelectedCode(sec.sector_code)}
                className={`w-full border-b border-hairline/60 px-3 py-2 text-left transition-colors ${
                  active ? "border-l-2 border-l-optic bg-subtle/80" : "hover:bg-subtle/40"
                }`}
              >
                <div className="flex items-center justify-between gap-1">
                  <div className="flex min-w-0 items-center gap-1.5">
                    <span className="font-mono-num text-[10px] text-ink2">#{sec.rank_today}</span>
                    <span className="truncate text-xs font-semibold text-ink1">{sec.sector_name}</span>
                    <span
                      className={`shrink-0 rounded border px-1 py-0.2 text-[9.5px] font-semibold ${stageBadgeCls(sec.lifecycle_stage)}`}
                    >
                      {sec.lifecycle_label}
                    </span>
                  </div>
                  <span className="font-mono-num shrink-0 text-xs font-bold text-optic">
                    {sec.resonance_score.toFixed(1)}
                  </span>
                </div>
                <div className="font-mono-num mt-1 flex items-center justify-between text-[10px] text-ink2">
                  <span>红盘 {sec.red_ratio_pct.toFixed(0)}%</span>
                  <span className={sec.rs_5d_pct >= 0 ? "text-up" : "text-down"}>
                    5日超额 {fmtPct(sec.rs_5d_pct)}
                  </span>
                  <span>量比 {sec.vol_ratio_5d.toFixed(2)}x</span>
                  <span>{sec.zt_cnt}涨停</span>
                </div>
              </button>
            );
          })}
          {!loading && (board?.sectors.length ?? 0) === 0 && (
            <div className="px-4 py-8 text-center text-xs text-ink2">当前筛选条件下暂无板块</div>
          )}
        </div>
      </aside>

      {/* Main Content: Selected Sector Diagnostics + Ranked Constituents */}
      <section className="flex min-w-0 flex-1 flex-col overflow-hidden bg-app">
        {selectedSector ? (
          <>
            <div className="shrink-0 space-y-2 border-b border-hairline bg-panel p-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <Compass className="h-4 w-4 text-gold" />
                  <h2 className="text-sm font-bold text-ink1">{selectedSector.sector_name}</h2>
                  <span
                    className={`rounded border px-2 py-0.5 text-[11px] font-semibold ${stageBadgeCls(selectedSector.lifecycle_stage)}`}
                  >
                    {selectedSector.lifecycle_label}
                  </span>
                  <span className="font-mono-num rounded bg-optic/15 px-2 py-0.5 text-[11px] font-bold text-optic">
                    四维共振 {selectedSector.resonance_score.toFixed(1)} 分
                  </span>
                  {selectedSector.rank_delta_3d !== 0 && (
                    <span
                      className={`font-mono-num text-[11px] font-semibold ${
                        selectedSector.rank_delta_3d > 0 ? "text-up" : "text-down"
                      }`}
                    >
                      3日排名 {selectedSector.rank_delta_3d > 0 ? `↑${selectedSector.rank_delta_3d}` : `↓${Math.abs(selectedSector.rank_delta_3d)}`}
                    </span>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() =>
                    router.push(
                      `/screener?sector=${encodeURIComponent(selectedSector.sector_code)}&level=${selectedSector.level}`
                    )
                  }
                  className="flex items-center gap-1 rounded border border-optic/50 bg-optic/15 px-2.5 py-1 text-[11px] font-semibold text-optic transition-colors hover:bg-optic hover:text-[var(--control-ink)]"
                >
                  <Filter className="h-3 w-3" />
                  板块一键下钻选股
                </button>
              </div>

              <p className="text-xs text-ink2">{selectedSector.reason_brief}</p>

              <div className="font-mono-num grid grid-cols-2 gap-2 text-[11px] sm:grid-cols-4 lg:grid-cols-6">
                <div className="rounded border border-hairline bg-subtle/40 px-2.5 py-1.5">
                  <div className="text-[10px] text-ink2">广度红盘率</div>
                  <div className={`text-xs font-bold ${selectedSector.red_ratio_pct >= 60 ? "text-up" : "text-ink1"}`}>
                    {selectedSector.red_ratio_pct.toFixed(1)}% ({selectedSector.adv_count}/{selectedSector.member_count})
                  </div>
                </div>
                <div className="rounded border border-hairline bg-subtle/40 px-2.5 py-1.5">
                  <div className="text-[10px] text-ink2">当日 / 5日超额</div>
                  <div className={`text-xs font-bold ${selectedSector.rs_5d_pct >= 0 ? "text-up" : "text-down"}`}>
                    {fmtPct(selectedSector.rs_1d_pct)} / {fmtPct(selectedSector.rs_5d_pct)}
                  </div>
                </div>
                <div className="rounded border border-hairline bg-subtle/40 px-2.5 py-1.5">
                  <div className="text-[10px] text-ink2">5日量比 / 成交</div>
                  <div className="text-xs font-bold text-gold">
                    {selectedSector.vol_ratio_5d.toFixed(2)}x · {selectedSector.amount_yi.toFixed(0)}亿
                  </div>
                </div>
                <div className="rounded border border-hairline bg-subtle/40 px-2.5 py-1.5">
                  <div className="text-[10px] text-ink2">涨停 / 跨子行业</div>
                  <div className="text-xs font-bold text-up">
                    {selectedSector.zt_cnt}家 / {selectedSector.zt_sub_industries}方向
                  </div>
                </div>
                <div className="rounded border border-hairline bg-subtle/40 px-2.5 py-1.5">
                  <div className="text-[10px] text-ink2">均线趋势站位</div>
                  <div className="text-xs font-bold text-ink1">
                    {selectedSector.above_ma10 ? "站上10日线" : "10日线下"} · {selectedSector.above_ma20 ? "20日上" : "20日下"}
                  </div>
                </div>
                <div className="rounded border border-hairline bg-subtle/40 px-2.5 py-1.5">
                  <div className="text-[10px] text-ink2">5日基金流 / 催化</div>
                  <div className="text-xs font-bold text-optic">
                    {selectedSector.etf_net_5d_yi >= 0 ? "+" : ""}
                    {selectedSector.etf_net_5d_yi.toFixed(2)}亿 · {selectedSector.catalyst_cnt_72h}条
                  </div>
                </div>
              </div>
            </div>

            <div className="min-h-0 flex-1 overflow-auto p-3">
              <div className="mb-2 flex items-center justify-between text-xs">
                <span className="flex items-center gap-1.5 font-semibold text-ink1">
                  <TrendingUp className="h-3.5 w-3.5 text-up" />
                  板块核心与领涨成分股（共 {selectedSector.member_count} 只，展示前 {members.length} 只）
                </span>
                {loadingMembers && <span className="text-[11px] text-ink2">加载成分中…</span>}
              </div>
              <div className="overflow-x-auto rounded-md border border-hairline bg-panel">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-hairline bg-subtle/50 text-[11px] text-ink2">
                    <tr>
                      <th className="px-3 py-2">标的 / 细分行业</th>
                      <th className="px-2 py-2 text-right">最新价</th>
                      <th className="px-2 py-2 text-right">今日涨跌</th>
                      <th className="px-2 py-2 text-right">5日涨跌</th>
                      <th className="px-2 py-2 text-right">5日量比</th>
                      <th className="px-2 py-2 text-right">成交额(亿)</th>
                      <th className="px-2 py-2 text-right">流通市值(亿)</th>
                      <th className="px-2 py-2 text-right">操作</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-hairline">
                    {members.map((m) => (
                      <tr
                        key={m.symbol}
                        onClick={() => selectStock(m.symbol, true)}
                        onContextMenu={(e) => {
                          e.preventDefault();
                          openStockContextMenu({
                            x: e.clientX,
                            y: e.clientY,
                            symbol: m.symbol,
                            name: m.name,
                          });
                        }}
                        className="cursor-pointer transition-colors hover:bg-subtle/40"
                      >
                        <td className="px-3 py-2">
                          <div className="flex items-center gap-1.5">
                            <span className="font-semibold text-ink1">{m.name}</span>
                            <span className="font-mono-num text-[10px] text-ink2">{m.code}</span>
                            {m.boards > 0 && (
                              <span className="font-mono-num rounded bg-up/15 px-1 text-[10px] font-bold text-up">
                                {m.boards}板
                              </span>
                            )}
                            {m.industry && (
                              <span className="rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
                                {m.industry}
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="font-mono-num px-2 py-2 text-right text-ink1">{fmtPrice(m.price)}</td>
                        <td className={`font-mono-num px-2 py-2 text-right font-semibold ${m.pct_chg >= 0 ? "text-up" : "text-down"}`}>
                          {fmtPct(m.pct_chg)}
                        </td>
                        <td className={`font-mono-num px-2 py-2 text-right ${m.ret_5d_pct >= 0 ? "text-up" : "text-down"}`}>
                          {fmtPct(m.ret_5d_pct)}
                        </td>
                        <td className="font-mono-num px-2 py-2 text-right text-gold">{m.vol_ratio_5d.toFixed(2)}x</td>
                        <td className="font-mono-num px-2 py-2 text-right text-ink1">{m.amount_yi.toFixed(2)}</td>
                        <td className="font-mono-num px-2 py-2 text-right text-ink2">
                          {m.circ_mv_yi > 0 ? m.circ_mv_yi.toFixed(0) : "—"}
                        </td>
                        <td className="whitespace-nowrap px-2 py-2 text-right">
                          {!day && <ThemeTacticalLaunch symbol={m.symbol} price={m.price} />}
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              onQuickPool(m.symbol, m.name);
                            }}
                            className="ml-1 inline-flex items-center gap-0.5 rounded border border-gold/40 bg-gold/10 px-1.5 py-0.5 text-[10px] font-semibold text-gold hover:bg-gold hover:text-[var(--gold-ink)]"
                          >
                            <FolderPlus className="h-3 w-3" />
                            入池
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </>
        ) : (
          <div className="flex flex-1 items-center justify-center text-xs text-ink2">
            请选择左侧板块查看四维共振详情与核心成分股
          </div>
        )}
      </section>
    </div>
  );
}
